"""판단 카드용 추가 계산 (2026-11-27 사용자 요청) — 14:20·15:35 앱 스냅샷에 붙인다.

1. theme_flow: 시간대(30분)별로 어느 테마에 돈이 몰렸나. "오늘은 A → B → C로 돈이 옮겨 갔다"를 숫자로.
   거래대금 상위 종목(투탑 제외)의 네이버 1분봉(KRX)으로 30분마다 거래대금(Δ거래량 × 가격)을 만들고,
   theme_members.json 테마에 묶는다. 한 종목은 하루 합계가 가장 큰 테마 하나에만 넣는다(겹침 방지, 히트맵과 같은 원칙).
2. new_highs: 신고가 돌파·근접 + 거래대금 폭발 종목. 거래대금 상위 종목의 일봉으로
   직전 250·60거래일 고가 대비, 오늘 거래대금 ÷ 직전 20일 평균(종가×거래량 추정)을 잰다.

판정 문구는 넣지 않는다 — 숫자만. 실패해도 스냅샷·알림에 영향 없다.
"""
from __future__ import annotations

import html
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

logger = logging.getLogger(__name__)
FCHART = "https://fchart.stock.naver.com/sise.nhn"
UA = {"User-Agent": "Mozilla/5.0"}
BUCKETS = [f"{h:02d}{m:02d}" for h in range(9, 16) for m in (0, 30)][:13]   # 0900 … 1500
TWO_TOP = {"005930", "000660"}


def _fchart(code: str, tf: str, count: int) -> list[list[str]]:
    r = requests.get(FCHART, params={"symbol": code, "timeframe": tf, "count": count, "requestType": 0},
                     headers=UA, timeout=8)
    r.raise_for_status()
    return [x.split("|") for x in re.findall(r'<item data="([^"]+)"', r.text)]


def _bucket(hhmm: str) -> str | None:
    if not ("0900" <= hhmm <= "1530"):
        return None
    for b in reversed(BUCKETS):
        if hhmm >= b:
            return b
    return None


def _minute_tv(code: str, day8: str) -> dict[str, float]:
    """종목 하나의 30분 구간별 거래대금(억). fchart 분봉의 거래량은 그날 누적이라 차분한다."""
    rows = [r for r in _fchart(code, "minute", 450) if r[0].startswith(day8) and r[4] not in ("null", "") and r[5] not in ("null", "")]
    out: dict[str, float] = {}
    prev = 0.0
    for r in rows:
        vol, price = float(r[5]), float(r[4])
        dv, prev = max(vol - prev, 0.0), vol
        b = _bucket(r[0][8:12])
        if b:
            out[b] = out.get(b, 0.0) + dv * price / 1e8
    return out


def _family(name: str) -> str:
    """세부 테마를 계열로 묶는다 — '2차전지(전고체)'·'2차전지(나트륨이온)' → '2차전지', '보안주(정보)' → '보안주'.
    2026-12-08 사용자 지적: 세부 테마로 쪼개져 2차전지 돈이 흩어지고, 괄호를 뗀 이름이 다른 테마로 읽혔다."""
    return name.split("(")[0].strip() or name


# 기사 제목·문단에서 테마를 알아보는 말. 테마 이름에서 자동으로 만들고(아래 _keywords), 이름과 기사 말이 다른 것만 여기 적는다.
_NEWS_SYN = {
    "2차전지": ("이차전지", "배터리", "양극재"),
    "보안주": ("보안", "해킹", "사이버"),
    "양자암호/양자컴퓨팅": ("양자", "PQC"),
    "피지컬 AI/휴머노이드 로봇": ("휴머노이드", "피지컬 AI"),
    "원자력발전": ("원전",),
    "방위산업/전쟁 및 테러": ("방산",),
    "AI 챗봇": ("AI 에이전트", "생성형 AI", "생성형AI"),
}
_NEWS_SKIP = {"인공지능", "여름", "겨울", "김밥", "광고", "미디어", "은행", "증권", "일자리", "농업", "수산", "사료", "IT 대표", "S7", "NI"}
# 여러 테마에 걸린 대형주의 대표 계열 — 기사로 못 가를 때만 쓴다. 규칙(계열 강도)으로는 그날 센 쪽에 끌려간다
# (12-08 삼성전기 = 2차전지가 강해서 전고체로, 자신은 +0.94%). 늘릴 때는 사용자 확인 후.
_PRIMARY = {"009150": "반도체 기판"}
# 기사에 다른 이름으로 나오는 종목(정식 이름 → 기사 이름)
_NEWS_ALIAS = {"삼성에스디에스": ("삼성SDS",), "LG씨엔에스": ("LG CNS",), "에스케이": ("SK",)}


