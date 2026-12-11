"""알림 출력 스모크 — 모든 분기를 한 번씩 렌더해 본다. 네트워크 없이 돈다.

왜 필요한가: `import` 성공은 아무것도 보장하지 않는다. 파이썬은 함수 안의
전역 이름을 **호출 시점에** 찾기 때문에, 정의가 사라진 이름이 있어도 import는
통과하고 그 함수가 실제로 불릴 때 죽는다. 2026-09-08 15:35 대시보드가 그렇게
죽었다(`_OBS_TAG_COLOR`). 그날 14:25·04:51 실행은 멀쩡했다 — 관찰 후보가
있는 날에만 그 분기를 타기 때문이다.

그래서 **분기마다 한 번씩 실제로 렌더**한다. 데이터가 있는 날/없는 날을 모두 태운다.

    python -m scripts.smoke_render        # 실패하면 exit 1
    python -m scripts.smoke_render -v     # 렌더 결과도 출력
"""

from __future__ import annotations

import argparse
import sys
import traceback

_MARKET = {"kospi_total_tv_eok": 298000, "kosdaq_total_tv_eok": 64000}

_BASE_EXTRA = {
    "tv_1500_count": 6, "market_regime": "약세", "market_subtype": "",
    "market_adl": 0.38, "market_direction": "", "limit_up_count": 0,
    "limit_up_names": [], "kospi_level": 6980.2, "kospi_chg": -0.8,
    "kosdaq_level": 818.3, "kosdaq_chg": -1.5,
    "index_regime": {"kospi_regime": "혼조", "kosdaq_regime": "약세"},
    "core_count": 0, "top5_concentration_pct": 46.8, "risk_appetite": "중립",
    "buy_review_count": 0, "largecap_count": 0, "twotop_count": 0, "macro": {},
}

_CAND = [{"name": "한화오션", "code": "042660", "change_pct": 6.31,
          "trading_value": 241_000_000_000, "nxt_dominant": True,
          "patterns": {"pattern_type_label": "당일돌파형"}}]

_SECTORS = [{"sector_name": "반도체와반도체장비", "market_ratio_pct": 18.4,
             "tv_eok": 12000, "change_pct": 2.1}]


def _cases():
    """(이름, run_type, extra 덮어쓸 값, 후보, 섹터) — 분기를 고루 태운다."""
    full = dict(_BASE_EXTRA, limit_up_count=3, limit_up_names=["삼부토건", "우진", "이화공영"],
                core_count=1, buy_review_count=1, macro={"usdkrw": 1346.0, "usdkrw_chg": -1.0},
                market_direction="상승")
    yield "1차 · 후보 있음", "1차", dict(full), _CAND, _SECTORS
    yield "1차 · 빈 날", "1차", dict(_BASE_EXTRA), [], []
    yield "2차 15:35 · 대형주 지연", "2차", dict(full, largecap_deferred=True), _CAND, _SECTORS
    yield "2차 17:50 · 대형주 정상", "2차", dict(full, largecap_count=3), _CAND, _SECTORS
    yield "2차 · 투탑 과매도", "2차", dict(full, twotop_count=2, largecap_deferred=True), _CAND, _SECTORS
    yield "수동 19:30", "수동", dict(full, largecap_count=2), _CAND, _SECTORS
    yield "2차 · 전부 빈 값", "2차", dict(_BASE_EXTRA), [], []
    # 대시보드가 죽은 날 — 알림이 그 사실을 말해야 한다(9/3·9/8이 조용히 죽었다)
    yield "2차 · 대시보드 실패", "2차", dict(full, dashboard_ok=False), _CAND, _SECTORS


