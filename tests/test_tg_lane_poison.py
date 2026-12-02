import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import telegram_out as T
from telegram_out import TelegramBot, TelegramLane, TgError, error_kind, is_item_error
from state import State

class Clock:
    def __init__(s, t=1_000_000.0): s.t = t
    def __call__(s): return s.t
class FakeBot:
    def __init__(s): s.calls = []; s.fail = []
    def _maybe(s):
        if s.fail:
            e = s.fail.pop(0)
            if e: raise e
    def send_text(s, chat, text): s._maybe(); s.calls.append(("text", text))
    def send_media(s, chat, path, caption, kind): s._maybe(); s.calls.append(("media", caption, kind))
def mk(): return State(os.path.join(tempfile.mkdtemp(), "s.json"))
async def drain(lane, clk, max_loops=600):
    sleeps = []
    async def fs(t): sleeps.append(round(t, 2)); clk.t += t; await asyncio.sleep(0)
    lane._sleep = fs; lane._stop = False
    task = asyncio.create_task(lane.run())
    for _ in range(max_loops):
        await asyncio.sleep(0.003)
        if not lane._dq: break
    await asyncio.sleep(0.05); lane.stop(); await asyncio.wait_for(task, 5)
    return sleeps
def media_file(): p = os.path.join(tempfile.mkdtemp(), "v.mp4"); open(p, "wb").write(b"x" * 10); return p
def setup(): clk = Clock(); bot = FakeBot(); lane = TelegramLane(bot, "@d", mk(), clock=clk, min_interval=3.5); return clk, bot, lane
E400 = lambda kind="media_invalid": TgError("x", status=400, kind=kind)

# ---- ۱) بازتولید باگ: پیامِ خراب سرِ صف، بقیه پشتش گیر نمی‌کنند (قبلاً تا ۳ ساعت)
clk, bot, lane = setup(); t0 = clk.t
lane.submit_text("پیام خراب"); lane.submit_text("پیام سالم ۱"); lane.submit_text("پیام سالم ۲")
bot.fail = [E400("other")]
sl = asyncio.run(drain(lane, clk))
assert [c[1] for c in bot.calls] == ["پیام سالم ۱", "پیام سالم ۲"], bot.calls
assert lane.counters["dropped_permanent"] == 1 and lane.counters["failed_attempts"] == 1 and lane.status()["queued"] == 0
assert clk.t - t0 < 30 and max(sl) <= 3.5, (clk.t - t0, sl)                          # چند ثانیه، نه ساعت؛ بدون backoff ۵/۱۰/۲۰.. ثانیه‌ای

# ---- ۲) رسانه‌ی نپذیرفته‌شده: خبر از دست نمی‌رود؛ کپشن به‌صورت متن، و بعدی‌ها بدون تأخیر
clk, bot, lane = setup(); t0 = clk.t
lane.submit_media(media_file(), "خبر مهم همراه ویدئو", "video"); lane.submit_text("بعدی")
bot.fail = [E400("media_invalid")]
sl = asyncio.run(drain(lane, clk))
assert bot.calls == [("text", "خبر مهم همراه ویدئو"), ("text", "بعدی")], bot.calls
assert lane.counters["media_to_text"] == 1 and lane.counters["dropped_permanent"] == 0 and lane.counters["sent"] == 2
assert clk.t - t0 < 30 and max(sl) <= 3.5
assert not [f for f in os.listdir(lane._tmp)], "فایل رسانه باید پاک شود"                 # نشتِ فایل موقت نیست

# ---- ۳) رسانه‌ی بدون کپشن که نپذیرفته شد: حذف (چیزی برای نگه‌داشتن نیست)؛ ۴۱۳ هم همین‌طور
clk, bot, lane = setup()
lane.submit_media(media_file(), "", "photo"); lane.submit_text("بعدی")
bot.fail = [TgError("x", status=413, kind="too_large")]
asyncio.run(drain(lane, clk))
assert bot.calls == [("text", "بعدی")] and lane.counters["dropped_permanent"] == 1