def _keywords(fam: str) -> tuple[str, ...]:
    ks = [k.strip() for k in fam.split("/") if k.strip()]
    ks = [k[:-1] if k.endswith("주") and len(k) > 2 else k for k in ks]
    return tuple(k for k in ks + list(_NEWS_SYN.get(fam, ())) if len(k) >= 2 and k not in _NEWS_SKIP)


def _article_text(oid: str, aid: str) -> str:
    r = requests.get(f"https://n.news.naver.com/mnews/article/{oid}/{aid}", headers=UA, timeout=8)
    r.raise_for_status()
    m = re.search(r'id="dic_area"[^>]*>(.*?)</article>', r.text, re.S)
    s = re.sub(r"<br\s*/?>", "\n", m.group(1)) if m else ""
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def _stock_news(code: str, since12: str) -> list[tuple[str, str, str]]:
    """since12(YYYYMMDDHHMM) 이후 종목 뉴스 — 직전 거래일 15:30부터(밤사이 재료가 그날 움직임을 만든다, 시뮬레이터 뉴스 창과 같은 기준)."""
    r = requests.get(f"https://m.stock.naver.com/api/news/stock/{code}", params={"pageSize": 20, "page": 1}, headers=UA, timeout=8)
    r.raise_for_status()
    return [(it["officeId"], it["articleId"], html.unescape(it.get("title", "")))
            for g in r.json() for it in g.get("items", []) if str(it.get("datetime", ""))[:12] >= since12]


def news_tags(rows: list[dict], fams: dict[str, set], day8: str, n_anchor: int = 40, max_articles: int = 120) -> dict[str, dict]:
    """그날 기사에서 종목이 어느 테마로 불렸나. 기사 문단(없으면 제목)에 테마 말이 있고 같은 문단·제목에 종목 이름이 나오면 한 표.
    그 종목 자신의 뉴스 목록에 걸린 기사는 이름이 달라도(삼성SDS 등) 제목의 테마에 한 표. 반환: 코드 → {계열: 표}.
    네이버 테마 목록은 몇 년 전 묶음까지 섞여 있어 그날 시장이 붙인 이름과 다르다(2026-12-08 에스피소프트 = 딥페이크로 분류, 기사는 보안주)."""
    kw = {f: _keywords(f) for f in fams}
    kw = {f: k for f, k in kw.items() if k}
    names = {r["code"]: r["name"] for r in rows}
    pats = []
    for c, nm in names.items():
        for a in (nm, *_NEWS_ALIAS.get(nm, ())):
            if len(a) >= 2:
                pats.append((len(a), a, c))
    pats.sort(reverse=True)                # 긴 이름부터 — 'SK스퀘어'를 'SK'보다 먼저 지운다

    def mentioned(text: str) -> set[str]:
        out = set()
        for _, a, c in pats:
            rx = r"(?<![가-힣A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])"
            if re.search(rx, text):
                out.add(c)
                text = re.sub(rx, " ", text)
        return out

    def themes_in(text: str) -> list[str]:
        return [f for f, ks in kw.items() if any(k in text for k in ks)]

    from scripts.market_calendar import get_prev_trading_day
    since = (get_prev_trading_day(day8) or day8) + "1530"
    anchors = [r["code"] for r in rows[:n_anchor]]
    with ThreadPoolExecutor(max_workers=8) as ex:
        lists = dict(zip(anchors, ex.map(lambda c: _safe(_stock_news, c, since) or [], anchors)))
    arts: dict[tuple[str, str], dict] = {}
    for c, items in lists.items():
        for oid, aid, title in items:
            arts.setdefault((oid, aid), {"title": title, "anchors": set()})["anchors"].add(c)
    keys = [k for k, v in arts.items() if themes_in(v["title"]) or len(v["anchors"]) > 1][:max_articles]
    keys += [k for k in arts if k not in keys][:max(0, max_articles - len(keys))]
    with ThreadPoolExecutor(max_workers=8) as ex:
        bodies = dict(zip(keys, ex.map(lambda k: _safe(_article_text, *k) or "", keys)))
    votes: dict[str, dict[str, float]] = {}

    def vote(codes, ths, w=1.0):
        if not ths:
            return
        for c in codes:
            mine = [th for th in ths if c in fams.get(th, ())]   # 네이버 소속 계열 안에서만 — 해킹 기사에 나온 현대차·LG에너지솔루션이 보안주로 끌려가지 않게
            for th in mine:
                votes.setdefault(c, {})[th] = votes.setdefault(c, {}).get(th, 0.0) + w / len(mine)

    for k, a in arts.items():
        t_th = themes_in(a["title"])
        vote(a["anchors"] | mentioned(a["title"]), t_th)
        for para in re.split(r"\n+", bodies.get(k, "")):
            cs = mentioned(para)
            if cs:
                vote(cs, themes_in(para) or t_th, 0.5)
    return votes


