# scripts/morning_card.py
"""아침 브리핑 카드 한 장 — 위에서 아래로 판단 순서(밤사이 시황 → 미국 지수 → 주요 종목 → 유가·환율 → 이벤트 → 보유).

2026-11-05 사용자: "가독성이 좀 더 좋았으면 좋겠어. 화려한 이미지는 필요 없어. 다만 가독성이 최대한 좋게 시간을 아낄 수 있도록".
칸 구성은 하이닉스 시초 갭과의 순위상관(필라 반도체 0.62, 마이크론 0.60, TSMC 0.51, 2년) + 준돌 장전 4대 매크로.
주요 종목은 2026-11-05 측정 기준: 애플·마이크로소프트·메타·알파벳·아마존은 최근 120일 상관이 0 근처라 뺐다(실적은 이벤트 칸에 나온다).
테슬라는 LG에너지솔루션 갭, 이튼은 전력망 테마 쪽으로 넣었다.
해석 문구 없이 숫자만. 그리는 데 실패하면 morning_briefing이 텍스트로 대신 보낸다.

2026-12-10 사용자 "단순 숫자가 아닌 밤사이 흐름을 보여주는 선형 그래프로": 위쪽 숫자 칸을 밤사이 선 그래프로 바꿨다.
% 기준은 둘: 선물·유가·환율 = 한국 마감(직전 거래일 15:30) 때 가격 대비 / 미국 종목·지수 = 미국 전일 종가 대비(시간외 포함).
가로축은 모든 칸이 같은 시간축(회색 띠 = 미국 정규장).
세로축은 칸마다 다르지만 최소 폭을 둬서(지수·종목 2%p, 환율 0.6%p, VIX 10%p) 작은 움직임이 크게 보이지 않게 했다.
분봉을 못 받은 날은 예전 숫자 칸(전일 종가 대비)으로 그린다.
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from scripts.market_card import _Canvas, FLAT, INK, SUB, PANEL, W, _pct, _tone

_BAND, _ZERO = "#e6e9ef", "#9aa0aa"
_SPAN = {"달러/원": 0.6, "VIX": 10.0}   # 세로축 최소 폭(%p), 나머지 2.0
_GROUPS = [("선물 · 유가 · 환율 — 한국 마감 대비", ["S&P 선물", "다우 선물", "WTI", "달러/원"]),
           ("미국 지수 · 종목 — 미국 전일 종가 대비(시간외 포함)",
            ["필라 반도체", "EWY", "VIX", "SKHY", "마이크론", "샌디스크", "엔비디아", "TSMC", "AMD", "테슬라", "이튼"])]

_WD = ["월", "화", "수", "목", "금", "토", "일"]
_MAX_LINE = 46   # 글자 크기 11.5에서 한 줄에 들어가는 글자 수


def _tile(c, x, y, w, h, label, big, tone, size=20, sub="", sub_tone=SUB):
    c.box(x, y, w, h, PANEL)
    c.text(x + 2, y + 3.6, label, size=10.5, color=SUB)
    if sub:
        c.text(x + w - 2, y + h - 4.2, sub, size=12.5, color=sub_tone, ha="right", bold=True)
    c.text(x + 2, y + h - 4.2, big, size=size, color=tone, bold=True)


def _line(c, y, s, size=11.5, color=INK, bold=False):
    c.text(3, y, s if len(s) <= _MAX_LINE else s[:_MAX_LINE - 1] + "…", size=size, color=color, bold=bold)


def _pct_tile(c, x, y, w, h, label, v, size=20):
    _tile(c, x, y, w, h, label, _pct(v), _tone(v), size)


def _xmap(night: dict):
    """가로축 = 모든 칸 시각의 합집합 순서(0..1). 평일 밤은 5분마다 무언가 돌아 시간과 거의 비례하고,
    주말·휴장처럼 아무것도 안 도는 구간만 접힌다."""
    import bisect
    ts = sorted({t for s in night["series"].values() for t in s["t"]})
    n = max(len(ts) - 1, 1)
    return lambda t: min(bisect.bisect_left(ts, t), len(ts) - 1) / n, ts


def _yrange(pct: list[float], span: float) -> tuple[float, float]:
    lo, hi = min(min(pct), 0.0), max(max(pct), 0.0)
    if hi - lo < span:
        mid = (hi + lo) / 2
        lo, hi = mid - span / 2, mid + span / 2
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def _plot(c, x, y, w, h, s, fx, us, span, lw=1.6):
    """칸 하나: 미국 정규장 띠 · 0선(점선) · 선 · 끝점. 세로 범위를 돌려준다."""
    for a, b in us:
        c.rect(x + w * fx(a), y, w * max(fx(b) - fx(a), 0.004), h, _BAND)
    lo, hi = _yrange(s["pct"], span)
    yy = lambda v: y + h - (v - lo) / (hi - lo) * h
    c.ax.plot([x, x + w], [yy(0), yy(0)], color=_ZERO, lw=0.8, ls=(0, (3, 2)))
    tone = _tone(round(s["pct"][-1], 2))
    xs, ys = [x + w * fx(t) for t in s["t"]], [yy(v) for v in s["pct"]]
    c.ax.plot(xs, ys, color=tone, lw=lw, solid_joinstyle="round")
    c.ax.plot(xs[-1:], ys[-1:], "o", ms=3.2 if lw < 2 else 4.5, color=tone)
    return lo, hi, yy


def _nice_ticks(lo: float, hi: float) -> list[float]:
    step = next(s for s in (0.25, 0.5, 1, 2, 5, 10, 20) if (hi - lo) / s <= 5)
    k = int(lo // step) + 1
    return [round(v * step, 2) for v in range(k, int(hi // step) + 1)]


def _night_block(c, d: dict, y: float) -> float:
    night = d["night"]
    ser, base = night["series"], night["base"]
    fx, ts = _xmap(night)
    us = night.get("us") or []
    c.text(3, y, "가로축 = 한국 마감부터 지금까지(모든 칸 같은 시간) · 회색 띠 = 미국 정규장", size=10, color=SUB)
    y += 4.5

    nq = ser.get("나스닥 선물")
    if nq:
        c.section(y, f"나스닥 선물 — 한국 마감({base.month:02d}/{base.day:02d} 15:30) 대비")
        c.text(97, y, _pct(nq["pct"][-1]), size=17, color=_tone(round(nq["pct"][-1], 2)), ha="right", bold=True)
        y += 11
        x0, w, h = 11, 86, 30
        lo, hi, yy = _plot(c, x0, y, w, h, nq, fx, us, 2.0, lw=2.2)
        for v in _nice_ticks(lo, hi):
            if v:
                c.ax.plot([x0, x0 + w], [yy(v), yy(v)], color="#eeeeee", lw=0.6, zorder=0)
            c.text(x0 - 1, yy(v), f"{v:+g}%" if v else "0", size=8.5, color=SUB, ha="right")
        seen: dict[str, str] = {}   # 지난 일(지표 발표·실적) — 세로 점선 위에 번호, 이름은 축 아래 한 줄. 같은 시각은 하나로
        for t, name in d.get("marks") or []:
            key = f"{t:%H:%M}"
            if ts[0] <= t <= ts[-1] and key not in seen:
                seen[key] = name
                xm = x0 + w * fx(t)
                c.ax.plot([xm, xm], [y, y + h], color="#7a808b", lw=0.8, ls=(0, (1, 1.5)))
                c.text(xm, y - 1.8, "①②③④⑤⑥"[len(seen) - 1], size=9, color=INK, ha="center")
            if len(seen) == 6:
                break
        ticks = [(ts[0], f"{base:%H:%M}", "left")]
        r30 = lambda t: t + timedelta(minutes=(-t.minute % 30) if t.minute % 30 >= 15 else -(t.minute % 30))
        for a, b in us:   # 지수 5분봉 마지막 칸이 15:55(ET)로 끝나는 날이 있어 30분 단위로 맞춰 적는다
            ticks += [(a, f"{r30(a):%H:%M} 개장", "center"), (b, f"{r30(b):%H:%M} 마감", "center")]
        end = ts[-1]   # 월요일 아침이면 마지막 값이 토요일 새벽이다 — 날짜가 다르면 날짜를 붙인다
        ticks.append((end, f"{end:%H:%M}" if end.date() == d["now"].date() else f"{end.month}/{end.day} {end:%H:%M}", "right"))
        for t, lab, ha in ticks:
            c.text(x0 + w * fx(t), y + h + 2.6, lab, size=8.5, color=SUB, ha=ha)
        y += h + 7
        if seen:
            c.text(3, y - 1.2, "  ".join(f"{'①②③④⑤⑥'[i]} {k} {v}" for i, (k, v) in enumerate(seen.items())),
                   size=9, color=SUB)
            y += 5

    for title, labels in _GROUPS:
        c.section(y, title)
        y += 4.5
        for i, lab in enumerate(labels):
            tx, ty = 3 + 23.67 * (i % 4), y + 17.5 * (i // 4)
            c.box(tx, ty, 23, 16.5, PANEL)
            s = ser.get(lab)
            name = lab
            if s and lab in ("WTI", "달러/원", "VIX"):
                name = f"{lab} {s['px']:,.1f}" if lab != "WTI" else f"{lab} {s['px']:,.2f}"
            c.text(tx + 1.5, ty + 3, name, size=9.5, color=SUB)
            if not s:
                c.text(tx + 21.5, ty + 3, "-", size=12, color=FLAT, ha="right", bold=True)
                c.text(tx + 1.5, ty + 10, "조회 실패", size=9, color=SUB)
                continue
            v = s["pct"][-1]
            c.text(tx + 21.5, ty + 3.1, _pct(v), size=12, color=_tone(round(v, 2)), ha="right", bold=True)
            _plot(c, tx + 1.5, ty + 6, 20, 9, s, fx, us, _SPAN.get(lab, 2.0))
        y += 17.5 * ((len(labels) + 3) // 4) + 3
    return y


def _numbers_block(c, d: dict, y: float) -> float:
    """분봉을 못 받은 날 — 예전 숫자 칸(미국 전일 종가 대비)."""
    c.section(y, "밤사이 시황")
    y += 5
    # 코스피200 야간선물은 2026-11-17 사용자 요청으로 뺐다("내가 직접 확인하는게 나을거같애")
    tiles = [("나스닥 선물", d.get("nq_fut")), ("EWY", d.get("EWY"))]
    for i, (label, v) in enumerate(tiles):
        _pct_tile(c, 3 + 48 * i, y, 46, 14.5, label, v)
    y += 20
    c.section(y, "미국 지수 · 전일 종가")
    y += 5
    for i, (label, v) in enumerate((("나스닥", d.get("nasdaq")), ("S&P500", d.get("sp500")),
                                    ("다우", d.get("dow")), ("필라 반도체", d.get("sox")))):
        _pct_tile(c, 3 + 23.67 * i, y, 23, 11.5, label, v, size=14)
    y += 16

    stocks = d.get("stocks") or []
    if stocks:
        c.section(y, "주요 종목 · 전일 종가")
        y += 5
        for i, (label, v) in enumerate(stocks):
            _pct_tile(c, 3 + 23.67 * (i % 4), y + 12.5 * (i // 4), 23, 11.5, label, v, size=14)
        y += 12.5 * ((len(stocks) + 3) // 4) + 3.5

    c.section(y, "유가 · 환율 · 변동성")
    y += 5
    wti, krw, vix = d.get("wti"), d.get("usdkrw"), d.get("vix")
    _tile(c, 3, y, 30, 11.5, "WTI", f"{wti:,.2f}" if wti else "-", INK, 14, _pct(d.get("wti_pct")), _tone(d.get("wti_pct")))
    _tile(c, 35, y, 30, 11.5, "달러/원", f"{krw:,.0f}" if krw else "-", INK, 14, _pct(d.get("usdkrw_pct")), _tone(d.get("usdkrw_pct")))
    _tile(c, 67, y, 30, 11.5, "VIX", f"{vix:.1f}" if vix else "-", INK, 14, _pct(d.get("vix_pct")), _tone(d.get("vix_pct")))
    return y + 16


def build(d: dict, out: Path) -> Path:
    now = d["now"]
    c = _Canvas(320)
    c.rect(0, 0, W, 10, "#1b2230")
    c.text(3, 5, f"아침 브리핑  {now.month:02d}/{now.day:02d} ({_WD[now.weekday()]})", size=17, color="white", bold=True)
    c.text(97, 5, f"{now:%H:%M} 기준", size=11, color="#c9d1e0", ha="right")

    y = 15
    y = _night_block(c, d, y) if d.get("night") else _numbers_block(c, d, y)

    done, sched = d.get("done") or [], d.get("sched") or []
    if done or sched or d.get("macro_failed"):
        c.section(y, "이벤트")
        y += 5.5
        if done:
            c.text(3, y, "지난 브리핑 이후 실적", size=10, color=SUB)
            y += 4.6
            for e in done:
                _line(c, y, e)
                y += 5
        if sched:
            y += 0.8 if done else 0
            c.text(3, y, "다음 브리핑 전까지 (한국 시각)", size=10, color=SUB)
            y += 4.6
            for s in sched:
                _line(c, y, s)
                y += 5
        if d.get("macro_failed"):
            c.text(3, y, "지표 일정 조회 실패", size=10, color=SUB)
            y += 5
        y += 2

    pos = d.get("pos") or []
    c.section(y, f"보유 {len(pos)}건" if pos else "보유 없음")
    y += 5.5
    for p in pos:
        _line(c, y, p["head"], size=12.5, bold=True)
        y += 5.2
        for s in p["lines"]:
            _line(c, y, s)
            y += 5
    if pos and d.get("pre_open"):
        y += 0.5
        c.text(3, y, "08:00부터 08:50이 대응 창", size=11.5, color=FLAT, bold=True)
        y += 5
    return c.save(out, y + 1.5)
