# scripts/check_cards.py
"""14:20 점검 카드 — 강사가 판단 전에 확인하는 질문 하나에 카드 한 장, 답은 숫자만(2026-10-25 사용자 결정).

  1 돌팬티 9강 ①  지수가 오르나, 내리나  — 지수 일봉 60일 + 20·60일선
  2 돌팬티 9강 ②⑥ · 미모사 5강 순서 1    — 시장의 돈: 거래대금(최근 6거래일), 개인·기관·외국인(시장 전체만), 쏠림(오늘 값만)
  3 돌팬티 9강 ③ · 미모사 5강 순서 3·4   — 거래대금 상위 10: 등락, 250거래일 고가 대비, NXT, 최근 4일 일봉
  4 돌팬티 9강 ④⑤ 상한가와 같은 테마     — 상한가 상위 5(거래대금), 기사 제목 원문 두 건까지, 같은 테마 종목
  5번째 장은 테마 히트맵(`market_brief.build_heat`). 2026-12-28 사용자 결정으로 8장을 5장으로 합쳤다.

판정·해석 문구는 넣지 않는다([[feedback_display_discipline]]). 기사 제목은 원문이고 상승 원인은 확인하지 않는다.
어느 수집이 실패해도 그 칸만 비우고 나머지는 그린다. 견본·GPT 검토: 백업 레포 `교차검증/운용전략_2026-10-25/`.
"""
from __future__ import annotations

import csv
import html
import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from statistics import mean

from scripts.market_card import _Canvas, UP, DOWN, FLAT, INK, SUB, KOSPI_C, KOSDAQ_C, _tone, _pct, W

logger = logging.getLogger(__name__)

KRX_CLOSE_DIR = Path("data") / "krx_close"
TWIN_CODES = ("005930", "000660")
ORANGE = "#d97706"
LINE = "#c9ced6"        # 종목 사이 구분선
_WD = ["월", "화", "수", "목", "금", "토", "일"]


def _tv(eok):
    if not eok:
        return "-"
    if eok >= 10000:
        return f"{eok/10000:.1f}조"
    return f"{int(Decimal(str(eok)).quantize(Decimal('1'), ROUND_HALF_UP)):,}억"


# ── 수집 ────────────────────────────────────────────────────────────────
def _closed_days(today_s: str, n: int) -> list[str]:
    days = sorted(p.stem for p in KRX_CLOSE_DIR.glob("*.csv") if p.stem < today_s)
    return days[-n:]


def _load_close(day: str) -> dict:
    try:
        with open(KRX_CLOSE_DIR / f"{day}.csv", encoding="utf-8-sig") as f:
            return {r["종목코드"]: r for r in csv.DictReader(f)}
    except OSError:
        return {}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rank_history(today_s: str, universe: set | None, n: int = 5) -> list[dict]:
    """지난 n거래일 각 날의 거래대금 순위(15:35 저장분, KRX 정규장 + NXT 15:35까지). 종목코드 → 순위.
    universe = 오늘 상위 10을 뽑은 종목군(ETF 등 제외) — 같은 종목군에서 매겨야 오늘 순위와 견줄 수 있다."""
    out = []
    for day in _closed_days(today_s, n):
        rows = []
        for code, r in _load_close(day).items():
            if universe is not None and code not in universe:
                continue
            tv = (_f(r.get("거래대금")) or 0) + (_f(r.get("NXT거래대금")) or 0)
            if tv > 0:
                rows.append((code, tv))
        rows.sort(key=lambda t: -t[1])
        out.append({code: i for i, (code, _) in enumerate(rows, 1)})
    return out


