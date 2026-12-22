# Korea Close Betting Bot

한국 주식 시장 시황을 모아 텔레그램으로 보내고, 원자료를 저장하는 시스템입니다.
GitHub Actions로 실행되므로 로컬 PC를 켜 둘 필요가 없습니다.

> 2026-12-22 갱신. 2026-04 판에 있던 종목 후보 알림·대시보드·GitHub Pages 설명은 지금과 달라 뺐습니다.
> 후보 알림은 2026-09-11에, 후보 계산과 대시보드는 2026-11-28에 끄고 2026-12-22에 연결을 끊었습니다.

## 알림 (한국 시각)

| 시각 | 내용 |
|---|---|
| 07:40 | 아침 브리핑 (미국장·반도체·선물·유가·환율) |
| 14:20 | 마감 전 점검 카드 + 테마 맵 (잠정치) |
| 19:30 | 저녁장 시황 (NXT + KRX 애프터마켓) |

15:35·17:50에도 실행되지만 알림 없이 자료만 저장합니다. 알림은 숫자만 담고, 종목 추천은 하지 않습니다.

## 실행 방식

외부 예약 서비스(cron-job.org)가 `workflow_dispatch`를 호출합니다. 워크플로는 `.github/workflows/`에 있습니다.

```bash
pip install -r requirements.txt
cp .env.example .env        # 토큰 입력. .env는 GitHub에 올리지 않는다
python -m scripts.pipeline
```

## 저장 자료

| 경로 | 내용 |
|---|---|
| `data/market_history.csv` | 실행마다 한 줄씩 쌓는 시장 요약 |
| `data/krx_close/` | 정규장 종가·거래대금 |
| `data/app/` | 텔레그램 판단 카드 봇이 읽는 자료 |
| `data/sim_snapshot/`, `data/evening_snapshot/` | 시각별 스냅샷 |

## 관리

- 휴장일: `scripts/market_calendar.py`의 `KRX_HOLIDAYS`를 해마다 갱신합니다.
- 설정값: `config/settings.py`에서만 고칩니다.
- `scripts/_archive/`는 쓰지 않는 옛 코드입니다.
