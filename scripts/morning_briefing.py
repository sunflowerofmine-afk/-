# scripts/morning_briefing.py
"""아침 브리핑 — 07:40 KST 발송.

2026-09-11부터 봇 후보 대신 사용자가 남긴 보유 종목을 보였는데, **2026-12-16 사용자 요청으로 보유 칸과 이벤트 칸(지난 실적·다음 브리핑 전 일정)을 뺐다**
— 보유는 카드 봇 기록과 연동이 안 돼 매일 '보유 없음'으로 나왔고, 실적은 EPS가 늦게 반영됐다. 지금 내용:
  1. 미국장 지수 + 반도체(SOX·마이크론·샌디스크·SK하이닉스 ADR(SKHY)) — 투톱 갭의 선행 지표
  2. 나스닥 선물·WTI·EWY(2026-11-05). 2026-11-05부터 카드 한 장(`morning_card.py`)으로 보내고, 카드가 실패하면 아래 텍스트로 보낸다.
  3. 밤사이 그래프의 지난 일(미국 High 지표·실적 발표 시각) 세로선은 그대로 둔다.
"어제 복기하기" 구글폼 링크는 삭제했다 — 복기는 매매 입력 + 판단지로 한다.

돌팬티 3강 00:09:28 "프리장에서 8시에서 8시 50분까지 종가베팅 대응 필수". 07:40인 이유는
그 창이 열리기 전에 청산 계획을 세워 두기 위해서다(00:08:39 "예상 시초가를 전혀 알 수가 없다").
"""
import logging
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from scripts.notifier import send_message, send_photo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_DAY_KO = ["월", "화", "수", "목", "금", "토", "일"]
_SEMI = {"마이크론": "MU", "샌디스크": "SNDK", "SKHY": "SKHY", "엔비디아": "NVDA", "TSMC": "TSM", "AMD": "AMD",
         "테슬라": "TSLA", "이튼": "ETN", "EWY": "EWY"}
# 밤사이 그래프(2026-12-10 사용자 "최신성을 반영하지 못하는거 같애 … 밤사이 흐름을 보여주는 선형 그래프로").
# 예전 숫자는 미국 '전일 종가 대비'라 한국 장중에 이미 반영된 움직임이 섞였다 — 12-10 나스닥 선물 카드 +0.80% vs 한국 마감 뒤 +1.89%,
# WTI -0.34% vs +0.34%(부호 반대), 달러/원은 하나은행 고시라 밤새 0.0%.
# 기준 두 가지: 24시간 도는 선물·유가·환율 = 한국 마감(직전 거래일 15:30) 때 가격 대비.
# 미국 종목·지수 = 미국 전일 정규장 종가 대비(지금 값은 시간외 포함). 15:30에 거래가 없어 '15:30 직전 가격'을 쓰면
# 10:00(한국 장중) 애프터 마지막 체결이 기준이 돼 한국 장중 움직임이 두 번 들어간다(12-04 SKHY -9.05%로 시험에서 확인).
_NIGHT = [("나스닥 선물", "NQ=F"),
          ("S&P 선물", "ES=F"), ("다우 선물", "YM=F"), ("WTI", "CL=F"), ("달러/원", "KRW=X"),
          ("필라 반도체", "^SOX"), ("EWY", "EWY"), ("VIX", "^VIX"), ("SKHY", "SKHY"),
          ("마이크론", "MU"), ("샌디스크", "SNDK"), ("엔비디아", "NVDA"), ("TSMC", "TSM"),
          ("AMD", "AMD"), ("테슬라", "TSLA"), ("이튼", "ETN")]
_ROUND_CLOCK = {"NQ=F", "ES=F", "YM=F", "CL=F", "KRW=X"}   # 15:30에도 거래되는 것


def _sign(v: float) -> str:
    return f"+{v:.2f}%" if v >= 0 else f"{v:.2f}%"


def _us_section() -> str:
    """미국장 지수 표 + 반도체 개별 3종. 실패하면 빈 문자열."""
    try:
        from scripts.us_briefing import _index_table
        from scripts.fetch_us_market import fetch_indices
        indices = fetch_indices()
        if not indices:
            return ""
        parts = [f"<b>🌏 미국장</b>\n<pre>{_index_table(indices)}</pre>"]
        semi = _semi_moves()
        if semi:
            parts.append("주요 종목(미국 전일 등락) " + " · ".join(f"{k} {_sign(v)}" for k, v in semi.items()))
        return "\n".join(parts)
    except Exception as e:
        logger.warning(f"미국장 블록 생성 실패 (무시): {e}")
        return ""