def _index_rows(code: str, today_s: str) -> list[dict]:
    from scripts.fetch_index_data import INDEX_URL
    from scripts.naver_api import get_json, to_float
    raw = {}
    for page in (1, 2, 3):
        data = get_json(INDEX_URL.format(code=code), {"pageSize": 60, "page": page}) or []
        for x in data:
            k = str(x.get("localTradedAt"))
            if k <= today_s:
                raw[k] = {f: to_float(str(x.get(f"{f}Price")).replace(",", "")) for f in ("open", "high", "low", "close")}
        if len(raw) >= 140:
            break
    ks = sorted(k for k in raw if all(raw[k].values()))
    rows = []
    for i, k in enumerate(ks):
        r = {"date": k, **raw[k]}
        if i >= 19:
            r["ma20"] = mean(raw[x]["close"] for x in ks[i - 19:i + 1])
        if i >= 59:
            r["ma60"] = mean(raw[x]["close"] for x in ks[i - 59:i + 1])
        rows.append(r)
    return rows[-60:]


def _fetch_quote(code: str) -> dict:
    from scripts.fetch_morning_nxt import _fetch_quote as fq
    return fq(code)


def _hi250(code: str, today_s: str, today_high: float | None) -> tuple[float | None, int]:
    from scripts.fetch_stock_data import fetch_daily_history
    try:
        df = fetch_daily_history(code, pages=26)
    except Exception as e:
        logger.warning(f"[{code}] 일봉 실패: {e}")
        return None, 0
    if df is None or not len(df):
        return today_high, 1 if today_high else 0
    df = df[df["date"].astype(str).str.replace(".", "-").str[:10] < today_s]
    vals = [float(x) for x in df.head(249)["high"].tolist()] + ([today_high] if today_high else [])
    return (max(vals) if vals else None), len(vals)


# 시장 전체 시황·순위 기사 — 종목 뉴스 목록에 섞여 오지만 그 종목 소식이 아니다(제목에 종목명이 있으면 남긴다)
_MARKET_NEWS = ("서울데이터랩", "코스피", "코스닥", "증시", "인기 검색", "장 초반", "시황")


def _news_titles(code: str, name: str, since: str, until: str, n: int = 2) -> list[dict] | None:
    """since·until: YYYYMMDDHHMM. 그 사이 기사 n건 — 제목에 종목명이 든 것 먼저, 같은 조건이면 최근 것 먼저(원문 제목).
    조회 실패는 None, 기사가 없으면 빈 목록."""
    from scripts.fetch_news import NEWS_URL
    from scripts.naver_api import get_json
    try:
        g = get_json(NEWS_URL.format(code=code), {"pageSize": 30, "page": 1}) or []
    except Exception as e:
        logger.warning(f"[{code}] 기사 실패: {e}")
        return None
    out, seen = [], set()
    items = [it for grp in g for it in (grp.get("items") or [])]
    for it in sorted(items, key=lambda it: str(it.get("datetime")), reverse=True):
        dt = str(it.get("datetime", ""))
        title = html.unescape(str(it.get("titleFull") or it.get("title") or "")).strip()
        if not title or title[:18] in seen or not since <= dt[:12] <= until:
            continue
        if name not in title and any(w in title for w in _MARKET_NEWS):
            continue
        seen.add(title[:18])
        out.append({"title": title, "office": it.get("officeName"), "named": name in title,
                    "time": f"{dt[4:6]}/{dt[6:8]} {dt[8:10]}:{dt[10:12]}"})
    out.sort(key=lambda t: not t["named"])      # 정렬이 안정적이라 최근순은 유지된다
    return out[:n]


def _same_theme(code: str, themes: list[dict], members: dict, quotes: dict, n: int = 5) -> dict | None:
    """그 종목이 속한 테마 중 오늘 등락률이 가장 높은 테마와, 그 안 거래대금 상위 n종목(자기 빼고).
    2026-12-28까지는 등락률 상위 30개 테마에서만 찾아 자주 비었다 → 전체 테마(theme_members.json)에서 찾는다."""
    for t in themes:                              # 등락률 높은 순
        codes = members.get(str(t.get("no"))) or []
        if code not in codes:
            continue
        mates = sorted((m for m in codes if m != code and m in quotes), key=lambda m: -(quotes[m].get("tv") or 0))[:n]
        if mates:
            return {"name": t.get("name"), "chg": t.get("chg"),
                    "mates": [(quotes[m]["name"], quotes[m]["chg"]) for m in mates]}
    return None


