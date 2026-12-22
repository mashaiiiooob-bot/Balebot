"""ویرایش متن با AI Editor تلگرام (Cocoon)، پیش از ارسال. پیش‌فرض روشن است؛ با TG_AI_PROOFREAD=off خاموش می‌شود."""
import asyncio
import logging
import os
import re
import time

from telethon.tl.functions.messages import ComposeMessageWithAIRequest
from telethon.tl.types import TextWithEntities

log = logging.getLogger("balebot")
_pause_until = 0.0


def _digits(s):
    # رقم فارسی/عربی/لاتین یکسان حساب می‌شود
    return [int(c) for c in re.findall(r"\d", s)]


async def proofread(client, text):
    """متن اصلاح‌شده؛ در هر خطا یا تغییر عددها همان متن اصلی."""
    global _pause_until
    if os.environ.get("TG_AI_PROOFREAD", "").strip().lower() == "off":
        return text
    if not client or not text.strip() or time.monotonic() < _pause_until:
        return text
    try:
        res = await asyncio.wait_for(client(ComposeMessageWithAIRequest(
            text=TextWithEntities(text=text, entities=[]), proofread=True)), timeout=20)
        new = res.result_text.text.strip()
    except Exception as exc:  # noqa: BLE001  خطا هرگز ارسال را متوقف نمی‌کند
        if "AICOMPOSE_FLOOD" in str(exc) or "FloodWait" in type(exc).__name__:
            _pause_until = time.monotonic() + 3600
        log.warning("Telegram AI skipped: %s", type(exc).__name__)
        return text
    return new if new and _digits(new) == _digits(text) else text