def _semi_moves() -> dict[str, float]:
    """마이크론·샌디스크·SK하이닉스 미국 ADR(SKHY) 전일 등락. 2026-10-13 프랑크푸르트(HY9H.F)에서 교체 — 고수들이 보는 지표가 SKHY. 룰북 역설계: 투톱 갭과 순위상관 +0.55에서 0.61."""
    out: dict[str, float] = {}
    try:
        import yfinance as yf
        for label, sym in _SEMI.items():
            h = yf.Ticker(sym).history(period="7d").dropna(subset=["Close"])
            if len(h) >= 2:
                out[label] = round((float(h["Close"].iloc[-1]) / float(h["Close"].iloc[-2]) - 1) * 100, 2)
    except Exception as e:
        logger.debug(f"반도체 개별 조회 실패: {e}")
    return out


def _night_base() -> datetime:
    """직전 거래일 15:30 KST — 한국 정규장이 본 마지막 시각. 아침(개장 전)에만 맞는 기준이다."""
    from scripts.fetch_events import KST
    from scripts.market_calendar import get_prev_trading_day
    now = datetime.now(KST)
    d8 = get_prev_trading_day(now.strftime("%Y%m%d"))
    return datetime.strptime(d8, "%Y%m%d").replace(hour=15, minute=30, tzinfo=KST)


def _overnight() -> dict:
    """한국 마감 뒤 5분봉. {"base", "series": {라벨: {"t", "pct", "px"}}, "us": [(정규장 시작, 끝)]}.
    % 기준은 _NIGHT 주석. 받은 게 하나도 없으면 빈 dict — 카드는 예전 숫자 칸으로 돌아간다."""
    try:
        from datetime import timedelta
        from zoneinfo import ZoneInfo
        import yfinance as yf
        base = _night_base()
        days = max(5, (datetime.now(base.tzinfo) - base).days + 3)
        df = yf.download([s for _, s in _NIGHT], period=f"{days}d", interval="5m", prepost=True,
                         group_by="ticker", progress=False, threads=True)
        idx = df.index.tz_convert(base.tzinfo)
        daily = yf.download([s for _, s in _NIGHT if s not in _ROUND_CLOCK], period=f"{days + 5}d", interval="1d",
                            group_by="ticker", progress=False, threads=True)
        us_day = base.astimezone(ZoneInfo("America/New_York")).date()   # 15:30 KST의 미국 날짜 — 그 전날까지가 '전일 종가'
        series = {}
        for label, sym in _NIGHT:
            if sym not in df.columns.get_level_values(0):
                continue
            c = df[sym]["Close"].set_axis(idx).dropna()
            after = c[c.index > base]
            if sym in _ROUND_CLOCK:
                ref = c[c.index <= base]
            else:
                dc = daily[sym]["Close"].dropna() if sym in daily.columns.get_level_values(0) else c.iloc[:0]
                ref = dc[[x.date() < us_day for x in dc.index]]
            if ref.empty or after.empty:
                continue
            b = float(ref.iloc[-1])
            series[label] = {"t": [x.to_pydatetime() for x in after.index],
                             "pct": [(float(v) / b - 1) * 100 for v in after], "px": float(after.iloc[-1])}
        us = []   # 미국 정규장 = 필라 반도체 지수가 계산된 구간(지수는 정규장에만 움직인다), 미국 날짜별
        for t in (series.get("필라 반도체") or {}).get("t", []):
            if us and t - us[-1][1] <= timedelta(minutes=30):
                us[-1][1] = t
            else:
                us.append([t, t])
        return {"base": base, "series": series, "us": [tuple(x) for x in us]} if series else {}
    except Exception as e:
        logger.warning(f"밤사이 분봉 실패 — 예전 숫자 칸으로 (무시): {e}")
        return {}


def _gap_extra() -> dict:
    """나스닥 선물(07:40 현재)·WTI·달러/원 — 준돌 장전 4대 매크로 ①③. 실패한 값은 빠진다."""
    out: dict = {}
    try:
        from scripts.fetch_futures import fetch_futures
        fu = fetch_futures()
        out["nq_fut"] = (fu.get("나스닥선물") or {}).get("chg_pct")
        out["vix"] = (fu.get("VIX") or {}).get("value")
        out["vix_pct"] = (fu.get("VIX") or {}).get("chg_pct")
    except Exception as e:
        logger.warning(f"미선물 실패 (무시): {e}")
    try:
        from scripts.fetch_macro import fetch_macro
        mc = fetch_macro()
        for k in ("wti", "usdkrw"):
            if mc.get(k):
                out[k] = mc[k]
                out[f"{k}_pct"] = mc[f"{k}_chg"] / (mc[k] - mc[f"{k}_chg"]) * 100
    except Exception as e:
        logger.warning(f"유가·환율 실패 (무시): {e}")
    return out


