# scripts/fetch_morning_nxt.py
"""
아침 NXT 프리장 가격 수집 — 매일 08:52 KST 실행(cron-job.org workflow_dispatch).

★ 2026-11-17 개편(사용자 요청 "고쳐줘"):
   대상 = ① (없음 — 보유 종목은 2026-12-28 매매 기록을 카드 봇으로 합치며 뺐다)
          ② 투탑(삼성전자·SK하이닉스) — 항상 NXT 대상이라 수집 성공 여부의 기준이 된다
          ③ 전일 2차 신호 종목(있으면 덧붙임, 없어도 실패 아님)
          ④ 전 거래일 정규장 거래대금 상위 30(2026-12-28 추가) — 다음 날 08시대에 팔 때와
             09:00 시가에 팔 때를 견주려고 모은다. 저장만 하고 알림에는 쓰지 않는다.
   전에는 ③만 대상이었고, 신호 종목이 전부 NXT 미대상이면 exit 1로 끝나
   파일이 안 남았다(10월 중순부터 11-17까지 실패 다수).
   08:52 한 번 조회로 프리장 시가·고가·저가·현재가를 함께 저장한다
   (`overMarketPriceInfo`의 open/high/low는 진행 중 세션 값, 2026-11-17 저녁장에서 관측).
   보유 종목은 매수가·손절가 대비 %와 "프리장 저가가 손절가를 건드렸는지"를 적는다.
   파일 이름은 이제 **수집한 날짜** 기준: nxt_morning_{오늘}.json (전에는 신호 날짜였다).

(아래는 옛 설명 — 신호 종목 수집 시절 기록)

⚠ 2026-09-09까지 이 스크립트는 **한 번도 파일을 만든 적이 없다.**
   `data/signals/`를 봇 레포에서 읽었는데 거기엔 신호 CSV가 커밋되지 않는다
   (백업 레포로만 간다). 매 실행이 "어제 신호 파일 없음 → skip"을 찍고
   exit 0으로 끝나서 워크플로는 3개월간 초록불이었다.
   → 입출력 경로를 환경변수로 받고, 신호를 못 찾으면 **exit 1로 죽인다.**

   SIGNALS_DIR      신호 CSV가 있는 디렉터리 (기본: 이 레포의 data/signals)
   NXT_MORNING_DIR  결과 저장 위치 (기본: 이 레포의 data/nxt_morning)

{
  "date": "2026-06-02",
  "fetched_at": "08:52",
  "prices": {
    "005930": {"name": "삼성전자", "nxt_price": 360500, "signal_price": 350000, "pct": 3.0},
    ...
  }
}

⚠ 2026-09-10 두 번째 발견: 파일은 생겼는데 **내용이 비어 있었다.**
   `closePriceRaw`는 KRX 정규장 전용 값이라 NXT 세션 내내 15:30에 멈춰 있다.
   그래서 08:52 실행이 전일 종가를 NXT 장전가로 적었다 — 9/10 3종목 전부
   pct 0.00, 전일 종가와 완전 일치(우리기술 14,320 / 가온전선 265,500 /
   SK이노베이션 153,500). 실제 NXT 가격은 `overMarketPriceInfo.overPrice`.

   `overMarketPriceInfo`가 null이면 그 종목은 NXT 미대상이다.
   `integratedPriceInfo.openPrice`는 KRX 시가와 다르다(9/10 NXT 대상 4종목
   전부 +900부터 +7,000까지 상회) — 일봉 시가는 KRX 09:00 값이라는 뜻.
"""
import json
import logging
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))
from config.settings import HEADERS, REQUEST_DELAY

logger = logging.getLogger(__name__)

_POLL_URL = "https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
_ROOT     = Path(__file__).parent.parent
_OUT_DIR     = Path(os.environ.get("NXT_MORNING_DIR") or (_ROOT / "data" / "nxt_morning"))
_APP_DIR     = _ROOT / "data" / "app"      # 15:35 스냅샷(상위 150 종목표)
TOP_N        = 30
_SIGNALS_DIR = Path(os.environ.get("SIGNALS_DIR")     or (_ROOT / "data" / "signals"))


