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

def _check_morning(verbose: bool) -> list[str]:
    """아침 브리핑 — 텍스트(카드 실패 때)와 카드. 네트워크는 타지 않는다. 보유·이벤트 칸은 2026-12-16 사용자 요청으로 뺐다."""
    fails = []
    try:
        import tempfile
        from pathlib import Path
        from scripts import morning_briefing as mb
        orig_us, orig_extra = mb._us_section, mb._gap_extra
        mb._us_section = lambda: ""             # yfinance 생략
        mb._gap_extra = lambda: {"nq_fut": 0.5, "wti": 88.11, "wti_pct": -8.3}
        try:
            msg = mb.build_message()
            assert "나스닥 선물" in msg, "갭 줄이 없다"
            assert "보유" not in msg and "이벤트" not in msg, "뺀 칸(보유·이벤트)이 텍스트에 남았다"
            if verbose:
                print("----- 아침 브리핑(텍스트) -----")
                print(msg)
        finally:
            mb._us_section, mb._gap_extra = orig_us, orig_extra
        from datetime import datetime
        from scripts.morning_card import build as build_morning
        out = Path(tempfile.mkdtemp())
        full = {"now": datetime(2026, 11, 5, 7, 40),
                "nq_fut": 1.1, "sox": -3.37, "stocks": [("마이크론", -5.78), ("샌디스크", None), ("SKHY", -1.01)],
                "EWY": 2.27, "nasdaq": 0.8, "sp500": 0.3, "dow": -0.4, "wti": 88.11, "wti_pct": -8.3,
                "usdkrw": 1342.0, "usdkrw_pct": -0.3, "vix": 16.6, "vix_pct": -20.4}
        for v in (full, {"now": full["now"]}):     # 값이 다 비어도 그려져야 한다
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
        cap = mb.caption(dict(nv, nq_fut=1.2))
        assert "한국 마감" in cap, "아침 설명글 기준 표시 없음"
        assert "보유" not in cap, "아침 설명글에 뺀 보유 표시가 남았다"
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


def _check_brief_one(verbose: bool) -> list[str]:
    """14:20 시황 한 장 — 값이 있을 때 · 일부만 · 전부 비었을 때."""
    fails = []
    try:
        import tempfile
        from pathlib import Path
        from scripts.brief_one import draw
        out = Path(tempfile.mkdtemp())
        base = {"date": "2026-12-24", "slot": "1420", "time": "14:21"}
        full = {**base, "kospi": {"level": 5265.6, "chg": 0.81, "ma20_prev": 5182.1}, "kosdaq": {"level": 736.6, "chg": -0.53},
                "tv": {"kospi_eok": 79037.0, "kosdaq_eok": 60278.0, "kospi_vs_prev": -14.6, "kosdaq_vs_prev": None},
                "adl_pct": 51.1, "two_top_share_pct": 21.1, "nights": 4, "futures": {"나스닥선물": 0.03},
                "theme_flow": {"themes": [{"theme": "피지컬 AI/휴머노이드 로봇", "eok": 6705, "leaders": ["현대차"]}]},
                "day_top": [{"code": "A", "name": "가", "chg": 1.0, "total_eok": 24265.0}, {"code": "B", "name": "첫날", "chg": 187.5, "total_eok": 900.0}],
                "stocks": {"A": {"vs60": 0.0, "days": 9}},
                "new_highs": [{"code": "C", "name": "다", "chg": 7.1, "total_eok": 2740, "vs60": 16.1, "tv_x": 8.9}],
                "events": {"macro": [{"when": "12-10 04:00", "country": "미국", "title": "FOMC 성명"}] * 6, "earnings": []}}
        for tag, v in (("값 있음", full), ("빈 값", base), ("일정 실패", {**base, "events": {"macro": None}})):
            if not draw(v, out / f"{len(v)}.png").exists():
                fails.append(f"[시황 한 장] {tag}: 렌더 실패")
    except Exception as e:
        fails.append(f"[시황 한 장] {e}")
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
    ap = argparse.ArgumentParser(description="알림 출력 스모크")
    ap.add_argument("-v", "--verbose", action="store_true", help="렌더 결과도 출력")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    fails = (_check_morning(args.verbose)
             + _check_market_card(args.verbose)
             + _check_brief_one(args.verbose)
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