def _gap_line(x: dict) -> str:
    parts = []
    if x.get("nq_fut") is not None:
        parts.append(f"나스닥 선물 {_sign(x['nq_fut'])}")
    if x.get("wti"):
        parts.append(f"WTI {x['wti']:,.2f} ({_sign(x['wti_pct'])})")
    return " · ".join(parts)


def _events_data() -> list:
    """[(시각, 짧은 이름)] 한국 마감 뒤 지난 일(미국 High 지표·실적 발표) — 밤사이 그래프에 세로선으로 찍는다. 실패하면 빈 목록.
    2026-12-16 사용자 요청으로 카드의 이벤트 칸(지난 실적 EPS·다음 브리핑 전 일정)을 빼면서 세로선 재료만 남겼다."""
    try:
        from datetime import timedelta
        from scripts.fetch_events import KST, earnings, ko_title, macro_events
        from scripts.market_calendar import get_next_trading_day, get_prev_trading_day
        now = datetime.now(KST)
        def at0740(d8):
            return datetime.strptime(d8, "%Y%m%d").replace(hour=7, minute=40, tzinfo=KST)
        today8 = now.strftime("%Y%m%d")
        since = at0740(get_prev_trading_day(today8) or (now - timedelta(days=1)).strftime("%Y%m%d"))
        until = at0740(get_next_trading_day(today8) or (now + timedelta(days=1)).strftime("%Y%m%d"))
        done, _ = earnings(since, until)
        kr_close = since.replace(hour=15, minute=30)
        macro_all = macro_events(until, since=kr_close)
        marks = [(m["when"], ko_title(m["title"])) for m in macro_all or [] if m["when"] < now and m["country"] == "USD"]
        marks += [(e["when"], f"{e['name']} 실적") for e in done if e["when"] >= kr_close]
    except Exception as e:
        logger.warning(f"밤사이 지난 일 조회 실패 (무시): {e}")
        return []
    return sorted(marks, key=lambda x: x[0])


def collect() -> dict:
    """카드에 넣을 값 전부. 조회가 실패한 값은 비어 있고 카드에 '-'로 나온다."""
    from scripts.fetch_us_market import fetch_indices
    d: dict = {"now": datetime.now(), "night": _overnight()}
    ns = (d["night"] or {}).get("series") or {}
    if "나스닥 선물" in ns:
        d["nq_fut"] = ns["나스닥 선물"]["pct"][-1]
        d["wti_pct"] = ns["WTI"]["pct"][-1] if "WTI" in ns else None
    else:   # 분봉을 못 받으면 예전 '전일 종가 대비' 숫자 칸
        d["night"] = {}
        d.update(_gap_extra())
        idx = fetch_indices()
        for key, name in (("nasdaq", "나스닥"), ("sp500", "S&P500"), ("dow", "다우"), ("sox", "필라델피아반도체")):
            d[key] = (idx.get(name) or {}).get("chg_pct")
        semi = _semi_moves()
        d["EWY"] = semi.get("EWY")
        d["stocks"] = [(k, semi.get(k)) for k in _SEMI if k != "EWY"]
    d["marks"] = _events_data()
    return d


def caption(d: dict) -> str:
    """알림 미리보기에 뜨는 한 줄 — 사진을 열기 전에 갭 방향을 본다."""
    parts = []
    if d.get("nq_fut") is not None:
        parts.append(f"나스닥 선물 {_sign(d['nq_fut'])}" + ("(한국 마감 대비)" if d.get("night") else ""))
    if d.get("wti_pct") is not None:
        parts.append(f"WTI {_sign(d['wti_pct'])}")
    return " · ".join(parts)


def build_message() -> str:
    now = datetime.now()
    date_str = f"{now.month:02d}/{now.day:02d} ({_DAY_KO[now.weekday()]})"
    parts = [f"<b>🌅 아침 브리핑 | {date_str}</b>"]
    us = _us_section()
    if us:
        parts.append(us)
    gl = _gap_line(_gap_extra())
    if gl:
        parts.append(gl)
    return "\n\n".join(parts)


def main():
    logger.info("아침 브리핑 시작")
    from scripts.market_calendar import is_trading_day
    if not is_trading_day(datetime.now().date()):
        logger.info("비거래일 — 브리핑 생략 (입력 수거는 워크플로가 따로 한다)")
        return
    ok = False
    try:
        from scripts.morning_card import build as build_card
        d = collect()
        ok = send_photo(build_card(d, Path("reports") / "morning_card.png"), caption=caption(d))
    except Exception as e:
        logger.warning(f"아침 카드 실패 — 텍스트로 보낸다: {e}")
    if not ok:
        ok = send_message(build_message())   # 문구를 로그에 남기지 않는다 — 공개 레포 실행 로그에 보유 종목이 찍힌다(2026-11-05)
    logger.info(f"발송 {'성공' if ok else '실패'}")


if __name__ == "__main__":
    main()