def collect_extra(d: dict) -> dict:
    """market_brief.collect() 결과(d)에 점검 카드용 자료를 더한다. 14:20 실행에서만."""
    from scripts import market_history as mh
    from scripts.naver_api import fetch_stock_default, fetch_group_list, to_float
    now: datetime = d["now"]
    today_s = now.date().isoformat()
    x: dict = {"time": now.strftime("%H:%M")}

    for code in ("KOSPI", "KOSDAQ"):
        try:
            x[f"idx_{code}"] = _index_rows(code, today_s)
        except Exception as e:
            logger.warning(f"[{code}] 지수 일봉 실패: {e}")
            x[f"idx_{code}"] = []

    hist = [r for r in mh.load() if r.get("slot") == "1535" and r.get("date", "") < today_s][-5:]
    x["hist"] = [{"date": r["date"], "kospi": _f(r.get("kospi_idx_tv_eok")), "kosdaq": _f(r.get("kosdaq_idx_tv_eok")),
                  "top5": _f(r.get("top5_pct")), "adl": _f(r.get("adl_pct")), "lu": r.get("limit_up")} for r in hist]

    # 오늘 정규장 시가·고가·저가(지금까지) — 15:35 저장과 같은 API
    today_ohlc: dict[str, tuple] = {}
    try:
        for r in fetch_stock_default(trade_type="KRX", market_type="ALL", order_type="marketSum"):
            o, h, l = to_float(r.get("openPrice")), to_float(r.get("highPrice")), to_float(r.get("lowPrice"))
            if o and h and l:
                today_ohlc[str(r.get("itemcode") or "")] = (o, h, l)
    except Exception as e:
        logger.warning(f"오늘 시가·고가·저가 실패: {e}")
    days = _closed_days(today_s, 3)
    closes = {day: _load_close(day) for day in days}
    prev = closes[days[-1]] if days else {}
    x["days"] = [d_[5:].replace("-", "/") for d_ in days] + [today_s[5:].replace("-", "/")]

    def bars(code: str, price: float | None) -> list:
        out = []
        for day in days:
            r = closes[day].get(code)
            vals = tuple(_f(r.get(k)) for k in ("시가", "고가", "저가", "현재가")) if r else None
            out.append(vals if vals and all(vals) else None)
        t = today_ohlc.get(code)
        out.append((t[0], t[1], t[2], price) if t and price else None)
        return out

    price = (d.get("krx_price") or {})
    # 관심이 새로 붙는가 이미 붙어 있었나(2026-10-28 사용자 "많은 사람이 나와 같은 뷰를 보고 있는건지") — 전일 순위·최근 5일 상위 10 횟수
    hist = _rank_history(today_s, d.get("rank_universe"))
    ranks = [h for h in hist if h]
    last = hist[-1] if hist else {}          # 저장이 빠진 날을 건너뛰어 그 전날을 "전일"로 쓰지 않는다(GPT 검토 10-28)
    x["rank_days"] = len(ranks)
    top = []
    for i, r in enumerate((d.get("day_top") or [])[:10], 1):
        code = r["code"]
        f = dict(r, rank=i, new=bool(prev) and code not in prev)
        f["bars"] = bars(code, price.get(code))
        th = (today_ohlc.get(code) or (None, None))[1]
        hi, n = _hi250(code, today_s, th)
        cur = price.get(code)
        f["vs_hi"] = round((cur / hi - 1) * 100, 1) if (hi and cur) else None
        f["n_days"] = n
        f["prev_rank"] = (last.get(code) or 999) if last else None
        f["top10_cnt"] = sum(1 for h in ranks if h.get(code, 99) <= 10)
        q = _fetch_quote(code)
        f["nxt_ok"] = q["nxt_eligible"] if q["krx_close"] is not None else None    # None = 조회 실패
        top.append(f)
    x["top10"] = top

    # 상한가(29.5% 이상) — 상장 첫날은 따로. 상위 5만 기사·테마를 붙인다.
    lus = d.get("limit_up_rows") or []
    x["new_listings"] = [r for r in lus if prev and r["code"] not in prev]
    real = [r for r in lus if not (prev and r["code"] not in prev)]
    real.sort(key=lambda r: -(r.get("tv_eok") or 0))
    x["limit_n"] = len(real)
    since = (days[-1].replace("-", "") + "1530") if days else today_s.replace("-", "") + "0000"
    until = now.strftime("%Y%m%d%H%M")
    themes, members = [], {}
    try:
        from scripts.theme_members import load as load_members
        members = {str(t["no"]): [str(c) for c in t["codes"]] for t in (load_members() or {}).get("themes") or []}
        themes = sorted(({"no": t.get("no"), "name": t.get("name"), "chg": to_float(t.get("changeRate"))}
                         for t in fetch_group_list("theme") if to_float(t.get("changeRate")) is not None),
                        key=lambda t: -t["chg"])
    except Exception as e:
        logger.warning(f"테마 구성 실패: {e}")
    lim = []
    for r in real[:5]:
        lim.append({**r, "news": _news_titles(r["code"], r["name"], since, until),
                    "theme": _same_theme(r["code"], themes, members, d.get("quotes") or {})})
    x["limit_top"] = lim
    x["limit_rest"] = [r["name"] for r in real[5:]]
    return x