def _check_market_summary(verbose: bool) -> list[str]:
    from scripts.notifier import format_market_summary
    fails = []
    for name, rt, extra, cands, secs in _cases():
        try:
            msg = format_market_summary(
                _MARKET, "2026-09-09 15:35", rt, extra=extra,
                leading_sectors=secs,
                pattern_counts={"당일돌파형": len(cands)} if cands else {},
                core_candidates=cands,
            )
            assert msg and "종가베팅" in msg, "본문이 비었다"
            # 1차만 잠정 표기가 붙어야 한다 — 2026-09-08 시각 오표기 회귀 방지
            if rt == "1차":
                assert "잠정" in msg, "1차인데 '(마감 전 잠정)' 표기가 없다"
            else:
                assert "잠정" not in msg, "1차가 아닌데 잠정 표기가 붙었다"
            # 마감 전은 1차뿐이다 — 19:30이 '종가 진입 준비'로 나가던 회귀 방지
            if rt != "1차":
                assert "종가 진입 준비" not in msg, "마감 후 실행에 '종가 진입 준비' 문구"
            # ── 출력 계약 — 입력에 넣은 것이 출력에 나오는가 ──────────────
            # 2026-09-07까지 leading_sectors를 넘기고도 본문에서 안 썼고
            # (format_sector_section은 정의만 되고 호출된 적이 없다), 상한가는
            # 건수만 나가고 종목명이 없었다. 둘 다 에러가 아니라 "조용한 누락"이라
            # 실행 로그로는 절대 드러나지 않는다.
            if secs:
                head = secs[0]["sector_name"].split("와")[0].split("(")[0].strip()
                assert head in msg, f"주도섹터 '{head}'를 넘겼는데 본문에 없다"
            if extra.get("limit_up_names"):
                first = extra["limit_up_names"][0]
                assert first in msg, f"상한가 '{first}'를 넘겼는데 본문에 없다"
            if cands:
                assert cands[0]["name"] in msg, "핵심 후보 종목명이 본문에 없다"
            if extra.get("macro", {}).get("usdkrw"):
                assert "환율" in msg, "거시를 넘겼는데 본문에 없다"
            # 대시보드 실패는 반드시 눈에 보여야 한다. 성공한 날엔 안 보여야 한다.
            if extra.get("dashboard_ok") is False:
                assert "대시보드 생성 실패" in msg, "대시보드가 죽었는데 알림이 조용하다"
            else:
                assert "대시보드 생성 실패" not in msg, "멀쩡한데 실패 문구가 붙었다"

            if verbose:
                print(f"\n----- {name} -----\n{msg}")
        except Exception as e:
            fails.append(f"[시장요약] {name}: {e}")
            if verbose:
                traceback.print_exc()
    return fails


def _check_dashboard_sections(verbose: bool) -> list[str]:
    """대시보드 섹션 — 데이터가 있어야만 타는 분기를 강제로 태운다."""
    from scripts._dashboard_sections import (
        _section_recent_base_pool, compute_daily_gate, compute_largecap_gate,
    )
    fails = []
    obs = [
        {"종목명": "A", "종목코드": "000001", "pattern_type_label": "재돌파형",
         "intraday_gap_pct": -1.2, "close_from_base_high_pct": -3.4, "today_tv_ratio": 1.8},
        {"종목명": "B", "종목코드": "000002", "pattern_type_label": "고가수축형",
         "intraday_gap_pct": -7.0, "close_from_base_high_pct": -9.1, "today_tv_ratio": 0.6},
    ]
    for label, arg in (("관찰 후보 있음", obs), ("관찰 후보 없음", [])):
        try:
            html = _section_recent_base_pool(arg)
            if arg:
                assert "obs-notice" in html, "관찰 후보 섹션이 비었다"
            if verbose:
                print(f"[대시보드] {label}: {len(html)}자")
        except Exception as e:
            fails.append(f"[대시보드] {label}: {e}")

    try:
        for args in ((0, None, None, None, None, None), (3, "강세", 0.6, 38.0, "우호", 2)):
            assert compute_daily_gate(*args)[0]
        assert compute_largecap_gate(3, 0)[0] == "추세 관찰"
        assert compute_largecap_gate(0, 2)[0] == "과매도 반등 관찰"
        assert compute_largecap_gate(0, 0)[0] == "자리 없음"
        # 안 돌린 것과 미룬 것은 화면에서 같은 말이어야 한다 — 둘 다 "아직 안 봤다".
        for kw in ({"deferred": True}, {"largecap_ran": False}):
            assert compute_largecap_gate(0, 0, **kw)[0] == "집계 중", kw
        # 미룬 실행에서는 후보가 있어도 아직 못 본 상태다(집계 전 값이 새어나오면 안 됨).
        assert compute_largecap_gate(4, 0, deferred=True)[0] == "집계 중"
    except Exception as e:
        fails.append(f"[게이트] {e}")

    fails += _check_gate_banner(verbose)
    fails += _check_header_time(verbose)
    return fails