def _to_int(v) -> int | None:
    """'154,500' 또는 154500 → 154500."""
    if v in (None, "", "-"):
        return None
    try:
        return int(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _fetch_quote(code: str) -> dict:
    """naver polling API 1회 조회.

    ⚠ 2026-09-10 발견: 기존 구현은 `closePriceRaw`만 읽었는데 이 값은
       **KRX 정규장 전용**이다. NXT 세션 중에도 15:30에 멈춘 채 움직이지 않아,
       08:52 실행이 매번 '전일 종가'를 NXT 장전가라고 기록했다
       (9/10 3종목 전부 pct 0.00 — 전일 종가와 완전 일치).
       실제 NXT 가격은 `overMarketPriceInfo`에 있다. 이 블록이 없으면
       그 종목은 **NXT 미대상**이다.
    """
    out = {"nxt_price": None, "krx_close": None, "nxt_eligible": False,
           "session": None, "integrated_open": None}
    try:
        r = requests.get(_POLL_URL.format(code=code), headers=HEADERS, timeout=10)
        if not r.ok:
            return out
        data = r.json().get("datas", [])
        if not data:
            return out
        d = data[0]
        out["krx_close"] = _to_int(d.get("closePriceRaw"))
        ip = d.get("integratedPriceInfo") or {}
        out["integrated_open"] = _to_int(ip.get("openPrice"))
        om = d.get("overMarketPriceInfo")
        if om:
            # 2026-12-14 안랩·카페24: tradeStopType은 TRADING인데 tradableStatus=stop(competitiveTradeUnavailable)
            # — 그날 NXT 체결 0건이었다. 카드 7이 '-'(거래 가능, 상위 100 밖)로 보였다.
            out["nxt_eligible"] = ((om.get("tradeStopType") or {}).get("name", "TRADING") == "TRADING"
                                   and om.get("tradableStatus") != "stop")
            out["nxt_price"] = _to_int(om.get("overPrice"))
            out["session"] = f'{om.get("tradingSessionType")}/{om.get("overMarketStatus")}'
    except Exception as e:
        logger.warning(f"[{code}] 조회 실패: {e}")
    return out


def _find_yesterday_signals() -> tuple[str | None, dict[str, str]]:
    """가장 최근 2차(17:50) 신호 CSV 로드. {code: name} 반환."""
    import pandas as pd
    from scripts.storage import find_signal_file
    for days_back in range(1, 5):
        d_str = (date.today() - timedelta(days=days_back)).isoformat()
        path = find_signal_file(d_str, kind="2차", signals_dir=_SIGNALS_DIR)
        if path is None:
            continue
        try:
            df = pd.read_csv(path, dtype={"종목코드": str}, encoding="utf-8-sig")
            if df.empty:
                continue
            code_col = "종목코드"
            name_col = "종목명"
            stocks = {
                str(row[code_col]).zfill(6): str(row[name_col])
                for _, row in df.iterrows()
                if pd.notna(row.get(code_col))
            }
            logger.info(f"신호 파일 로드: {path} ({len(stocks)}개 종목)")
            return d_str, stocks
        except Exception as e:
            logger.warning(f"로드 실패 {path}: {e}")
    return None, {}


def _load_signal_prices(sig_date: str) -> dict[str, float]:
    """signals CSV에서 entry_reference_price 또는 signal_price 추출."""
    import pandas as pd
    from scripts.storage import find_signal_file
    _p = find_signal_file(sig_date, kind="2차", signals_dir=_SIGNALS_DIR)
    matches = [_p] if _p else []
    if not matches:
        return {}
    try:
        df = pd.read_csv(matches[0], dtype={"종목코드": str}, encoding="utf-8-sig")
        result = {}
        for _, row in df.iterrows():
            code = str(row.get("종목코드", "")).zfill(6)
            price = row.get("entry_reference_price") or row.get("signal_price") or 0
            try:
                result[code] = float(price)
            except (TypeError, ValueError):
                pass
        return result
    except Exception:
        return {}


def _prev_day_top(today: date, n: int = TOP_N) -> tuple[str | None, dict[str, dict]]:
    """전 거래일 정규장(KRX) 거래대금 상위 n. {code: {name, rank, prev_close}}.

    우선주(코드 끝이 0이 아님)는 뺀다. 전 거래일 파일이 없으면 더 옛날 것으로 메우지 않고
    빈 값을 돌려준다 — 날짜가 어긋난 '전일 종가'가 섞이면 비교가 조용히 틀어진다.
    """
    from scripts.market_calendar import get_prev_trading_day
    p8 = get_prev_trading_day(today.strftime("%Y%m%d"))
    if not p8:
        return None, {}
    day = f"{p8[:4]}-{p8[4:6]}-{p8[6:]}"
    try:
        snap = json.loads((_APP_DIR / f"{day}_1535.json").read_text(encoding="utf-8"))
        rows = [(c, v) for c, v in (snap.get("stocks") or {}).items()
                if c.endswith("0") and v.get("krx_eok") and v.get("price")]
    except (OSError, ValueError) as e:
        logger.warning(f"전 거래일 스냅샷을 못 읽음 {day}: {e}")
        return None, {}
    rows.sort(key=lambda x: -x[1]["krx_eok"])
    top = {c: {"name": v.get("name"), "rank": i, "prev_close": int(v["price"])}
           for i, (c, v) in enumerate(rows[:n], 1)}
    return (day if top else None), top


TWO_TOP = {"005930": "삼성전자", "000660": "SK하이닉스"}


def _session_ohlc(code: str) -> dict:
    """진행 중인 NXT 세션의 시가·고가·저가·현재가. 블록이 없으면 전부 None."""
    out = {"open": None, "high": None, "low": None, "last": None, "value": None, "session": None}
    try:
        r = requests.get(_POLL_URL.format(code=code), headers=HEADERS, timeout=10)
        d = (r.json().get("datas") or [{}])[0] if r.ok else {}
        om = d.get("overMarketPriceInfo") or {}
        if om:
            out.update(open=_to_int(om.get("openPrice")), high=_to_int(om.get("highPrice")),
                       low=_to_int(om.get("lowPrice")), last=_to_int(om.get("overPrice")),
                       value=_to_int(om.get("accumulatedTradingValueRaw")),   # 그 세션 누적 거래대금(원)
                       session=f'{om.get("tradingSessionType") or ""}/{om.get("overMarketStatus") or ""}')
            # 프리장이 아니면(예: 2026-11-19 수능일 "/PREOPEN") 시가·고가·저가·현재가가 전부
            # 전일 정규장 종가와 같았다(관측) — 프리장 값으로 쓰면 안 되므로 비운다.
            if om.get("tradingSessionType") != "PRE_MARKET":
                out["prev_close_echo"] = out["last"]
                out.update(open=None, high=None, low=None, last=None, value=None)
    except Exception as e:
        logger.warning(f"[{code}] 세션 시세 실패: {e}")
    return out


def _pct(a, b):
    return round((a / b - 1) * 100, 2) if a and b else None


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from scripts.market_calendar import is_trading_day, get_now_kst
    now = get_now_kst()
    today = now.date()
    if not is_trading_day(today):
        logger.info("비거래일 — 수집 생략")
        return 0
    out_path = _OUT_DIR / f"nxt_morning_{today.isoformat()}.json"
    if out_path.exists():
        logger.info(f"이미 존재: {out_path} → skip")
        return 0

    targets: dict[str, dict] = {}
    for code, name in TWO_TOP.items():
        targets.setdefault(code, {"name": name, "role": "투탑"})
    sig_date, sigs = _find_yesterday_signals()
    sig_prices = _load_signal_prices(sig_date) if sig_date else {}
    for code, name in sigs.items():
        targets.setdefault(code, {"name": name, "role": "신호", "signal_price": sig_prices.get(code)})
    top_date, top = _prev_day_top(today)
    for code, t in top.items():
        targets.setdefault(code, {"name": t["name"], "role": "상위30"}).update(
            rank=t["rank"], prev_close=t["prev_close"])
    if len(top) < TOP_N:
        # 투탑은 계속 모으되, 상위 30이 빠졌다는 사실이 초록불에 묻히지 않게 경고를 남긴다
        print(f"::warning::전 거래일 상위 {TOP_N} 중 {len(top)}개만 대상 — data/app 15:35 스냅샷 확인")

    prices: dict[str, dict] = {}
    for code, t in targets.items():
        q = _session_ohlc(code)
        row = {**t, **{f"nxt_{k}": v for k, v in q.items() if k not in ("session", "prev_close_echo")},
               "session": q["session"]}
        if q.get("prev_close_echo"):
            row["not_premarket_price"] = q["prev_close_echo"]
        base = t.get("buy_price") or t.get("signal_price")
        if base:
            row["low_pct"] = _pct(q["low"], base)
            row["last_pct"] = _pct(q["last"], base)
        if t.get("prev_close"):
            row["open_vs_close"] = _pct(q["open"], t["prev_close"])
            row["last_vs_close"] = _pct(q["last"], t["prev_close"])
        if t.get("stop") and q["low"]:
            row["stop_touched"] = q["low"] <= t["stop"]
        prices[code] = row
        logger.info(f"  [{t['role']}] {t['name']}({code}) 시{q['open']} 고{q['high']} 저{q['low']} 현{q['last']} {q['session']}")
        time.sleep(REQUEST_DELAY)

    sessions = sorted({v["session"] for v in prices.values() if v.get("session")})
    premarket_ok = any(x.startswith("PRE_MARKET/") for x in sessions)
    if not premarket_ok:
        logger.error(f"08:52에 프리장 세션이 아니다 {sessions} — 프리장 시각이 바뀐 날(수능 등)일 수 있다. 값은 비워 저장한다")
    result = {"date": today.isoformat(), "fetched_at": now.strftime("%H:%M"),
              "premarket_ok": premarket_ok, "sessions": sessions,
              "signal_date": sig_date, "top_date": top_date, "top_count": len(top), "prices": prices}
    _OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"저장: {out_path}")

    # 투탑은 항상 NXT 대상 — 둘 다 값이 없으면 조회 자체가 망가진 것
    if not premarket_ok:
        return 0   # 파일은 남기고(프리장 아님 표시) 실패로 치지 않는다
    if not any(prices.get(c, {}).get("nxt_last") for c in TWO_TOP):
        logger.error("투탑 NXT 가격을 하나도 못 받았다 — overMarketPriceInfo 구조나 조회를 확인할 것")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