# ── 그리기 ──────────────────────────────────────────────────────────────
def _stamp(d: dict, x: dict) -> str:
    now: datetime = d["now"]
    # 2026-12-16 사용자: '마감 전 잠정'·'판정 칸 없음'은 헷갈린다 — 출처와 시각만
    return f"네이버 {now.month:02d}/{now.day:02d}({_WD[now.weekday()]}) {x['time']} 기준"


def _head(c, no, who, q, src):
    c.rect(0, 0, W, 15, "#1b2230")
    c.text(3, 4.5, f"{no}  {who}", size=11, color="#c9d1e0")
    c.text(3, 10.5, q, size=16, color="white", bold=True)
    c.text(97, 4.5, src, size=9, color="#9aa4b5", ha="right")


def _foot(c, y, stamp, extra=None):
    c.hline(y)
    if extra:
        c.text(3, y + 3.5, extra, size=9, color=ORANGE)
        y += 4
    c.text(3, y + 3.5, stamp, size=8.5, color=SUB)
    return y + 7


def _candles(c, rows, x0, x1, top, h):
    vals = [r[k] for r in rows for k in ("high", "low")] + [r[k] for r in rows for k in ("ma20", "ma60") if r.get(k)]
    lo, hi = min(vals), max(vals)
    step = (x1 - x0) / len(rows)
    def X(i): return x0 + step * (i + 0.5)
    def Y(v): return top + h - (v - lo) / ((hi - lo) or 1) * h
    span = hi - lo
    unit = 100 if span > 600 else (50 if span > 250 else 20)
    lv = (int(lo // unit) + 1) * unit
    while lv < hi:
        c.ax.plot([x0, x1], [Y(lv), Y(lv)], color="#eeeeee", linewidth=0.8, zorder=0)
        c.text(x1 + 0.3, Y(lv), f"{lv:,.0f}", size=7.5, color=SUB)
        lv += unit * (2 if span / unit > 8 else 1)
    for i in range(0, len(rows) - 1, 10):
        c.text(X(i), top + h + 3, rows[i]["date"][5:].replace("-", "/"), size=8, color=SUB, ha="center")
    c.text(X(len(rows) - 1), top + h + 3, rows[-1]["date"][5:].replace("-", "/"), size=8, color=INK, ha="center", bold=True)
    for key, col in (("ma60", "#9aa4b5"), ("ma20", ORANGE)):
        pts = [(X(i), Y(r[key])) for i, r in enumerate(rows) if r.get(key)]
        if pts:
            xs, ys = zip(*pts)
            c.ax.plot(xs, ys, color=col, linewidth=1.4, zorder=1)
    for i, r in enumerate(rows):
        col = UP if r["close"] > r["open"] else (DOWN if r["close"] < r["open"] else FLAT)
        c.ax.plot([X(i), X(i)], [Y(r["high"]), Y(r["low"])], color=col, linewidth=0.8, zorder=2)
        yt, yb = Y(max(r["open"], r["close"])), Y(min(r["open"], r["close"]))
        c.ax.add_patch(c.plt.Rectangle((X(i) - step * 0.35, yt), step * 0.7, max(yb - yt, 0.15),
                                       facecolor=col, edgecolor=col, zorder=3))


def _mini(c, x0, x1, ymid, hh, bars) -> int:
    ok = [b for b in bars if b]
    if not ok:
        return 0
    lo, hi = min(b[2] for b in ok), max(b[1] for b in ok)
    step = (x1 - x0) / len(bars)
    def Y(v): return ymid + hh / 2 - (v - lo) / ((hi - lo) or 1) * hh
    for i, b in enumerate(bars):
        if not b:
            continue
        o, h, l, cl = b
        col = UP if cl > o else (DOWN if cl < o else FLAT)
        xc = x0 + step * (i + 0.5)
        c.ax.plot([xc, xc], [Y(h), Y(l)], color=col, linewidth=0.9, zorder=2)
        yt, yb = Y(max(o, cl)), Y(min(o, cl))
        c.ax.add_patch(c.plt.Rectangle((xc - step * 0.3, yt), step * 0.6, max(yb - yt, 0.12),
                                       facecolor=col, edgecolor=col, zorder=3))
    return len(ok)


def _card_index(d, x, out, stamp):
    from scripts.market_brief import _macro_line
    c = _Canvas(130)
    _head(c, "1/5", "돌팬티 9강 · 2시 30분 점검 ①", "지수가 오르나, 내리나", "9강 사전 점검 6단계")
    y = 20
    idx = d.get("index") or {}
    for code, key in (("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")):
        rows = x.get(f"idx_{code}") or []
        chg = idx.get(f"{key}_chg")
        c.text(3, y, code, size=12, bold=True)
        lvl = idx.get(f"{key}_level") or (rows[-1]["close"] if rows else None)
        c.text(20, y, "-" if lvl is None else f"{lvl:,.2f}", size=13, bold=True)
        c.text(40, y, _pct(chg), size=12, color=_tone(chg), bold=True)
        if rows and rows[-1].get("ma20") and rows[-1].get("ma60"):
            last = rows[-1]
            g20 = (last["close"] / last["ma20"] - 1) * 100
            g60 = (last["close"] / last["ma60"] - 1) * 100
            c.text(97, y, f"20일선 대비 {g20:+.1f}% · 60일선 대비 {g60:+.1f}%", size=10, color=SUB, ha="right")
        if len(rows) >= 10:
            _candles(c, rows, 3, 91, y + 4, 30)
        else:
            c.text(3, y + 15, "지수 일봉 수집 실패", size=10, color=SUB)
        y += 44
    c.text(3, y - 2, "일봉 · 빨강 양봉 · 파랑 음봉 · 주황 선 20일선 · 회색 선 60일선 · 오늘 봉은 지금까지", size=8.5, color=SUB)
    ml = _macro_line(d)
    if ml:
        c.text(3, y + 3, ml, size=9, color=INK)
        y += 4
    c.save(out, _foot(c, y + 2, stamp))


def _card_money(d, x, out, stamp):
    """시장의 돈 한 장 — 거래대금 / 시장 전체 수급 / 쏠림(2026-12-28 사용자 결정으로 세 장을 합침)."""
    c = _Canvas(134)
    _head(c, "2/5", "돌팬티 9강 ②⑥ · 미모사 5강 순서 1", "시장에 돈이 들어오나 · 누가 사나 · 몰렸나", "9강 · 5강")
    # 거래대금
    ci = d.get("cmp_idx") or {}
    y = 20
    c.text(3, y, "거래대금", size=12, bold=True)
    c.text(97, y, "주식 · 정규장, 지금까지", size=9, color=SUB, ha="right")
    for i, (nm, k, col) in enumerate((("코스피", "kospi", KOSPI_C), ("코스닥", "kosdaq", KOSDAQ_C))):
        xx = 3 + i * 48
        c.box(xx, y + 4, 46, 15)
        c.text(xx + 3, y + 9, nm, size=10.5, color=col, bold=True)
        c.text(xx + 43, y + 9, _tv(d.get(f"{k}_idx_tv_eok")), size=16, bold=True, ha="right")
        prog = ci.get(f"progress_{k}")
        c.text(xx + 3, y + 15.5, f"전일 같은 시각 대비 {_pct(ci.get(f'{k}_vs_prev'), 1)} · 전일 하루치의 {'-' if prog is None else f'{prog}%'}",
               size=8.5, color=INK)
    rows = list(x.get("hist") or []) + [{"date": "", "kospi": d.get("kospi_idx_tv_eok"),
                                           "kosdaq": d.get("kosdaq_idx_tv_eok"), "today": True}]
    vmax = max(((r.get("kospi") or 0) + (r.get("kosdaq") or 0)) for r in rows) or 1
    base = 65
    for j, r in enumerate(rows):
        xx = 6 + j * 15.5
        hk = 16 * (r.get("kospi") or 0) / vmax
        hq = 16 * (r.get("kosdaq") or 0) / vmax
        a = 0.45 if r.get("today") else 1.0
        c.rect(xx, base - hk, 9, hk, KOSPI_C, alpha=a)
        c.rect(xx, base - hk - hq, 9, hq, KOSDAQ_C, alpha=a)
        c.text(xx + 4.5, base - hk - hq - 2, _tv((r.get("kospi") or 0) + (r.get("kosdaq") or 0)), size=8, ha="center")
        lab = "오늘(지금까지)" if r.get("today") else r["date"][5:].replace("-", "/")
        c.text(xx + 4.5, base + 2.7, lab, size=8.5, color=INK if r.get("today") else SUB, ha="center")
    # 수급 — 시장 전체만, 종목별은 뺐다
    y = 75
    c.hline(y - 3.5, color=LINE)
    c.text(3, y, "수급", size=12, bold=True)
    c.text(97, y, "오늘 순매수(잠정)", size=9, color=SUB, ha="right")
    who = (("개인", "personal"), ("기관", "inst"), ("외국인", "foreign"))
    for j, (lab, _) in enumerate(who):
        c.text(41 + j * 28, y + 5.5, lab, size=10, color=SUB, ha="right")
    for i, (mk, nm) in enumerate((("KOSPI", "코스피"), ("KOSDAQ", "코스닥"))):
        yy = y + 11.5 + i * 6.5
        fl = (d.get("flow") or {}).get(mk) or {}
        c.text(3, yy, nm, size=11.5, bold=True)
        for j, (_, k) in enumerate(who):
            v = fl.get(k)
            c.text(41 + j * 28, yy, "-" if v is None else f"{v:+,.0f}억", size=12.5, color=_tone(v), bold=True, ha="right")
    # 쏠림 — 오늘 값만
    y = 102
    c.hline(y - 4, color=LINE)
    c.text(3, y, "쏠림", size=12, bold=True)
    c.text(97, y, "오늘 값", size=9, color=SUB, ha="right")
    for i, (nm, v, unit, note) in enumerate((("상위 5종목 비중", d.get("top5_pct"), "%", "KRX+NXT ÷ 시장 전체"),
                                            ("오른 종목 비율", d.get("adl_pct"), "%", "보합 제외"),
                                            ("상한가", x.get("limit_n"), "개", "상장 첫날 제외"))):
        xx = 3 + i * 32
        c.box(xx, y + 4, 30, 17)
        c.text(xx + 3, y + 8, nm, size=9.5, color=INK)
        c.text(xx + 3, y + 13.5, "-" if v is None else f"{v:.0f}{unit}", size=17, bold=True)
        c.text(xx + 3, y + 18.7, note, size=8, color=SUB)
    c.save(out, _foot(c, y + 24, stamp))


def _card_top10(d, x, out, stamp):
    """거래대금 상위 10 한 장 — 순위·등락·거래대금·NXT·250일 고가 대비·일봉(2026-12-28 사용자 결정으로 두 장을 합침)."""
    from scripts.market_brief import nights_note
    rows = x.get("top10") or []
    days = x.get("days") or []
    nd = x.get("rank_days") or 0
    c = _Canvas(56 + len(rows) * 9.6)
    _head(c, "3/5", "돌팬티 9강 ③ · 미모사 5강 순서 3·4", "어디에 돈이 몰렸나 · 신고가 부근인가 · NXT 되나", "9강 · 5강")
    y = 20
    for xx, s, ha in ((3, "순위", "left"), (9, "종목", "left"), (44, "등락", "right"), (60, "거래대금", "right"),
                      (78, "250일 고가 대비", "right"), (81, f"{days[0]} → {days[-1]}" if days else "최근 4일 일봉", "left")):
        c.text(xx, y, s, size=9, color=SUB, ha=ha)
    c.hline(y + 2.5)
    y -= 1.2
    for i, r in enumerate(rows):
        y += 9.6
        if i:
            c.hline(y - 3.9, color=LINE)
        twin, new = r["code"] in TWIN_CODES, r.get("new")
        if twin:
            c.rect(1.5, y - 3.5, 97, 8.8, "#fff4e0")
        c.text(4.5, y, str(r["rank"]), size=11, bold=True, ha="center")
        c.text(9, y, r["name"], size=11, bold=twin)
        if new:
            c.text(9, y + 3.8, "상장 첫날", size=8, color=SUB)
        elif nd:
            pr = r.get("prev_rank")
            prev_s = "전일 저장 없음" if pr is None else (f"전일 {pr}위" if pr <= 99 else "전일 100위 밖")
            c.text(9, y + 3.8, f"{prev_s} · {nd}일 중 {r.get('top10_cnt', 0)}번", size=8, color=SUB)
        c.text(44, y, _pct(r.get("chg")), size=11, color=_tone(r.get("chg")), bold=True, ha="right")
        c.text(60, y, _tv(r.get("total_eok")), size=11, ha="right")
        nx, ok = r.get("nxt_eok") or 0, r.get("nxt_ok")
        if ok is False:
            c.text(60, y + 3.8, "NXT 거래 불가", size=8, color=INK, bold=True, ha="right")
        else:
            nx_s = _tv(nx) if nx > 0 else ("미확인" if ok is None else "-")
            c.text(60, y + 3.8, f"NXT {nx_s}", size=8, color=SUB, ha="right")
        v, n = r.get("vs_hi"), r.get("n_days") or 0
        c.text(78, y, "-" if v is None or new else f"{v:+.1f}%", size=11, ha="right")
        if 0 < n < 250 and not new:
            c.text(78, y + 3.8, f"상장 {n}일째", size=8, color=SUB, ha="right")
        if not _mini(c, 81, 98, y + 0.6, 6, r.get("bars") or []):
            c.text(81, y, "일봉 없음", size=8.5, color=SUB)
    y += 9.5
    c.text(3, y, "거래대금 = KRX+NXT · 주황 줄 = 투탑 · 봉 = KRX 정규장, 종목마다 자기 범위 · 오늘 봉은 지금까지", size=8, color=SUB)
    y += 4
    c.text(3, y, (f"'{nd}일 중 몇 번' = 최근 {nd}거래일(15:35 저장분) 거래대금 상위 10에 든 횟수 · " if nd else "") + "NXT - = 상위 100 밖",
           size=8, color=SUB)
    y += 5
    nx_day = d.get("next_day")
    lead = f"다음 거래일 {nx_day.month:02d}/{nx_day.day:02d} ({_WD[nx_day.weekday()]}) {nights_note(d)}  ·  " if nx_day else ""
    c.text(3, y, lead + "판단은 카드 봇에 먼저 적어 주세요", size=10, color=INK, bold=True)
    c.save(out, _foot(c, y + 4, stamp))


def _wrap(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def _card_limit(d, x, out, stamp):
    lim = x.get("limit_top") or []
    c = _Canvas(60 + max(len(lim), 1) * 26 + 5 * len(x.get("new_listings") or []))
    _head(c, "4/5", "돌팬티 9강 · 2시 30분 점검 ④⑤", "상한가는 무엇이고, 같은 테마는 같이 움직였나", "9강 00:02:05")
    y = 21
    if not lim:
        c.text(3, y, "상한가(29.5% 이상, 상장 첫날 제외) 없음", size=11, color=SUB)
        y += 13
    for i, f in enumerate(lim):
        if i:
            c.hline(y - 4.2, color=LINE)
        c.text(3, y, f["name"], size=13, bold=True)
        c.text(36, y, _pct(f.get("chg")), size=11.5, color=UP, bold=True)
        c.text(97, y, f"거래대금 {_tv(f.get('tv_eok'))}", size=10.5, color=SUB, ha="right")
        y += 5.2
        c.text(3, y, "뉴스", size=9.5, color=SUB)
        news = f.get("news")
        if not news:
            c.text(12, y, "기사 조회 실패" if news is None else "전 거래일 15:30부터 지금까지 이 종목 기사 없음", size=9.5, color=SUB)
            y += 4.6
        for n in news or []:
            c.text(12, y, _wrap(n["title"], 44), size=10, color=INK if n["named"] else SUB)
            c.text(97, y, n["time"], size=8.5, color=SUB, ha="right")
            y += 4.6
        th = f.get("theme")
        c.text(3, y, "관련", size=9.5, color=SUB)
        if not th:
            c.text(12, y, "네이버 테마에 속하지 않은 종목", size=9.5, color=SUB)
            y += 4.6
        else:
            c.text(12, y, f"{th['name']} 테마 {_pct(th.get('chg'), 1)}", size=10, bold=True)
            y += 4.6
            for j, (nm, ch) in enumerate(th["mates"]):       # 한 줄에 셋, 등락률은 오르내림 색
                xx = 12 + (j % 3) * 29
                if j and j % 3 == 0:
                    y += 4.4
                nm = _wrap(nm, 9)
                c.text(xx, y, nm, size=9.5)
                c.text(xx + 27, y, _pct(ch, 1), size=9.5, color=_tone(ch), bold=True, ha="right")
            y += 4.6
        y += 4.4
    rest = x.get("limit_rest") or []
    if rest:
        c.hline(y - 4.2, color=LINE)
        c.text(3, y - 0.5, f"상한가 {x.get('limit_n')}개 중 거래대금 상위 5개만 자세히", size=9, color=SUB)
        y += 4
        c.text(3, y - 0.5, _wrap("나머지: " + " · ".join(rest[:8]), 70), size=9, color=SUB)
        y += 4.5
    for r in x.get("new_listings") or []:
        c.text(3, y - 0.5, f"상장 첫날(상한가 아님): {r['name']} {_pct(r.get('chg'))} · 거래대금 {_tv(r.get('tv_eok'))}", size=9, color=SUB)
        y += 4.5
    c.save(out, _foot(c, y - 1.5, stamp, "뉴스는 제목 원문입니다. 회색은 제목에 종목명이 없는 기사, 오른 원인인지는 확인되지 않았습니다."))


CARDS = (_card_index, _card_money, _card_top10, _card_limit)


def build(d: dict, out_dir: Path) -> list[Path]:
    """점검 카드 4장(CARDS). 자료 수집·그리기가 실패한 장은 건너뛴다(빈 목록이면 호출부가 예전 카드로)."""
    try:
        x = collect_extra(d)
    except Exception as e:
        logger.warning(f"점검 카드 자료 수집 실패: {e}")
        return []
    stamp = _stamp(d, x)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, fn in enumerate(CARDS, 1):
        p = out_dir / f"check_{i}.png"
        try:
            fn(d, x, p, stamp)
            paths.append(p)
        except Exception as e:
            logger.warning(f"점검 카드 {i} 그리기 실패: {e}")
    return paths