def _check_header_time(verbose: bool) -> list[str]:
    """헤더 기준시각 — 표시된 시각이 실제 스냅샷과 같아야 한다.

    2026-09-08까지 알림이, 09-09까지 대시보드가 실행 종류로 시각을 되짚었다
    ({"1차": "14:50", "2차": "17:50"}). 1차가 14:20으로 당겨지고 2차가 15:35·17:50
    두 번이 되면서 15:35 대시보드가 "기준시각 17:50"으로 나갔다. 마감 스냅샷을
    NXT 반영본으로 읽게 만드는 오표기라 돈이 걸린다.
    """
    import re
    from scripts._dashboard_sections import _section_header
    fails = []
    for snap, rt in (("1420", "1차"), ("1535", "2차"), ("1750", "2차"), ("1930", "수동")):
        try:
            html = _section_header({
                "metadata": {"date": "2026-09-09", "snapshot_time": snap,
                             "run_time": f"2026-09-09 {snap[:2]}:{snap[2:]}", "run_type": rt},
                "market_summary": {"kospi_tv_eok": 298000, "kosdaq_tv_eok": 64000},
            })
            m = re.search(r"기준시각\s*([0-9:]+)", html)
            assert m, "기준시각 표기가 없다"
            want = f"{snap[:2]}:{snap[2:]}"
            assert m.group(1) == want, f"{want}이어야 하는데 {m.group(1)}로 표시된다"
            if verbose:
                print(f"[헤더] {snap}({rt}) → 기준시각 {m.group(1)}")
        except Exception as e:
            fails.append(f"[헤더] {snap}({rt}): {e}")
    return fails


def _check_gate_banner(verbose: bool) -> list[str]:
    """게이트 배너 **배선** — 함수가 맞아도 넘기는 값이 틀리면 화면은 틀린다.

    2026-09-03~09-09: `_daily_gate`가 run_type을 `market_summary`에서 읽었는데
    실제로는 `metadata`에만 있었다. 늘 None이라 모든 대시보드가 실행 종류·후보
    건수와 무관하게 "추세는 2차 집계"로 나갔다. 9/9 17:50은 대형주 4건을 찾고도
    미집계로 표시됐다. 순수 함수 테스트로는 절대 안 잡힌다 — 함수는 옳았다.
    그래서 report_data 모양 그대로 넣고 **배너 문자열**을 본다.
    """
    from scripts._dashboard_sections import _daily_gate
    lc = [{"종목명": "SK하이닉스", "종목코드": "000660"}] * 4
    base = {"metadata": {"run_type": "2차", "date": "2026-09-09"},
            "market_summary": {"market_regime": "강세", "market_adl": 0.6,
                               "index_regime": {"kosdaq_regime": "강세"},
                               "risk_appetite": "우호"},
            "core_candidates": [], "twotop_oversold": []}
    cases = [
        ("관찰 완료 · 후보 4건", dict(base, largecap_ran=True, largecap_candidates=lc),
         ["추세 관찰", "4건"], ["집계 중", "자리 없음"]),
        ("관찰 완료 · 후보 0건", dict(base, largecap_ran=True, largecap_candidates=[]),
         ["자리 없음"], ["추세 관찰", "집계 중"]),
        ("알림 뒤로 미룸(1차·15:35)", dict(base, largecap_ran=False, largecap_candidates=[]),
         ["집계 중", "잠시 뒤"], ["자리 없음", "2차 집계", "17:50에 집계"]),
    ]
    fails = []
    for name, data, must, never in cases:
        try:
            full = _daily_gate(data)
            # 개별주 줄에도 "자리 없음"이 나온다. 대형주 구간만 잘라서 본다.
            seg = full.split("대형주 트랙:")[1].split("※")[0]
            for w in must:
                assert w in seg, f"'{w}'가 대형주 줄에 없다"
            for w in never:
                assert w not in seg, f"'{w}'가 대형주 줄에 있으면 안 된다"
            html = full
            if verbose:
                import re
                print(f"[배너] {name}: "
                      + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()[:120])
        except Exception as e:
            fails.append(f"[배너] {name}: {e}")
    return fails