def theme_flow(day_rows: list[dict], members: dict, day8: str, quotes: dict | None = None, n: int = 150, use_news: bool = True) -> dict | None:
    if not day_rows or not members:
        return None
    rows = [r for r in day_rows if r["code"] not in TWO_TOP][:n]
    code_themes: dict[str, list[str]] = {}
    fam_codes: dict[str, set] = {}
    from scripts.theme_map import _INDEX_LIKE
    for t in members.get("themes", []):
        if any(k in str(t.get("name", "")).lower() for k in _INDEX_LIKE):
            continue                       # 지수·밸류업 같은 지수형 묶음은 테마가 아니다(히트맵과 같은 기준)
        if len(t.get("codes", [])) < 5:
            continue                       # 5종목 미만 묶음은 테마로 보기 어렵다
        f = _family(t["name"])
        for c in t.get("codes", []):
            fam_codes.setdefault(f, set()).add(str(c))
            if f not in code_themes.setdefault(str(c), []):
                code_themes[str(c)].append(f)
    # 1) 그날 기사가 부른 이름(news_tags)이 있으면 그것. 2) 없으면 계열 강도 = 구성 종목의 거래대금 가중 평균 등락률,
    #    단 그 종목 자신은 빼고 잰다 — 넣으면 작은 테마에서 자기 +30%가 강도를 만들어 '혼자 1위'가 된다(12-08 딥페이크 = 에스피소프트).
    def strength(f: str, me: str) -> float:
        w = [(quotes[c]["tv"], quotes[c]["chg"]) for c in fam_codes.get(f, ()) if c != me and c in quotes and quotes[c].get("tv")]
        tot = sum(x for x, _ in w)
        return sum(x * y for x, y in w) / tot if tot else -99.0
    rows = [r for r in rows if r["code"] in code_themes]
    with ThreadPoolExecutor(max_workers=8) as ex:
        per = dict(zip([r["code"] for r in rows], ex.map(lambda r: _safe(_minute_tv, r["code"], day8), rows)))
    day_tot = {c: sum(v.values()) for c, v in per.items() if v}
    news: dict[str, dict[str, float]] = {}
    if use_news:
        try:
            news = news_tags(rows, fam_codes, day8)
        except Exception as e:
            logger.warning(f"테마 뉴스 분류 실패(계열 강도로만 나눔): {e}")
    theme_sum: dict[str, float] = {}
    for c, tot in day_tot.items():
        for th in code_themes[c]:
            theme_sum[th] = theme_sum.get(th, 0.0) + tot
    order = sorted(theme_sum, key=lambda x: -theme_sum[x])
    rank = {th: i for i, th in enumerate(order)}
    assign, by_news = {}, {}
    for c in day_tot:
        v = news.get(c) or {}
        if _PRIMARY.get(c) in code_themes[c] and (not v or max(v.values()) < 3.0):
            assign[c] = _PRIMARY[c]        # 대표 계열이 정해진 대형주는 기사 세 건 분량 이상이 다른 이름을 붙여야 옮긴다(시황 기사에 이름만 섞여 나오는 일이 잦다)
        elif v and max(v.values()) >= 1.0:   # 기사 한 건 이상 분량(제목 1표 또는 문단 2표)
            best = max(v.values())
            tied = [f for f, x in v.items() if x == best]
            assign[c] = max(tied, key=lambda f: strength(f, c)) if quotes else tied[0]
            by_news[c] = assign[c]
        elif quotes:
            assign[c] = max(code_themes[c], key=lambda f: strength(f, c))
        else:
            assign[c] = min(code_themes[c], key=lambda th: rank.get(th, 1e9))
    names = {r["code"]: r["name"] for r in rows}
    grid: dict[str, dict[str, float]] = {}
    leaders: dict[str, list[tuple[float, str]]] = {}
    for c, th in assign.items():
        g = grid.setdefault(th, {})
        for b, v in per[c].items():
            g[b] = g.get(b, 0.0) + v
        leaders.setdefault(th, []).append((day_tot[c], names.get(c, c), c))
    seen = [b for b in BUCKETS if any(b in g for g in grid.values())]
    totals = {th: sum(g.values()) for th, g in grid.items()}
    top_themes = sorted(totals, key=lambda x: -totals[x])[:8]
    buckets = []
    for b in seen:
        tot_b = sum(g.get(b, 0.0) for g in grid.values()) or 1.0
        best = sorted(grid, key=lambda th: -grid[th].get(b, 0.0))[:3]
        buckets.append({"t": f"{b[:2]}:{b[2:]}", "top": [{"theme": th, "eok": round(grid[th].get(b, 0.0)),
                                                           "share": round(grid[th].get(b, 0.0) / tot_b * 100, 1)} for th in best]})
    return {
        "basis": "투탑 뺀 거래대금 상위 %d종목 · KRX 1분봉 · 종목은 테마 하나에만(그날 기사 분류 %d종목, 나머지는 소속 계열 중 강한 곳)" % (len(rows), len(by_news)),
        "news_tags": {c: {"theme": f, "votes": round(max(news[c].values()), 1)} for c, f in by_news.items()},   # 사후 대조용
        "buckets": buckets,
        "themes": [{"theme": th, "eok": round(totals[th]),
                    "series": [round(grid[th].get(b, 0.0)) for b in seen],
                    "leaders": [x[1] for x in sorted(leaders[th], reverse=True)[:3]],
                    "members": [x[2] for x in sorted(leaders[th], reverse=True)[:8]],
                    # 카드 3단계 목록용 — 한 테마에만 배정하지 않은 전체 소속(거래대금 상위 안). 11-30 삼현이 로봇 목록에서 빠진 문제
                    "all_members": [c for c in sorted(day_tot, key=lambda c: -day_tot[c]) if th in code_themes.get(c, []) or by_news.get(c) == th][:10]} for th in top_themes],
        "times": [f"{b[:2]}:{b[2:]}" for b in seen],
    }


