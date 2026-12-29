# scripts/weekly_scorecard.py
"""주간 점검표 — 카드 봇 기록으로 행동만 센다. 수익 비교는 20거래일마다(--compare).

2026-12-28 사용자 결정: 매주는 ① 기록한 날 ② 카드 상한을 넘겨 산 횟수 ③ 판 이유를 적었는지, 셋만 센다.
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


# ---------- 카드 기록 읽기 ----------
def cap_of(steps: dict) -> str:
    """카드 봇 worker.js capOf와 같은 계산. 거기를 바꾸면 여기도 바꾼다."""
    s4 = steps.get("4") or {}
    marks = len((steps.get("1") or {}).get("tg") or [])
    choice = s4.get("choice") or ""
    if choice in ("지킴", "밀림", "못 봄"):   # 2026-12-29부터: 60일 고가와의 거리는 봇이 적은 값(spot)으로 본다
        vs60 = (s4.get("spot") or {}).get("vs60")
        opened = choice == "지킴" and vs60 is not None and vs60 >= -3
    else:
        opened = choice.startswith(("🆕", "👀"))
    if s4.get("tg") or not opened:
        return "무포"
    return "일부(소액)" if marks <= 1 else "저비중" if marks <= 3 else "적극"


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
    """줄여 적은 이름(하이닉스 = SK하이닉스)까지 같게 본다. 삼성전자·삼성전자우는 다르다."""
    a, b = _norm(a), _norm(b)
    return bool(a and b) and (a.endswith(b) or b.endswith(a))


def sell_reason(name: str, day: str, until: str | None) -> tuple[str, bool | None]:
    """(보일 글, 이유 적음?) — 산 날 뒤부터 같은 종목을 다시 산 날까지의 매도 기록. 없으면 None."""
    found = []
    for p in sorted(CARD_DIR.glob("????-??-??.json")):
        if p.stem <= day or (until and p.stem > until):
            continue
        found += [(p.stem, s) for s in load_card(p.stem).get("sells") or [] if same_name(s.get("name"), name)]
    if not found:
        return "매도 기록 없음 (보유 중이거나 버튼 미사용)", None
    ok = all(not (s.get("why") or "기타").startswith("기타") or (s.get("memo") and "미기록" not in (s.get("why") or ""))
             for _, s in found)
    return " / ".join(f"{d[5:]} {s.get('why') or '이유 없음'}" for d, s in found), ok


# ---------- 날짜 ----------
def trading_days(end: str, n: int) -> list[str]:
    from scripts.market_calendar import get_next_trading_day
    d, out = datetime.strptime(end, "%Y-%m-%d"), []
    while len(out) < n:
        if get_next_trading_day((d - timedelta(days=1)).strftime("%Y%m%d")) == d.strftime("%Y%m%d"):
            out.append(d.strftime("%Y-%m-%d"))
        d -= timedelta(days=1)
    return out[::-1]


# ---------- 매주: 행동 세 가지 ----------
def collect(days: list[str]) -> list[dict]:
    rows = []
    for day in days:
        card = load_card(day)
        steps = (card or {}).get("steps") or {}
        choice = (steps.get("7") or {}).get("choice")
        name = bought_name(card) if card and choice and choice != "무포" else None
        rows.append({"day": day, "card": card is not None, "choice": choice, "cap": cap_of(steps), "name": name})
    return rows


def build_actions(rows: list[dict]) -> list[str]:
    buys = [r for r in rows if r["name"]]
    over = [r for r in buys if SIZE.index(r["choice"]) > SIZE.index(r["cap"])]
    table, wrote, blank, none = [], 0, 0, 0
    for r in rows:
        if not r["card"]:
            table.append(f"| {r['day'][5:]} | 사본 없음 | | | |")
        elif not r["choice"]:
            table.append(f"| {r['day'][5:]} | **빈칸** | | | |")
        elif not r["name"]:
            table.append(f"| {r['day'][5:]} | {'무포' if r['choice'] == '무포' else r['choice'] + ' 골랐지만 산 기록 없음'} | | | |")
        else:
            again = next((b["day"] for b in buys if b["day"] > r["day"] and same_name(b["name"], r["name"])), None)
            text, ok = sell_reason(r["name"], r["day"], again)
            wrote, blank, none = wrote + (ok is True), blank + (ok is False), none + (ok is None)
            table.append(f"| {r['day'][5:]} | {r['name']} 매수 · {r['choice']} | {r['cap']} | {'**넘김**' if r in over else '지킴'} | {text} |")
    missing = [r["day"][5:] for r in rows if not r["card"]]
    head = [f"- **기록한 날**: {sum(bool(r['choice']) for r in rows)} / {len(rows)}거래일"
            + (f" (카드 사본 없음: {', '.join(missing)} — 확인 불가)" if missing else ""),
            f"- **카드 상한을 넘겨 산 횟수**: 매수 {len(buys)}번 중 {len(over)}번",
            f"- **판 이유**: 적음 {wrote} · 안 적음 {blank} · 매도 기록 없음 {none}", ""]
    return head + ["| 날짜 | 한 일 | 카드 상한 | 상한 | 판 기록 |", "|---|---|---|---|---|"] + table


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