def _check_definitions() -> list[str]:
    """판정 정의 고정 — 값이 틀려도 코드는 잘 돌기 때문에 여기서만 잡힌다.

    승률 정의는 2026-09-07까지 `>= 0`이었고 판정이 코드 네 곳에 복사돼 있었다.
    283건 중 12건의 보합이 성공으로 집계돼 5개월간 승률이 48.1%가 아니라
    52.3%로 나가 있었다. 정의를 `review.is_win` 한 곳으로 모으고 여기서 고정한다.
    """
    from scripts.review import hit_pain_stop, is_win, krw_pnl
    fails = []
    # 금액 기준 판정 고정 — 사용자의 실제 규칙(감당 손절 50만/1회)이 여기 걸려 있다.
    # 1,000만원 포지션에서 -5%가 정확히 -50만원이다.
    for pct, want_krw, want_pain, why in [
        (-5.0,  -500_000, True,  "★ -5%가 감당 손절선(50만원)에 정확히 닿는다"),
        (-4.9,  -490_000, False, "그 안쪽은 감당 범위"),
        (-20.0, -2_000_000, True, "큰 갭하락은 당연히 초과"),
        (+3.0,   300_000, False, "이익이면 손절 판정 없음"),
    ]:
        if krw_pnl(pct) != want_krw:
            fails.append(f"[금액] krw_pnl({pct}) -> {krw_pnl(pct)}, 기대 {want_krw} ({why})")
        if hit_pain_stop(pct) is not want_pain:
            fails.append(f"[금액] hit_pain_stop({pct}) -> {hit_pain_stop(pct)}, 기대 {want_pain} ({why})")
    if krw_pnl(None) is not None or hit_pain_stop(None) is not None:
        fails.append("[금액] 결측(None)은 None이어야 한다")
    for pct, want, why in [
        (0.01, True, "미세 상승은 성공"),
        (0.0, False, "★ 보합은 실패다 — 5개월짜리 버그의 지점"),
        (-0.01, False, "미세 하락은 실패"),
        (10.0, True, "큰 상승은 성공"),
    ]:
        if is_win(pct) is not want:
            fails.append(f"[정의] is_win({pct}) → {is_win(pct)}, 기대 {want} ({why})")
    return fails


def _check_morning(verbose: bool) -> list[str]:
    """아침 브리핑 — 보유 종목 입력이 있는 경우와 없는 경우. 네트워크는 타지 않는다."""
    fails = []
    try:
        import tempfile
        from pathlib import Path
        from scripts import morning_briefing as mb
        from scripts import trades_store as ts
        store = Path(tempfile.mkdtemp())
        ts.record(1, 10, 1789000000, "매수 한화오션 95000 10주" + chr(10)
                  + "판 개별주 / 깨는가 92000 / 비중 900만", store=store)
        orig_pre, orig_us, orig_pos = mb._is_pre_open, mb._us_section, ts.open_positions
        mb._is_pre_open = lambda: True          # 08:00 이전 분기 강제
        mb._us_section = lambda: ""             # yfinance 생략
        orig_extra = mb._gap_extra
        mb._gap_extra = lambda: {"nq_fut": 0.5, "wti": 88.11, "wti_pct": -8.3}
        try:
            mb.ts.open_positions = lambda days=15, store=None, _s=store: orig_pos(400, _s)
            msg = mb.build_message()
            assert "08:00" in msg, "개장 전 문구가 없다"
            assert "한화오션" in msg and "92,000" in msg, "보유 종목·깨는가가 안 보인다"
            mb.ts.open_positions = lambda days=15, store=None: []
            msg2 = mb.build_message()
            assert "입력 없음" in msg2, "보유 없음 문구가 없다"
            if verbose:
                print("----- 아침 브리핑(보유 있음) -----")
                print(msg)
                print("----- (보유 없음) -----")
                print(msg2)
        finally:
            mb._is_pre_open, mb._us_section, mb._gap_extra = orig_pre, orig_us, orig_extra
            mb.ts.open_positions = orig_pos
        from datetime import datetime
        from scripts.morning_card import build as build_morning
        out = Path(tempfile.mkdtemp())
        full = {"now": datetime(2026, 11, 5, 7, 40), "pre_open": True, "macro_failed": True,
                "nq_fut": 1.1, "sox": -3.37, "stocks": [("마이크론", -5.78), ("샌디스크", None), ("SKHY", -1.01)],
                "EWY": 2.27, "nasdaq": 0.8, "sp500": 0.3, "dow": -0.4, "wti": 88.11, "wti_pct": -8.3,
                "usdkrw": 1342.0, "usdkrw_pct": -0.3, "vix": 16.6, "vix_pct": -20.4,
                "done": ["AMD EPS 2.09 / 예상 1.94 · 시간외 +3.00%"], "sched": ["11/06(금) 22:30 [미국] 비농업 고용 변화 예상 6.5만 · 이전 2.9만"],
                "pos": [{"head": "하이닉스  매수가 1,479,000 · 2주", "lines": ["손절가 1,449,420 (매수가 대비 -2.0%)"]}]}
        for v in (full, {"now": full["now"], "pre_open": True}):     # 값이 다 비어도 그려져야 한다
            assert build_morning(v, out / "m.png").exists(), "아침 카드 없음"
        # 밤사이 그래프(2026-12-10) — 칸 일부 없음 · 점 하나짜리 · 0만 있는 선 · 지난 일 세로선
        import math
        from datetime import timedelta
        from scripts.fetch_events import KST
        base = datetime(2026, 11, 4, 15, 30, tzinfo=KST)
        tt = [base + timedelta(minutes=5 * i) for i in range(1, 194)]
        night = {"base": base, "us": [(tt[95], tt[173])], "series": {
            "나스닥 선물": {"t": tt, "pct": [math.sin(i / 20) * 1.5 for i in range(len(tt))], "px": 26000.0},
            "WTI": {"t": tt, "pct": [0.0] * len(tt), "px": 82.0},
            "SKHY": {"t": tt[30:31], "pct": [-2.0], "px": 120.0}}}
        nv = dict(full, night=night, marks=[(tt[150], "FOMC 성명"), (tt[150], "미국 기준금리 결정"), (tt[170], "브로드컴 실적")])
        assert build_morning(nv, out / "n.png").exists(), "아침 카드(밤사이 그래프) 없음"
        assert "한국 마감" in mb.caption(dict(nv, nq_fut=1.2)), "아침 설명글 기준 표시 없음"
    except Exception as e:
        fails.append(f"[아침] {e}")
        if verbose:
            traceback.print_exc()
    return fails