def _hist(code: str, today_s: str) -> dict | None:
    rows = [r for r in _fchart(code, "day", 260) if len(r) >= 6 and r[0] < today_s.replace("-", "")]
    if len(rows) < 5:
        return None
    hi = [float(r[2]) for r in rows]
    tv = [float(r[4]) * float(r[5]) / 1e8 for r in rows[-20:]]
    return {"hi250": max(hi[-250:]), "hi60": max(hi[-60:]), "n": len(rows), "avg20_eok": sum(tv) / len(tv)}


def stock_table(day_rows: list[dict], price: dict, today_s: str, n: int = 150) -> dict[str, dict]:
    """거래대금 상위 n종목의 카드용 숫자 — 카드에서 테마 → 종목을 고를 때 이 표를 쓴다.
    rank = 거래대금(KRX+NXT) 순위, vs60·vs250 = 직전 60·250거래일 고가 대비, tv_x = 직전 20일 평균(종가×거래량 추정) 대비 KRX 배수."""
    rows = day_rows[:n]
    with ThreadPoolExecutor(max_workers=8) as ex:
        hs = list(ex.map(lambda r: _safe(_hist, r["code"], today_s), rows))
    out: dict[str, dict] = {}
    for rank, (r, h) in enumerate(zip(rows, hs), 1):
        p = price.get(r["code"])
        row = {"name": r["name"], "chg": round(r["chg"], 2), "price": p, "rank": rank,
               "total_eok": round(r.get("total_eok") or r["krx_eok"]), "krx_eok": round(r["krx_eok"]),
               "nxt_eok": round(r.get("nxt_eok") or 0)}
        if h and p:
            row.update({"vs250": round((p / h["hi250"] - 1) * 100, 1), "vs60": round((p / h["hi60"] - 1) * 100, 1),
                        "tv_x": round(r["krx_eok"] / h["avg20_eok"], 1) if h["avg20_eok"] else None, "days": h["n"]})
        out[r["code"]] = row
    return out


