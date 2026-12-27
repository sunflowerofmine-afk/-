# scripts/pipeline.py
"""시황 알림 파이프라인 — 전 종목 수집 → 랭킹 저장 → 시황 알림 → 원자료·카드 스냅샷 저장"""

import sys
import logging
import argparse
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from config.settings import LOG_DIR, ENABLE_NXT_FETCH
from scripts.market_calendar import get_now_kst, is_trading_day, get_run_type
from scripts.storage import save_raw, save_processed
from scripts import fetch_market_data
from scripts import ranking as rnk
from scripts.ranking import filter_excluded_stocks
from scripts import notifier as ntf


def _setup_logging(timestamp_str: str):
    date_str = timestamp_str.split("_")[0]
    log_file = LOG_DIR / f"{date_str}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def run(preview: bool = False):
    if preview:
        ntf.set_preview_mode(True)
    now = get_now_kst()
    timestamp_str = now.strftime("%Y-%m-%d_%H%M")
    _setup_logging(timestamp_str)
    logger = logging.getLogger(__name__)
    run_time = now.strftime("%Y-%m-%d %H:%M")
    run_type = get_run_type(now)

    logger.info(f"=== 파이프라인 시작: {run_time} KST ({run_type}) ===")

    # ── 비거래일 체크 ────────────────────────────────────────
    import os as _os
    _force = _os.getenv("FORCE_RUN", "").lower() in ("1", "true", "yes")
    if not _force and not is_trading_day(now.date()):
        msg = (
            f"<b>[종가베팅 봇]</b>\n"
            f"{run_time} KST\n"
            f"오늘은 비거래일(주말/공휴일)입니다. 수집을 건너뜁니다."
        )
        ntf.send_message(msg)
        logger.info("비거래일 → 종료")
        return

    # ── 1. 전 종목 수집 ──────────────────────────────────────
    logger.info("전 종목 데이터 수집 시작...")
    raw_data = fetch_market_data.run()
    index_levels = fetch_market_data.fetch_index_levels()
    logger.info(f"지수 수준: KOSPI={index_levels.get('kospi_level')} KOSDAQ={index_levels.get('kosdaq_level')}")

    if not raw_data:
        ntf.send_message(f"<b>[오류]</b> {run_time} KST\n데이터 수집 실패")
        logger.error("수집 실패 → 종료")
        return

    # raw 저장
    for market_name, df in raw_data.items():
        save_raw(df, market_name, timestamp_str)

    # 전체 합치기
    all_df = pd.concat(raw_data.values(), ignore_index=True)

    # ── 1-1. NXT 데이터 합산 (2차/수동 실행 시) ─────────────────
    if run_type in ("2차", "수동") and ENABLE_NXT_FETCH:
        try:
            from scripts.fetch_nxt_data import fetch_nxt_quant, merge_nxt_into_df
            logger.info("NXT 거래상위 수집 시작...")
            nxt_dict = fetch_nxt_quant()
            if nxt_dict:
                all_df = merge_nxt_into_df(all_df, nxt_dict)
            else:
                logger.warning("NXT 수집 결과 없음 — KRX 데이터만 사용")
        except Exception as e:
            logger.warning(f"NXT 수집 실패 (무시, KRX만 사용): {e}")

    # ── 2. 제외 필터 + 1차 가격 필터 (raw 저장 이후 적용) ──────
    filtered_df = filter_excluded_stocks(all_df)
    tv_df       = filtered_df  # 거래대금 Top20용: 가격필터 전 (시장 전체 현황)
    filtered_df = rnk.apply_price_filter(filtered_df)

    # ── 3. 랭킹 계산 ────────────────────────────────────────
    gainers      = rnk.get_top_gainers(filtered_df)
    top_tv       = rnk.get_top_trading_value(tv_df)  # 가격필터 전 df: 하락 종목 포함
    intersection = rnk.get_intersection(gainers, top_tv)

    # processed 저장
    save_processed(gainers,      "top_gainers",  timestamp_str)
    save_processed(top_tv,       "top_tv",        timestamp_str)
    save_processed(intersection, "intersection",  timestamp_str)

    logger.info(
        f"랭킹 계산 완료 - 상승률Top{len(gainers)} / "
        f"거래대금Top{len(top_tv)} / 교집합{len(intersection)}"
    )

    # ── 시황 알림 — 봇의 유일한 알림 (2026-09-11) ──────────────────────────
    # 후보 계산·대시보드는 2026-11-28에 껐고 2026-12-22에 연결을 끊었다(사용자 결정).
    # 옛 코드는 git 기록(2026-12-22 이전 pipeline.py)에 있다.
    try:
        from scripts import market_brief as _mb
        _brief = _mb.collect(now, run_type, raw_data=raw_data, merged_df=all_df,
                             index_levels=index_levels)
        # 숫자 파일을 먼저 만든다 — 14:20 한 장과 카드 봇이 같은 파일을 쓴다. 14:20은 14:28 카드를 위해 바로 push
        _snap = _mb.save_app_snapshot(_brief)
        if _snap and _brief.get("slot") == "1420":
            _mb.push_app_snapshot()
        _mb.send(_brief, _snap)
        # 15:35만 — 종베 시뮬레이터 문제지 재료(2026-09-27). 알림 뒤라 발송 시각과 무관.
        # 실패하면 소리 없이 한 줄 알린다 — 11-06부터 경고 로그만 남고 6거래일 동안 몰랐다(2026-11-13)
        if _mb.save_sim_snapshot(_brief) is None and _brief.get("slot") == "1535":
            from scripts.notifier import send_private
            send_private("⚠ 15:35 시뮬레이터 스냅샷 저장 실패 — 실행 로그의 '시뮬레이터 스냅샷 저장 실패' 줄 확인", silent=True)
    except Exception as e:
        logger.error(f"시황 알림 실패: {e}")

    logger.info("=== 파이프라인 완료 ===")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true",
                        help="TELEGRAM_CHAT_ID_DEV로만 발송 (단체방 제외)")
    args = parser.parse_args()
    run(preview=args.preview)