def _check_market_card(verbose: bool) -> list[str]:
    """시황 카드 — 네 슬롯 × (값 있음 / 전부 빈 값). 카드가 None이면 알림이 텍스트로 떨어진다."""
    fails = []
    try:
        import tempfile
        from datetime import date, datetime
        from pathlib import Path
        from scripts.market_card import build
        out = Path(tempfile.mkdtemp())
        rows = [{"code": c, "name": n, "chg": ch, "krx_eok": k, "nxt_eok": nx, "total_eok": k + nx}
                for c, n, ch, k, nx in (("000660", "SK하이닉스", -0.17, 49985.8, 14812.2),
                                        ("005930", "삼성전자", 0.93, 40600.0, 20422.0),
                                        ("009150", "삼성전기", 1.93, 7975.8, 3500.0))]
        eve = [dict(r, price=100000.0, nxt_eve_eok=r["nxt_eok"] * 0.2, krx_am_eok=r["krx_eok"] * 0.03,
                    total_eok=r["nxt_eok"] * 0.2 + r["krx_eok"] * 0.03) for r in rows]
        full = {"index": {"kospi_level": 6870.81, "kospi_chg": -0.27, "kosdaq_level": 849.8, "kosdaq_chg": 0.38},
                "kospi_idx_tv_eok": 179931.0, "kosdaq_idx_tv_eok": 74498.0,
                "cmp_idx": {"kospi_vs_prev": -17.5, "kospi_vs_avg20": -15.5, "kosdaq_vs_prev": 25.6,
                            "kosdaq_vs_avg20": 12.6, "progress_kospi": 78, "progress_kosdaq": 81},
                "adl_pct": 31.8, "limit_up": 1, "top5_pct": 37.0,
                "limit_up_top": [{"name": "글로벌테크놀로지", "tv_eok": 10254.6}],
                "flow": {"KOSPI": {"date": "20260929", "foreign": -29030.0, "inst": 1211.0},
                         "KOSDAQ": {"date": "20260929", "foreign": -1291.0, "inst": 52.0}},
                "macro": {"usdkrw": 1357.3, "usdkrw_chg": -2.7}, "day_top": rows, "day_rows": rows,
                "nxt_eve_total_eok": 9120, "evening_merged": True, "krx_am_total_eok": 2310,
                "krx_price": {r["code"]: 99000.0 for r in rows}, "nxt_top": eve,
                "next_day": date(2026, 9, 30), "nights": 1}
        for slot, hm in (("1420", (14, 21)), ("1535", (15, 36)), ("1750", (17, 51)), ("1930", (19, 31))):
            for tag, extra in (("값 있음", full), ("빈 값", {})):
                d = dict(extra, now=datetime(2026, 9, 29, *hm), slot=slot)
                p = build(d, out / f"{slot}_{len(extra)}")
                if not p or not p.exists():
                    fails.append(f"[카드] {slot} {tag}: 렌더 실패")
                elif verbose:
                    print(f"카드 {slot} {tag}: {p}")
    except Exception as e:
        fails.append(f"[카드] {e}")
        if verbose:
            traceback.print_exc()
    return fails