def strong_leaders(snap: dict, top: int = 3) -> set[str]:
    """그날 강했던 테마(구성 3종목 이상이 +3% 이상, 거래대금 가중 등락률 +3% 이상) 상위 top개의 1등 = 오른 종목 중 KRX 거래대금이 가장 큰 종목.

    거래대금만 보면 삼성SDI·SK스퀘어 같은 대형주가 내린 날에도 매일 1등이 된다. 2026-12-28 대장주 백테스트와 같은 정의."""
    st = snap.get("stocks") or {}
    out: set[str] = set()
    n = 0
    for t in (snap.get("theme_flow") or {}).get("themes") or []:
        m = [(st[c]["krx_eok"], st[c]["chg"], c) for c in t.get("members") or [] if c in st and st[c].get("krx_eok")]
        up = [x for x in m if x[1] >= 3]
        if len(up) < 3 or sum(a * b for a, b, _ in m) / sum(a for a, _, _ in m) < 3:
            continue
        out.add(max(up)[2])
        n += 1
        if n >= top:
            break
    return out


def leader_days(app_dir: Path, today_s: str, k: int = 5) -> tuple[int, dict[str, list[str]]]:
    """직전 k거래일(오늘 제외)에 강한 테마의 1등이던 날 — (자료가 있는 날 수, {종목코드: [MM-DD, ...]}). 15:35 파일 기준."""
    files = [f for f in sorted(Path(app_dir).glob("20??-??-??_1535.json")) if f.name[:10] < today_s][-k:]
    days: dict[str, list[str]] = {}
    seen = 0
    for f in files:
        try:
            snap = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning(f"테마 1등 일수 — {f.name} 읽기 실패: {e}")
            continue
        if not (snap.get("theme_flow") or {}).get("themes"):
            continue
        seen += 1
        for c in strong_leaders(snap):
            days.setdefault(c, []).append(f.name[5:10])
    return seen, days


def new_highs_from(table: dict[str, dict], n: int = 100) -> list[dict]:
    out = []
    for code, x in table.items():
        if x["rank"] > n or "vs60" not in x:
            continue
        if x["vs60"] >= -3 or x["vs250"] >= -3:
            out.append({"code": code, **{k: x.get(k) for k in ("name", "chg", "krx_eok", "total_eok", "rank", "vs250", "vs60", "tv_x", "days")},
                        "new250": x["vs250"] > 0, "new60": x["vs60"] > 0})
    out.sort(key=lambda x: (-(x["new250"] + x["new60"]), -(x["tv_x"] or 0)))
    return out[:15]


def new_highs(day_rows: list[dict], price: dict, today_s: str, n: int = 100) -> list[dict]:
    return new_highs_from(stock_table(day_rows, price, today_s, n), n)


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        logger.warning(f"{fn.__name__}{a[:1]} 실패: {e}")
        return {} if fn is _minute_tv else None


def us_news(n: int = 6) -> list[dict] | None:
    """구글 뉴스 RSS(한국어) '뉴욕증시·미국증시' 최근 하루 헤드라인. 제목·언론사·시각·링크만(본문 안 가져옴).
    세이브티커는 서버 접속을 봇 확인으로 막아 쓰지 않는다(2026-11-27 확인, 우회 금지)."""
    import xml.etree.ElementTree as ET
    from datetime import timedelta, timezone
    from email.utils import parsedate_to_datetime
    url = "https://news.google.com/rss/search"
    params = {"q": "뉴욕증시 when:1d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    import time as _time
    try:
        for i in range(2):                 # 429면 한 번만 쉬었다 다시(하루 두 번 부르는 양)
            r = requests.get(url, params=params, headers={"User-Agent": "Mozilla/5.0 (compatible; jongbe-bot)"}, timeout=10)
            if r.status_code != 429:
                break
            _time.sleep(5)
        r.raise_for_status()
        items = ET.fromstring(r.content).findall("./channel/item")
    except Exception as e:
        logger.warning(f"미국 뉴스 RSS 실패: {e}")
        return None
    kst = timezone(timedelta(hours=9))
    out, seen = [], set()
    for it in items:
        title = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(" - " + src)]
        key = re.sub(r"\W", "", title)[:30]
        if not title or key in seen:
            continue
        seen.add(key)
        try:
            when = parsedate_to_datetime(it.findtext("pubDate")).astimezone(kst)
        except Exception:
            continue
        out.append({"title": title, "source": src, "when": when.strftime("%m-%d %H:%M"), "ts": when.timestamp(),
                    "link": it.findtext("link") or ""})
    out.sort(key=lambda x: -x["ts"])
    for x in out:
        x.pop("ts", None)
    return out[:n]
