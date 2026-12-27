# scripts/brief_one.py
"""14:20 시황 한 장 — 카드 봇 1단계부터 5단계 순서의 질문 다섯 개에 숫자로만 답한다(2026-12-28 사용자: "최대한 알기 쉽게").

입력은 `data/app/<날짜>_1420.json`(save_app_snapshot 결과) 하나다. 카드 봇과 같은 파일을 읽으므로 두 화면의 숫자가 어긋나지 않는다.
해석·추천 문구는 넣지 않는다. 없는 값은 빼거나 "자료 없음"으로 적는다. 실패하면 None → 호출부가 예전 카드로 보낸다.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

from scripts.market_card import _Canvas, UP, DOWN, INK, SUB, W, _tone

logger = logging.getLogger(__name__)
_WD = "월화수목금토일"
BLUE_BAR, GRAY_BAR, HILITE = "#33475b", "#c9ced6", "#fff4d6"
BIG, MID, BODY, SMALL = 25, 18, 15.5, 13        # 휴대폰에서 읽히는 크기(가로 1080픽셀 기준)


def _won(eok) -> str:
    if eok is None:
        return "-"
    return f"{eok / 10000:.1f}조" if eok >= 10000 else f"{eok:,.0f}억"


def _p(v, digits=1) -> str:
    return "-" if v is None else f"{v:+.{digits}f}%"


def _short(name: str, n: int = 12) -> str:
    s = re.sub(r"\(.*?\)", "", str(name or "")).strip() or str(name or "")
    return s if len(s) <= n else s[: n - 1] + "…"


def _q(c, y, no, title) -> float:
    c.rect(0, y, W, 7, "#eef1f5")
    c.text(3, y + 3.6, f"{no}  {title}", size=MID, bold=True)
    return y + 7


def _high_text(x: dict, chg=None) -> tuple[str, str]:
    """60일 최고가와의 거리. 상장한 지 60일이 안 되면 그렇게 적는다."""
    v, days = x.get("vs60"), x.get("days") or 0
    if v is None and (chg or 0) > 30.5:      # 가격제한폭(30%)을 넘는 등락은 상장 첫날뿐
        return "상장 첫날 (공모가 대비)", SUB
    if v is None:
        return "최고가 자료 없음", SUB
    span = "60일" if days >= 60 else "상장 뒤"
    if v >= 0:
        return f"{span} 최고가 넘음", UP
    return f"{span} 최고가보다 {abs(v):.0f}% 아래", SUB


def draw(s: dict, out: Path) -> Path:
    c = _Canvas(260.0)
    d = date.fromisoformat(s["date"])
    c.rect(0, 0, W, 10, "#1b2230")
    c.text(3, 5.2, f"{d.month}월 {d.day}일 ({_WD[d.weekday()]}) {s.get('time', '')} 시황", size=20, color="white", bold=True)
    c.text(97, 5.2, "마감 전 숫자", size=SMALL, color="#c9d1e0", ha="right")

    # 1 지수
    y = _q(c, 12, 1, "지수는 오르나, 내리나")
    for j, (nm, k) in enumerate((("코스피", "kospi"), ("코스닥", "kosdaq"))):
        x, v = 3 + j * 49, s.get(k) or {}
        c.text(x, y + 5, nm, size=BODY, bold=True)
        c.text(x + 13, y + 5, _p(v.get("chg"), 2), size=BIG, color=_tone(v.get("chg")), bold=True)
        c.text(x + 34, y + 5.3, f"{v['level']:,.0f}" if v.get("level") else "-", size=SMALL, color=SUB)
    ks = s.get("kospi") or {}
    if ks.get("level") and ks.get("ma20_prev"):
        g = (ks["level"] / ks["ma20_prev"] - 1) * 100
        c.text(3, y + 11.5, f"코스피는 최근 20일 평균보다 {abs(g):.1f}% {'위' if g >= 0 else '아래'}", size=BODY)
        y += 6.5
    y += 10.5

    # 2 거래대금
    y = _q(c, y, 2, "시장에 돈이 들어오나") + 5
    tv = s.get("tv") or {}
    pairs = []
    for nm, k in (("코스피", "kospi"), ("코스닥", "kosdaq")):
        now, ch = tv.get(f"{k}_eok"), tv.get(f"{k}_vs_prev")
        pairs.append((nm, now, now / (1 + ch / 100) if now and ch is not None and ch > -100 else None, ch))
    vmax = max([v for p in pairs for v in p[1:3] if v] or [1])
    for nm, now, prev, ch in pairs:
        c.text(3, y + 2.3, nm, size=BODY, bold=True)
        for i, (lab, v, col) in enumerate((("직전일 이 시각", prev, GRAY_BAR), ("오늘", now, BLUE_BAR))):
            yy = y + i * 4.6
            c.text(32.5, yy, lab, size=SMALL, color=SUB if i == 0 else INK, ha="right", bold=i == 1)
            w = 38 * (v or 0) / vmax
            c.rect(34, yy - 1.5, w, 3, col)
            c.text(35.2 + w, yy, _won(v), size=SMALL, bold=i == 1)
        c.text(97, y + 2.3, _p(ch, 0), size=20, color=_tone(ch), ha="right", bold=True)
        y += 11.5
    up = s.get("adl_pct")
    if up is not None:
        c.text(3, y, f"오른 종목 {up:.0f}%", size=BODY, color=UP, bold=True)
        c.text(97, y, f"내린 종목 {100 - up:.0f}%", size=BODY, color=DOWN, ha="right", bold=True)
        c.rect(3, y + 2.6, 94 * up / 100, 2.4, UP, alpha=0.75)
        c.rect(3 + 94 * up / 100, y + 2.6, 94 * (100 - up) / 100, 2.4, DOWN, alpha=0.75)
        y += 9

    # 3 테마
    y = _q(c, y, 3, "돈은 어느 테마로 갔나") + 5
    flow = (s.get("theme_flow") or {}).get("themes") or []
    if flow:
        vmax = max(t.get("eok") or 0 for t in flow[:5]) or 1
        for i, t in enumerate(flow[:5]):
            nm = _short(t.get("theme"), 17)
            c.text(3, y, f"{i + 1}. {nm}", size=BODY if len(nm) <= 12 else SMALL, bold=True)
            w = 36 * (t.get("eok") or 0) / vmax
            c.rect(47, y - 1.6, w, 3.2, BLUE_BAR)
            c.text(48.2 + w, y, _won(t.get("eok")), size=SMALL, bold=True)
            c.text(6.4, y + 4, " · ".join(str(x) for x in (t.get("leaders") or [])[:3]), size=SMALL, color=SUB)
            y += 9
    else:
        c.text(3, y, "자료 없음", size=BODY, color=SUB)
        y += 6
    sh = s.get("two_top_share_pct")
    if sh is not None:
        c.text(3, y, f"삼성전자와 SK하이닉스가 시장 거래대금의 {sh:.0f}% (위 테마에는 없음)", size=SMALL, color=SUB)
        y += 5

    # 4 종목
    y = _q(c, y, 4, "가장 많이 거래된 종목") + 5
    st = s.get("stocks") or {}
    for i, r in enumerate((s.get("day_top") or [])[:7]):
        x = st.get(r.get("code")) or {}
        txt, col = _high_text(x, r.get("chg"))
        if col == UP:
            c.rect(0, y - 2.8, W, 5.6, HILITE)
        c.text(3, y, f"{i + 1}. {_short(r.get('name'), 9)}", size=BODY, bold=True)
        c.text(40, y, _won(r.get("total_eok")), size=BODY, ha="right")
        c.text(56, y, _p(r.get("chg")), size=BODY, color=_tone(r.get("chg")), ha="right", bold=True)
        c.text(97, y, txt, size=SMALL, color=col, ha="right", bold=col == UP)
        y += 5.8
    seen = {r.get("code") for r in (s.get("day_top") or [])[:7]}
    nh = [x for x in s.get("new_highs") or [] if (x.get("vs60") or -1) >= 0 and (x.get("total_eok") or 0) >= 1500 and x.get("code") not in seen][:4]
    if nh:
        y += 1.5
        c.text(3, y, "이 밖에 최고가를 넘은 종목 (거래대금 1,500억 이상)", size=SMALL, color=SUB)
        y += 5.2
        for x in nh:
            c.text(3, y, f"· {_short(x.get('name'), 9)}", size=BODY, bold=True)
            c.text(40, y, _won(x.get("total_eok")), size=BODY, ha="right")
            c.text(56, y, _p(x.get("chg")), size=BODY, color=_tone(x.get("chg")), ha="right", bold=True)
            c.text(97, y, f"평소 거래의 {x['tv_x']:.1f}배" if x.get("tv_x") else "", size=SMALL, color=SUB, ha="right")
            y += 5.6
    y += 0.5

    # 5 밤
    y = _q(c, y, 5, "오늘 밤에 무엇이 있나") + 5
    fu = s.get("futures") or {}
    c.text(3, y, "나스닥 선물", size=BODY)
    c.text(25, y, _p(fu.get("나스닥선물"), 2), size=BODY, color=_tone(fu.get("나스닥선물")), bold=True)
    n = s.get("nights")
    if n:
        c.text(97, y, f"다음 거래일까지 {n}밤", size=BODY, color="#c2570c" if n > 1 else INK, ha="right", bold=n > 1)
    y += 5.8
    ev = s.get("events")
    if ev is None:
        lines = ["일정 자료 없음"]
    else:
        mac = ev.get("macro")
        lines = ["지표 일정 조회 실패"] if mac is None else [f"{e['when']}  " + (e['title'] if str(e['title']).startswith(str(e['country'])) else f"{e['country']} {e['title']}") for e in mac]
        lines += [f"{e['when']}  {e['name']} 실적" for e in ev.get("earnings") or []]
        if not lines:
            lines = ["큰 지표 발표와 미국 빅테크 실적 없음"]
    for ln in lines[:4]:
        c.text(3, y, ln if len(ln) <= 44 else ln[:43] + "…", size=BODY)
        y += 5.2
    if len(lines) > 4:
        c.text(3, y, f"그 밖에 {len(lines) - 4}건은 카드 봇 5단계에", size=SMALL, color=SUB)
        y += 5
    return c.save(out, y + 1)


def build(s: dict | None, out_dir: Path) -> Path | None:
    if not s:
        return None
    try:
        return draw(s, out_dir / f"{s['date']}_{s.get('slot', '')}.png")
    except Exception as e:
        logger.warning(f"시황 한 장 그리기 실패: {e}")
        return None
