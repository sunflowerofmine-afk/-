# scripts/weekly_scorecard.py
"""주간 점검표 — 카드 봇 기록으로 행동만 센다. 수익 비교는 20거래일마다(--compare).

2026-12-28 사용자 결정: 매주는 ① 기록한 날 ② 카드 상한을 넘겨 산 횟수 ③ 판 이유를 적었는지, 셋만 센다.
2026-12-31 사용자 결정: 매수마다(하루 여러 종목 포함) 실제 산 금액과 손절 때 손실로 한도를 보고,
  이유와 계획을 적었는지, 계획대로 팔았는지, 마음이 어땠는지를 더 센다. 카드 봇이 산 때 남긴 숫자를 그대로 쓴다.
  그 전 기록은 매수·매도 글에서 금액을 읽고, 카드 판정은 고른 단계와 견준다.
2027-01-02 사용자 결정("그렇게 세기"): '넘김'은 한 종목 최대 금액과 1회 손실 한도로만 센다.
  금액은 공개 레포에 적지 않고 카드 봇 코드(로컬 card-bot/src/worker.js의 SIZE_CAP '적극'과 LIMIT)에서 읽는다.
  카드 판정(무포·소액·저비중)과 다르게 산 것은 넘김이 아니라 따로 세고, 왜 그 판정이었는지를 같이 적는다.
한 주는 5일뿐이라 수익 평균이 운에 흔들린다. 원자료는 카드 봇 답의 사본(비공개 백업 레포 data/card/<날짜>.json).
그 전 판(텔레그램 `판` 줄 data/trades를 읽던 것)은 git 기록에 있다.

돌리기 전에 그 주 카드 답을 새로 받아 사본을 갱신한다(card-bot 폴더에서 날짜마다):
    npx wrangler kv key get "s:<날짜>" --binding KV > ../jongbe-data-backup/data/card/<날짜>.json
매주:        python -m scripts.weekly_scorecard --out "../jongbe-data-backup/매매일지분석/주간점검"
20거래일마다: python -m scripts.weekly_scorecard --days 20 --compare --out "../jongbe-data-backup/매매일지분석/주간점검"
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KRX_CLOSE_DIR = ROOT / "data" / "krx_close"
CARD_DIR = ROOT.parent / "jongbe-data-backup" / "data" / "card"
SIZE = ["무포", "일부(소액)", "저비중", "적극"]
WORKER = ROOT.parent / "card-bot" / "src" / "worker.js"


def limits() -> tuple[int, int]:
    """(한 종목 최대 금액, 1회 손실 한도). 카드 봇과 늘 같은 값을 쓰도록 거기서 읽는다."""
    src = WORKER.read_text(encoding="utf-8") if WORKER.exists() else ""
    a, b = re.search(r'SIZE_CAP = \{[^}]*"적극":\s*(\d+)', src), re.search(r"const LIMIT = (\d+)", src)
    if not a or not b:
        sys.exit(f"한도 금액을 읽을 수 없습니다: {WORKER}")
    return int(a[1]), int(b[1])


# ---------- 카드 기록 읽기 ----------
def cap_of(steps: dict) -> tuple[str, str]:
    """(카드 판정, 그 이유). 카드 봇 worker.js capOf와 같은 계산. 거기를 바꾸면 여기도 바꾼다."""
    s4 = steps.get("4") or {}
    marks = len((steps.get("1") or {}).get("tg") or [])
    choice = s4.get("choice") or ""
    if choice in ("지킴", "밀림", "못 봄"):   # 2026-12-29부터: 60일 고가와의 거리는 봇이 적은 값(spot)으로 본다
        vs60 = (s4.get("spot") or {}).get("vs60")
        opened = choice == "지킴" and vs60 is not None and vs60 >= -3
    else:
        opened = choice.startswith(("🆕", "👀"))
    if s4.get("tg"):
        return "무포", f"실패 신호 {len(s4['tg'])}개"
    if not opened:
        if choice in ("지킴", "밀림", "못 봄"):
            return "무포", "60일 고가 숫자 없음" if vs60 is None else "신고가와 멂" if vs60 < -3 else f"막판 {choice}"
        return "무포", "막판 못 봄" if "미확인" in choice else "막판 밀림" if "밀림" in choice else choice.split(" — ")[0] or "4단계 미답"
    return "일부(소액)" if marks <= 1 else "저비중" if marks <= 3 else "적극", f"점검표 {marks}개"


def why_text(snap: dict) -> str:
    """새 기록이 남긴 판정 이유를 옛 기록과 같은 말로."""
    w = re.sub(r"^④\s*", "", snap.get("cap_why") or "") or f"점검표 {snap.get('mk') or 0}개"
    return {"미답": "4단계 미답"}.get(w, w)


def notes_of(step: dict) -> list[str]:
    return [h.get("note") or "" for h in step.get("note_history") or []] + [step.get("note") or ""]


def bought_name(card: dict) -> str | None:
    """실제로 샀다는 근거가 있을 때만 종목명. 주문 줄 확정(order)만으로는 산 것으로 세지 않는다."""
    if card.get("buys"):
        return card["buys"][0].get("name")
    for note in reversed(notes_of((card.get("steps") or {}).get("7") or {})):
        for line in note.splitlines():
            if m := re.match(r"\s*매수\s+(\D+?)\s+\d", line):      # 매수 종목 10000 5 손절 9700
                return m.group(1)
            if m := re.match(r"\s*(\S+)\s+\d+주\s.*매수", line):    # 종목 5주 10000원 매수
                return m.group(1)
    return None


def load_card(day: str) -> dict | None:
    p = CARD_DIR / f"{day}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        sys.exit(f"카드 사본을 읽을 수 없습니다(그날 답이 없는데 받은 파일일 수 있음): {p}")


def _norm(name: str | None) -> str:
    return re.sub(r"\s", "", name or "").upper()


def same_name(a: str, b: str) -> bool:
    """줄여 적은 이름(하이닉스 = SK하이닉스)까지 같게 본다. 앞에 붙은 것이 영문일 때만이다: 미코와 코미코는 다르다."""
    a, b = sorted((_norm(a), _norm(b)), key=len, reverse=True)
    return bool(b) and (a == b or (a.endswith(b) and bool(re.search("[가-힣]", b)) and bool(re.fullmatch(r"[A-Z0-9&]+", a[:-len(b)]))))


def sells_of(name: str, day: str, until: str | None, buy_id: str | None = None) -> list[tuple[str, dict]]:
    """이 매수의 매도 기록. 새 기록은 매수 번호로 잇고, 옛 기록은 산 날 뒤부터 같은 종목을 다시 산 날까지로 본다."""
    if buy_id:
        return [(p.stem, s) for p in sorted(CARD_DIR.glob("????-??-??.json")) if p.stem >= day
                for s in load_card(p.stem).get("sells") or [] if s.get("buy_id") == buy_id]
    found = []
    for p in sorted(CARD_DIR.glob("????-??-??.json")):
        if p.stem <= day or (until and p.stem > until):
            continue
        found += [(p.stem, s) for s in load_card(p.stem).get("sells") or [] if same_name(s.get("name"), name)]
    return found


def sell_reason(found: list[tuple[str, dict]]) -> tuple[str, bool | None]:
    """(보일 글, 이유 적음?). 매도 기록이 없으면 None."""
    if not found:
        return "매도 기록 없음 (보유 중이거나 버튼 미사용)", None
    ok = all(not (s.get("why") or "기타").startswith("기타") or (s.get("memo") and "미기록" not in (s.get("why") or ""))
             for _, s in found)
    return " / ".join(f"{d[5:]} {s.get('why') or '이유 없음'}" for d, s in found), ok


def old_trade(day: str, name: str, found: list[tuple[str, dict]]) -> tuple[float | None, float | None]:
    """옛 기록의 (산 금액, 손절 때 손실). 매도 기록 · 매수 기록 · 적은 글 가운데 가장 큰 금액을 쓴다. 못 찾으면 None."""
    num = lambda v: float(v.replace(",", ""))
    card, got = load_card(day) or {}, []
    if found:
        got.append((sum(s["buy_px"] * s["qty"] for _, s in found),
                    sum((s["buy_px"] - s["sl"]) * s["qty"] for _, s in found) if all(s.get("sl") for _, s in found) else None))
    for b in buys_of(card):
        if same_name(b.get("name"), name):
            got.append((b["px"] * b["qty"], (b["px"] - b["sl"]) * b["qty"] if b.get("sl") else None))
    for line in "\n".join(notes_of((card.get("steps") or {}).get("7") or {})).splitlines():
        m = re.match(r"\s*매수\s+(?P<n>\D+?)\s+(?P<p>[\d,]+)\s+(?P<q>\d+)(?:주)?(?:\s+손절\s+(?P<s>[\d,]{3,})(?!\s*%))?", line) \
            or re.match(r"\s*(?P<n>\S+)\s+(?P<q>\d+)주\s+(?P<p>[\d,]+)원?\s*매수(?:.*손절가?\s*(?P<s>[\d,]{3,}))?", line)
        if m and same_name(m["n"], name):
            px, q = num(m["p"]), int(m["q"])
            got.append((px * q, (px - num(m["s"])) * q if m["s"] else None))
    return max(got, key=lambda g: (g[0], g[1] or 0)) if got else (None, None)


# ---------- 날짜 ----------
def trading_days(end: str, n: int) -> list[str]:
    from scripts.market_calendar import get_next_trading_day
    d, out = datetime.strptime(end, "%Y-%m-%d"), []
    while len(out) < n:
        if get_next_trading_day((d - timedelta(days=1)).strftime("%Y%m%d")) == d.strftime("%Y%m%d"):
            out.append(d.strftime("%Y-%m-%d"))
        d -= timedelta(days=1)
    return out[::-1]


# ---------- 매주: 행동 ----------
def buys_of(card: dict) -> list[dict]:
    """그날 매수. 카드 봇은 체결가·수량을 고칠 때마다 줄을 하나 더 남기므로(fix) 고친 줄은 앞줄을 대신한다."""
    out: list[dict] = []
    for b in card.get("buys") or []:
        same = [i for i, x in enumerate(out) if (x["id"] == b["id"] if x.get("id") and b.get("id") else same_name(x.get("name"), b.get("name")))]
        if same and (b.get("fix") or "over" not in b):      # 옛 기록은 같은 종목이면 늘 새 값으로 바꿔 썼다
            out[same[-1]] = b
        else:
            out.append(b)
    return [b for b in out if not b.get("void")]             # 산 날 보유에서 지운 것 = 잘못 등록


def collect(days: list[str]) -> list[dict]:
    """하루 한 줄. name은 20일 비교용(그날 첫 매수), buys는 그날 매수 전부."""
    rows = []
    for day in days:
        card = load_card(day)
        steps = (card or {}).get("steps") or {}
        choice, (cap, cap_why) = (steps.get("7") or {}).get("choice"), cap_of(steps)
        old_name = bought_name(card) if card and choice and choice != "무포" else None
        buys = []
        for b in buys_of(card or {}):
            if "over" in b:                                   # 2026-12-31부터: 산 때 남긴 숫자 그대로
                snap = b.get("snap") or {}
                buys.append({"id": b.get("id"), "name": b["name"], "test": bool(b.get("test")), "amt": b["amt"], "loss": b.get("loss"),
                             "cap": snap.get("cap"), "cap_why": why_text(snap) if snap else None, "differ": b["over"] and snap.get("cap") != "적극",      # 적극의 금액이 곧 한 종목 최대라 넘김으로만 센다
                             "why": bool(b.get("why")), "plan": bool(b.get("plan"))})
        new_form = any("over" in b for b in (card or {}).get("buys") or [])   # 새 기록을 모두 취소한 날이 옛 방식으로 되살아나지 않게
        if not buys and old_name and not new_form:            # 옛 기록: 금액은 글에서 읽고(old_trade), 카드 판정은 고른 단계와 견준다
            buys = [{"name": old_name, "old": True, "amt": None, "loss": None, "cap": cap, "cap_why": cap_why,
                     "differ": SIZE.index(choice) > SIZE.index(cap), "why": None, "plan": None}]
        rows.append({"day": day, "card": card is not None, "choice": choice or None, "cap": cap,
                     "name": buys[0]["name"] if buys else None, "buys": buys})
    return rows


def build_actions(rows: list[dict]) -> list[str]:
    max_amt, max_loss = limits()
    buys = [(r["day"], b) for r in rows for b in r["buys"]]
    table, wrote, blank, none = [], 0, 0, 0
    rule: dict[str, int] = {}
    mind: dict[str, int] = {}
    for r in rows:
        if not r["buys"]:
            did = ("사본 없음" if not r["card"] else "**빈칸**" if not r["choice"] else "무포" if r["choice"] == "무포"
                   else r["choice"] + " 골랐지만 산 기록 없음")
            table.append(f"| {r['day'][5:]} | {did} | | | | | | |")
        for b in r["buys"]:
            again = next((d for d, x in buys if d > r["day"] and same_name(x["name"], b["name"])), None)
            found = sells_of(b["name"], r["day"], again, b.get("id"))
            text, ok = sell_reason(found)
            if b.get("old"):
                b["amt"], b["loss"] = old_trade(r["day"], b["name"], found)
            over = [w for w, v, top in (("금액", b["amt"], max_amt), ("손실", b["loss"], max_loss)) if v is not None and v > top]
            b["over"] = bool(over) or (None if b["amt"] is None or b["loss"] is None else False)
            wrote, blank, none = wrote + (ok is True), blank + (ok is False), none + (ok is None)
            rules, minds = [s["rule"] for _, s in found if s.get("rule")], [s["mind"] for _, s in found if s.get("mind")]
            did_plan = ("다르게" if "다르게" in rules else rules[-1]) if rules else ""      # 나눠 팔았으면 한 번이라도 다르면 다르게
            if did_plan:
                rule[did_plan] = rule.get(did_plan, 0) + 1
            if minds:
                mind[minds[-1]] = mind.get(minds[-1], 0) + 1
            limit = f"**{'·'.join(over)} 넘김**" if over else "확인 불가" if b["over"] is None else "지킴"
            card = "카드에 없는 종목" if b["differ"] is None else f"{b['cap']} · " + (f"**다르게 삼** ({b['cap_why']})" if b["differ"] else "같음")
            did = ("금액 모름" if b["amt"] is None else f"{b['amt'] / 1e4:,.1f}만원") + (" (테스트)" if b.get("test") else "")
            wp = "옛 기록" if b["why"] is None else "둘 다" if b["why"] and b["plan"] else "이유만" if b["why"] else "계획만" if b["plan"] else "**없음**"
            table.append(f"| {r['day'][5:]} | {b['name']} 매수 · {did} | {limit} | {card} | {wp} | {text} | {did_plan} | {minds[-1] if minds else ''} |")
    missing = [r["day"][5:] for r in rows if not r["card"]]
    unknown, new = sum(b["over"] is None for _, b in buys), [b for _, b in buys if b["why"] is not None]
    differ, off = {}, sum(b["differ"] is None for _, b in buys)
    for _, b in buys:
        if b["differ"]:
            k = b["cap_why"] if b["cap"] == "무포" else f"{b['cap']}보다 크게"
            differ[k] = differ.get(k, 0) + 1
    count = lambda d, keys: " · ".join(f"{k} {d.get(k, 0)}" for k in keys)
    head = [f"- **기록한 날**: {sum(bool(r['choice'] or r['buys']) for r in rows)} / {len(rows)}거래일"
            + (f" (카드 사본 없음: {', '.join(missing)}. 확인 불가)" if missing else ""),
            f"- **한도를 넘긴 매수**(한 종목 {max_amt // 10000}만원 · 손절 때 손실 {max_loss // 10000}만원): 매수 {len(buys)}번 중 {sum(bool(b['over']) for _, b in buys)}번"
            + (f" (금액이나 손절가를 몰라 확인 불가 {unknown}번)" if unknown else ""),
            f"- **카드 판정과 다르게 산 매수**: 매수 {len(buys)}번 중 {sum(differ.values())}번"
            + (f" ({' · '.join(f'{k} {v}' for k, v in sorted(differ.items(), key=lambda x: -x[1]))})" if differ else "")
            + (f" (카드에 없는 종목 {off}번은 뺌)" if off else ""),
            f"- **이유와 계획을 둘 다 적은 매수**: {sum(b['why'] and b['plan'] for b in new)} / {len(new)}번" + (f" (옛 기록 {len(buys) - len(new)}번은 뺌)" if len(new) < len(buys) else ""),
            f"- **판 이유**: 적음 {wrote} · 안 적음 {blank} · 매도 기록 없음 {none}",
            f"- **계획대로 팔았나**: {count(rule, ['계획대로', '다르게'])}",
            f"- **마음**: {count(mind, ['편함', '불편함', '모름'])}", ""]
    return head + ["| 날짜 | 한 일 | 한도 | 카드 판정 | 이유·계획 | 판 기록 | 계획대로 | 마음 |", "|---|---|---|---|---|---|---|---|"] + table


# ---------- 20거래일마다: 거래대금 1위와 비교 ----------
def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _close(day: str) -> dict | None:
    p = KRX_CLOSE_DIR / f"{day}.csv"
    if not p.exists():
        return None
    with open(p, encoding="utf-8-sig") as f:
        return {r["종목코드"]: r for r in csv.DictReader(f)}


def build_compare(rows: list[dict]) -> list[str]:
    import pandas as pd
    from scripts import fetch_market_data as fmd
    from scripts.market_calendar import get_next_trading_day
    from scripts.ranking import filter_excluded_stocks

    raw = fmd.run()
    allr = pd.concat([raw[k] for k in ("KOSPI", "KOSDAQ") if k in raw])
    universe = set(filter_excluded_stocks(allr)["종목코드"].astype(str))     # ETF·ETN 등 제외
    names = dict(zip(allr["종목코드"].astype(str), allr["종목명"]))
    stat, table, skipped = {"매수": [], "무포": [], "빈칸": []}, [], []
    for r in rows:
        nxt = datetime.strptime(get_next_trading_day(r["day"].replace("-", "")), "%Y%m%d").strftime("%Y-%m-%d")
        a, b = _close(r["day"]), _close(nxt)
        if not a or not b:
            skipped.append(r["day"][5:])
            continue

        def d1(code):
            c, o = _f((a.get(code) or {}).get("현재가")), _f((b.get(code) or {}).get("시가"))
            return (o / c - 1) * 100 if c and o else None

        top = max((c for c in a if c in universe), key=lambda c: (_f(a[c].get("거래대금")) or 0) + (_f(a[c].get("NXT거래대금")) or 0))
        code = None
        if r["name"]:
            typed = _norm(r["name"])      # 적은 이름으로 끝나는 종목만. 거꾸로 보면 '하이닉스'에 '이닉스'가 걸린다
            hit = [c for c, n in names.items() if c in universe and _norm(n).endswith(typed)]
            exact = [c for c in hit if _norm(names[c]) == typed]
            code = (exact or hit)[0] if len(exact or hit) == 1 else None
        mine, base = d1(code) if code else None, d1(top)
        kind = "매수" if r["name"] else "무포" if r["choice"] == "무포" else "빈칸"
        if base is not None and (kind != "매수" or mine is not None):      # 짝이 다 있을 때만 평균에 넣는다
            stat[kind].append((mine, base))
        fmt = lambda v: "-" if v is None else f"{v:+.2f}%"
        table.append(f"| {r['day'][5:]} | {r['name'] or kind} | {fmt(mine) if kind == '매수' else ''} | {names.get(top, top)} {fmt(base)} |")

    def avg(v):
        return f"평균 {sum(v) / len(v):+.2f}% ({sum(x > 0 for x in v)}번 오름, n={len(v)})" if v else "없음"
    head = ["", "## 거래대금 1위와 비교", "",
            "그날 KRX 정규장 종가(15:35 저장분) → 다음 거래일 KRX 시가. 비용 제외, 실제 매수·매도가가 아니다.",
            "거래대금 1위는 저녁 거래까지 합친 사후 순위라 3시에 본 1위와 다를 수 있다. 표본이 작아 방향만 본다.", "",
            f"- 매수한 날: 내 종목 {avg([m for m, _ in stat['매수']])} / 거래대금 1위 {avg([b for _, b in stat['매수']])}",
            f"- 무포한 날: 거래대금 1위 {avg([b for _, b in stat['무포']])}"]
    if stat["빈칸"]:
        head.append(f"- 빈칸인 날: 거래대금 1위 {avg([b for _, b in stat['빈칸']])}")
    if skipped:
        head.append(f"- 종가나 다음 날 시가가 없어 뺀 날: {', '.join(skipped)}")
    return head + ["", "| 날짜 | 내 행동 | 내 종목 | 거래대금 1위 |", "|---|---|---|---|"] + table


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--end", default=datetime.now().strftime("%Y-%m-%d"), help="마지막 날 YYYY-MM-DD")
    ap.add_argument("--compare", action="store_true", help="거래대금 1위와 비교(20거래일마다)")
    ap.add_argument("--out", default=None, help="저장 폴더(없으면 화면 출력)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if not CARD_DIR.is_dir():
        sys.exit(f"카드 기록 폴더가 없습니다: {CARD_DIR}")
    rows = collect(trading_days(a.end, a.days))
    text = "\n".join([f"# 주간 점검표 {rows[0]['day']}부터 {rows[-1]['day']}까지", ""] + build_actions(rows)
                     + (build_compare(rows) if a.compare else [])) + "\n"
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        p = out / f"{rows[-1]['day']}_{'20일비교' if a.compare else '주간점검'}.md"
        p.write_text(text, encoding="utf-8")
        print(p)
    else:
        print(text)
