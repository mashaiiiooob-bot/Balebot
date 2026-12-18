"""راه‌انداز poll.py با «نبض جهان»: poll را import می‌کند، digest_tick را برای اضافه‌کردن نبض می‌پیچد و poll.run() را اجرا می‌کند.
poll.py دست‌نخورده می‌ماند. اگر pulse.py خطا بدهد یا PULSE خاموش باشد، همان poll.py معمولی اجرا می‌شود.
برگرداندن به حالت قبل: در workflow دوباره `python poll.py` بنویس."""
import asyncio
import logging
import sys
import time

import poll

log = logging.getLogger("balebot.pulse")


def install():
    try:
        import pulse
        board = pulse.Pulse.from_env()
    except Exception as exc:                              # noqa: BLE001
        log.error("Pulse unavailable (%s); running without it", type(exc).__name__)
        return None
    if not board.enabled:
        log.info("Pulse is off")
        return board
    orig = poll.digest_tick

    async def digest_then_pulse(bale, state):
        await orig(bale, state)
        try:
            poll.BASE_STATUS["pulse"] = board.status()
            if time.monotonic() < poll.OUTAGE["until"] or state.data.get("paused"):
                return
            plan = board.plan(state, poll.DIGEST_STORE, signature=poll.settings.SIGNATURE, dest=poll.settings.BALE_DESTINATION,
                              digest_hours=poll.settings.DIGEST_HOURS)
            if plan is None:
                return
            real = getattr(bale, "real", bale)            # کلاینت واقعی بله: نبض به تلگرام فوروارد نمی‌شود
            res = await asyncio.to_thread(board.execute, real, plan)
            board.apply(state, plan, res)
        except Exception as exc:                          # noqa: BLE001  نبض هرگز حلقه‌ی اصلی را نمی‌شکند
            log.warning("Pulse tick failed: %s", type(exc).__name__)

    poll.digest_tick = digest_then_pulse
    log.info("Pulse enabled (interval=%ss, window=%sh)", board.interval, board.window_h)
    return board


if __name__ == "__main__":
    if "--test-bale" in sys.argv:
        sys.exit(poll.test_bale())
    install()
    sys.exit(asyncio.run(poll.run()))