def _check_check_cards(verbose: bool) -> list[str]:
    """14:20 점검 카드 7장 + 복기 카드 그리기 — 자료가 있을 때와 전부 비었을 때. 수집(네트워크)은 건너뛴다."""
    fails = []
    try:
        import tempfile
        from datetime import date, datetime
        from pathlib import Path
        from scripts import check_cards as cc
        out = Path(tempfile.mkdtemp())
        idx = [{"date": f"2026-09-{i:02d}", "open": 100 + i, "high": 103 + i, "low": 98 + i, "close": 101 + i,
                "ma20": 100.0 + i, "ma60": 99.0 + i} for i in range(1, 31)]
        bar = (100.0, 105.0, 98.0, 103.0)
        top = [{"code": "000660", "name": "SK하이닉스", "chg": 1.2, "total_eok": 50000.0, "nxt_eok": 10000.0, "rank": 1,
                "bars": [bar, None, bar, bar], "inst_days": 2, "frgn_days": -1, "vs_hi": -5.0, "n_days": 250, "new": False, "nxt_ok": True},
               {"code": "0015M0", "name": "신규", "chg": 35.0, "total_eok": 700.0, "nxt_eok": 0.0, "rank": 2,
                "bars": [None, None, None, bar], "inst_days": 0, "frgn_days": 0, "vs_hi": None, "n_days": 1, "new": True, "nxt_ok": False}]
        x_full = {"time": "14:21", "idx_KOSPI": idx, "idx_KOSDAQ": idx, "days": ["09/24", "09/25", "09/26", "09/29"],
                  "hist": [{"date": "2026-09-26", "kospi": 1.5e5, "kosdaq": 5e4, "top5": 33.0, "adl": 40.0, "lu": "3"}],
                  "top10": top, "limit_n": 1, "limit_rest": [], "new_listings": [{"name": "신규", "chg": 35.0, "tv_eok": 700.0}],
                  "limit_top": [{"name": "상한", "chg": 29.9, "tv_eok": 120.0,
                                 "news": {"title": "상한 공시", "office": "언론", "time": "09/29 10:00"},
                                 "theme": {"name": "테마", "chg": 2.0, "mates": [("동료", 1.0)]}}]}
        d_full = {"now": datetime(2026, 9, 29, 14, 21), "index": {"kospi_level": 101.0, "kospi_chg": 0.5},
                  "cmp_idx": {"kospi_vs_prev": 3.0, "progress_kospi": 70}, "kospi_idx_tv_eok": 1.2e5,
                  "flow": {"KOSPI": {"foreign": -100.0, "inst": 50.0, "personal": 50.0}},
                  "adl_pct": 40.0, "top5_pct": 33.0, "next_day": date(2026, 9, 30), "nights": 1}
        fns = (cc._card1, cc._card2, cc._card3, cc._card4, cc._card5, cc._card6, cc._card7)
        for tag, d, x in (("값 있음", d_full, x_full), ("빈 값", {"now": datetime(2026, 9, 29, 14, 21)}, {"time": "14:21"})):
            for i, fn in enumerate(fns, 1):
                p = out / f"check_{tag}_{i}.png"
                fn(d, x, p, "스모크")
                if not p.exists():
                    fails.append(f"[점검 카드] {i} {tag}: 렌더 실패")
        if verbose:
            print(f"점검 카드: {out}")
    except Exception as e:
        fails.append(f"[점검 카드] {e}")
        if verbose:
            traceback.print_exc()
    return fails