# ---- ۴) خطای «کلیِ مقصد» (chat not found / دسترسی) دائمیِ یک پیام نیست: مثل قبل با backoff تکرار می‌شود و حذف نمی‌شود
clk, bot, lane = setup()
lane.submit_text("الف"); bot.fail = [E400("chat"), E400("chat"), None]
sl = asyncio.run(drain(lane, clk))
assert bot.calls == [("text", "الف")] and lane.counters["dropped_permanent"] == 0 and lane.counters["failed_attempts"] == 2 and max(sl) >= 5   # backoff واقعی
assert not is_item_error(E400("chat")) and is_item_error(E400("other")) and is_item_error(TgError("x", status=413))
# ---- ۵) خطای موقت (۴۲۹ با retry_after، ۵۰۲، شبکه، ۴۰۳) مثل قبل: تکرار و حفظ ترتیب، بدون حذف
for err in (TgError("x", status=429, retry_after=40), TgError("x", status=502), TgError("x"), TgError("x", status=403)):
    clk, bot, lane = setup(); lane.submit_text("الف"); lane.submit_text("ب"); bot.fail = [err, None]
    sl = asyncio.run(drain(lane, clk))
    assert [c[1] for c in bot.calls] == ["الف", "ب"] and lane.counters["dropped_permanent"] == 0 and lane.counters["failed_attempts"] == 1, err.status
    assert max(sl) >= 5                                                              # واقعاً صبر کرد

# ---- ۶) قطعیِ کاملِ تلگرام (۳ ساعت ۵۰۲): پیام‌ها نگه داشته می‌شوند و ترتیبشان حفظ می‌شود؛ بعد از وصل‌شدن همه می‌روند
clk, bot, lane = setup(); lane.submit_text("۱"); lane.submit_text("۲")
bot.fail = [TgError("x", status=502)] * 6 + [None]
asyncio.run(drain(lane, clk, max_loops=900))
assert [c[1] for c in bot.calls] == ["۱", "۲"] and lane.counters["dropped_permanent"] == 0 and lane.counters["failed_attempts"] == 6

# ---- ۷) وضعیت: علت‌ها دیده می‌شوند و با موفقیتِ بعدی پاک نمی‌شوند (قبلاً last_error بلافاصله null می‌شد)
clk, bot, lane = setup(); lane.submit_media(media_file(), "ک", "video"); lane.submit_text("سالم")
bot.fail = [E400("media_invalid")]; asyncio.run(drain(lane, clk))
st = lane.status()
assert st["last_error"] is None and st["errors"] == {"400:media_invalid": 1} and st["last_failure"]["kind"] == "media_invalid" and st["last_failure"]["status"] == 400
assert st["media_to_text"] == 1 and "dropped_permanent" in st
assert "ک" not in str(st["last_failure"]) and "خبر" not in str(st)                   # هیچ متنِ پیامی در وضعیت (عمومی) نیست

# ---- ۸) دسته‌بندیِ علت از پاسخ واقعیِ تلگرام؛ متن خام هرگز در پیام خطا نمی‌آید
for status, desc, kind in [(400, "Bad Request: PHOTO_INVALID_DIMENSIONS", "media_invalid"), (400, "Bad Request: wrong file identifier/HTTP URL specified", "media_invalid"),
                           (400, "Bad Request: failed to get HTTP URL content", "media_invalid"), (413, "Request Entity Too Large", "too_large"),
                           (400, "Bad Request: file is too big", "too_large"), (400, "Bad Request: chat not found", "chat"),
                           (403, "Forbidden: bot was kicked from the channel chat", "chat"), (400, "Bad Request: can't parse entities: x", "parse"),
                           (400, "Bad Request: something new", "other"), (500, None, "other"), (400, "", "other")]:
    assert error_kind(status, desc) == kind, (status, desc, error_kind(status, desc))
class R:
    def __init__(s, code, body): s.status_code = code; s._b = body
    def json(s): return s._b
class S:
    def __init__(s, r): s.r = r
    def post(s, *a, **k): return s.r
bot = TelegramBot("TOK123", session=S(R(400, {"ok": False, "description": "Bad Request: PHOTO_INVALID_DIMENSIONS secret-text", "parameters": {}})))
try: bot.send_text("@d", "x"); raise SystemExit("must raise")
except TgError as e: assert e.status == 400 and e.kind == "media_invalid" and "PHOTO" not in str(e) and "secret" not in str(e) and "TOK123" not in str(e)
print("tg poison tests ok")
