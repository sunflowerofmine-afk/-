# scripts/notifier.py
"""텔레그램 전송 모듈 (글·사진·앨범). 옛 종목 알림 포맷은 2026-12-28 삭제 — git 기록에 있다."""

import sys
import logging
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))
from config.settings import (
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_CHAT_ID_DEV,
)

logger = logging.getLogger(__name__)

MAX_MSG_LEN = 4096
_preview_mode = False


def set_preview_mode(enabled: bool) -> None:
    global _preview_mode
    _preview_mode = enabled


def _chunks(text: str, size: int = MAX_MSG_LEN) -> list[str]:
    """텍스트를 size 단위로 분할"""
    parts = []
    while len(text) > size:
        split = text.rfind("\n", 0, size)
        if split == -1:
            split = size
        parts.append(text[:split])
        text = text[split:].lstrip("\n")
    if text:
        parts.append(text)
    return parts


def send_message(text: str) -> bool:
    """텔레그램으로 메시지 전송. 4096자 초과 시 자동 분할.
    preview 모드: TELEGRAM_CHAT_ID_DEV 단독 발송. 일반: TELEGRAM_CHAT_ID 단독."""
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN 미설정")
        return False

    if _preview_mode:
        if not TELEGRAM_CHAT_ID_DEV:
            logger.error("TELEGRAM_CHAT_ID_DEV 미설정 (--preview 사용 시 .env에 추가 필요)")
            return False
        chat_ids = [TELEGRAM_CHAT_ID_DEV]
        logger.info("[preview] 발송 대상: TELEGRAM_CHAT_ID_DEV")
    else:
        if not TELEGRAM_CHAT_ID:
            logger.error("TELEGRAM_CHAT_ID 미설정")
            return False
        chat_ids = [TELEGRAM_CHAT_ID]
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    success = True
    for chunk in _chunks(text):
        for chat_id in chat_ids:
            try:
                resp = requests.post(
                    url,
                    json={"chat_id": chat_id, "text": chunk, "parse_mode": "HTML"},
                    timeout=15,
                )
                if resp.status_code != 200:
                    logger.error(f"텔레그램 전송 실패 [{chat_id}]: {resp.status_code} {resp.text[:200]}")
                    success = False
            except Exception as e:
                logger.error(f"텔레그램 전송 예외 [{chat_id}]: {e}")
                success = False
    return success


def send_photo(path, caption: str = "", silent: bool = False) -> bool:
    """이미지 한 장 전송 (테마 맵). preview 모드는 send_message와 같은 대상 규칙. silent=True면 소리·진동 없이(복기 카드)."""
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN 미설정")
        return False
    chat_id = TELEGRAM_CHAT_ID_DEV if _preview_mode else TELEGRAM_CHAT_ID
    if not chat_id:
        logger.error("전송 대상 CHAT_ID 미설정")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    try:
        with open(path, "rb") as f:
            resp = requests.post(
                url,
                data={"chat_id": chat_id, "caption": caption[:1024], "parse_mode": "HTML",
                      "disable_notification": "true" if silent else "false"},
                files={"photo": (Path(str(path)).name, f, "image/png")},
                timeout=30,
            )
        if resp.status_code != 200:
            logger.error(f"텔레그램 사진 전송 실패: {resp.status_code} {resp.text[:200]}")
            return False
        return True
    except Exception as e:
        logger.error(f"텔레그램 사진 전송 예외: {e}")
        return False


def send_media_group(paths: list, caption: str = "") -> bool:
    """이미지 여러 장을 앨범 한 묶음으로(최대 10장) — 알림이 한 번만 울린다(2026-10-25 14:20 점검 카드)."""
    import json
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN 미설정")
        return False
    chat_id = TELEGRAM_CHAT_ID_DEV if _preview_mode else TELEGRAM_CHAT_ID
    if not chat_id or not paths:
        return False
    paths = list(paths)[:10]
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMediaGroup"
    media = [{"type": "photo", "media": f"attach://p{i}"} for i in range(len(paths))]
    if caption:
        media[0]["caption"] = caption[:1024]
    # 연결 끊김·5xx·429만 다시 시도 — 2026-12-16 14:23 'Connection reset by peer' 한 번에 앨범 대신 예전 카드가 나갔다
    import time
    for attempt in range(1, 4):
        files = {}
        try:
            for i, p in enumerate(paths):
                files[f"p{i}"] = (Path(str(p)).name, open(p, "rb"), "image/png")
            resp = requests.post(url, data={"chat_id": chat_id, "media": json.dumps(media)}, files=files, timeout=60)
            if resp.status_code == 200:
                return True
            logger.error(f"텔레그램 앨범 전송 실패({attempt}/3): {resp.status_code} {resp.text[:200]}")
            if resp.status_code != 429 and resp.status_code < 500:
                return False
        except requests.exceptions.RequestException as e:
            logger.error(f"텔레그램 앨범 전송 예외({attempt}/3): {e}")
        except Exception as e:
            logger.error(f"텔레그램 앨범 전송 예외: {e}")
            return False
        finally:
            for v in files.values():
                v[1].close()
        if attempt < 3:
            time.sleep(5 * attempt)
    return False


def send_private(text: str, silent: bool = False) -> bool:
    """TELEGRAM_CHAT_ID 단독 발송 — 공유 그룹 제외. silent=True면 소리·진동 없이 도착(기록 확인 회신용)."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.error("TELEGRAM_BOT_TOKEN 또는 TELEGRAM_CHAT_ID 미설정")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    success = True
    for chunk in _chunks(text):
        try:
            resp = requests.post(
                url,
                json={"chat_id": TELEGRAM_CHAT_ID, "text": chunk, "parse_mode": "HTML",
                      "disable_notification": silent},
                timeout=15,
            )
            if resp.status_code != 200:
                logger.error(f"텔레그램 전송 실패 [private]: {resp.status_code} {resp.text[:200]}")
                success = False
        except Exception as e:
            logger.error(f"텔레그램 전송 예외 [private]: {e}")
            success = False
    return success