def _check_theme_heatmap(verbose: bool) -> list[str]:
    """14:20 테마 히트맵 — 고르기(투탑 분리·한 종목 한 테마)와 그리기. 네트워크 없이 가짜 테마·시세로."""
    fails = []
    try:
        import tempfile
        from pathlib import Path
        from scripts import theme_map as tm
        themes = [{"no": str(i), "name": f"테마{i}", "totalCnt": 5, "changeRate": 1.0, "totalAccAmount": 1e8 * (10 - i),
                   "riseCnt": 3, "fallCnt": 2} for i in range(10)]
        themes.append({"no": "99", "name": "코스피200 지수", "totalCnt": 5, "changeRate": 0, "totalAccAmount": 1e12})
        quotes = {"005930": {"name": "삼성전자", "chg": -0.5, "tv": 30000.0},
                  "000660": {"name": "SK하이닉스", "chg": 4.4, "tv": 40000.0}}
        members = {"99": ["005930", "000660"]}
        for i in range(10):
            codes = [f"{i}{j:05d}" for j in range(8)] + ["005930", "100000"]   # 100000 = 여러 테마에 걸친 종목
            members[str(i)] = codes
            for j, c in enumerate(codes[:8]):
                quotes[c] = {"name": f"종목{i}{j}", "chg": (j - 4) * 3.0, "tv": 100.0 * (8 - j)}
        g = tm.select_heat_groups(themes, members, quotes)
        names = [x["name"] for x in g]
        if names[0] != "반도체 투탑" or "코스피200 지수" in names or len(g) != 1 + tm.HEAT_THEMES:
            fails.append(f"[테마 히트맵] 고르기 이상: {names}")
        codes = [s["code"] for x in g[1:] for s in x["stocks"]]
        if len(codes) != len(set(codes)) or "005930" in codes:
            fails.append("[테마 히트맵] 한 종목이 두 테마에 들어갔거나 투탑이 아래 지도에 들어감")
        # 12-11 재발 방지: 테마와 따로 움직인 종목도 '어느 칸 종목인가'로 둔다 — 등락률만 가까운 엉뚱한 칸 금지
        # (로봇 -0.5% · 삼현 -1.9% → 방산 -2.1% 칸에 들어갔던 일)
        th2 = [{"no": "r", "name": "로봇", "changeRate": -0.5}, {"no": "h", "name": "휴머노이드", "changeRate": -0.4},
               {"no": "d", "name": "방산", "changeRate": -2.1}, {"no": "s", "name": "조선", "changeRate": -2.0}]
        q2 = {"777777": {"name": "삼현형", "chg": -1.9, "tv": 900.0}}
        m2 = {"r": ["777777"], "h": ["777777"], "d": ["777777"], "s": []}
        for k, pair, chg in (("r", "h", 3.0), ("d", "s", -3.0)):
            for j in range(5):
                q2[f"{k}{j}"] = {"name": f"{k}{j}", "chg": chg, "tv": 500.0 - j}
                m2[k].append(f"{k}{j}")
                m2[pair].append(f"{k}{j}")
        home2 = next((x["name"] for x in tm.select_heat_groups(th2, m2, q2)   # 투탑 없는 가짜 시세라 띠도 없다
                      for s in x["stocks"] if s["code"] == "777777"), None)
        if home2 not in ("로봇", "휴머노이드"):
            fails.append(f"[테마 히트맵] 여러 테마 종목 배치 이상: 삼현형 → {home2}")
        p = tm.render_heatmap(g, Path(tempfile.mkdtemp()) / "heat.png", "스모크", "스모크")
        if not p or not p.exists():
            fails.append("[테마 히트맵] 렌더 실패")
        if tm.render_heatmap([], Path(tempfile.mkdtemp()) / "x.png", "스모크", "스모크") is not None:
            fails.append("[테마 히트맵] 빈 입력에 그림을 만듦")
        if verbose:
            print(f"테마 히트맵: {p}")
    except Exception as e:
        fails.append(f"[테마 히트맵] {e}")
        if verbose:
            traceback.print_exc()
    return fails


def main() -> int:
    ap = argparse.ArgumentParser(description="알림·대시보드 출력 스모크")
    ap.add_argument("-v", "--verbose", action="store_true", help="렌더 결과도 출력")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    fails = (_check_market_summary(args.verbose)
             + _check_dashboard_sections(args.verbose)
             + _check_definitions()
             + _check_morning(args.verbose)
             + _check_market_card(args.verbose)
             + _check_check_cards(args.verbose)
             + _check_theme_heatmap(args.verbose))

    if fails:
        print(f"\n스모크 실패 {len(fails)}건")
        for f in fails:
            print(f"  - {f}")
        return 1
    print("스모크 통과 — 모든 분기 렌더 성공")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
