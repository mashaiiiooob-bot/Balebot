"""دفتر تحویل (outbox.py) + طبقه‌بندی خطای بله (bale_client.py) + سناریوهای واقعیِ تولید پیام تکراری."""
import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import requests
import outbox, poll
from bale_client import BaleClient, BaleError
from state import State

# ------------------------------------------------------------------ کلید محتوا
k = outbox.content_key
base = "فوری: انفجار در اصفهان؛ ۳ نفر مصدوم شدند"
assert k(base) == k("فوری: انفجار در اصفهان؛ 3 نفر مصدوم شدند")                       # رقم فارسی/لاتین
assert k(base) == k("فوری:  انفجار در اصفهان — ۳ نفر مصدوم شدند 🔴 https://t.me/x/1 @chan #خبر")  # لینک/منشن/هشتگ/ایموجی/فاصله
assert k(base) != k("فوری: انفجار در تبریز؛ ۳ نفر مصدوم شدند")                         # مکان متفاوت = خبر دیگر
assert k(base) != k("فوری: انفجار در اصفهان؛ ۴ نفر مصدوم شدند")                        # عدد متفاوت = خبر دیگر
assert k(base, "photo", 100) != k(base, "photo", 200) and k(base) != k(base, "photo", 100)   # مدیای متفاوت
assert k("") == "" and k("🔴🔴 !!!") == ""                                              # بدون واژه = بدون کلید (مسیر قدیمی)
os.environ["TG_API_HASH"] = "A"; ka = k(base); os.environ["TG_API_HASH"] = "B"; kb = k(base)
assert ka != kb                                                                         # نمکی: هش بدون راز قابل حدس نیست
os.environ["TG_API_HASH"] = "A"

# ------------------------------------------------------------------ دفتر
class Clock:
    t = 1_000_000.0
    def __call__(self): return self.t
clk = Clock()
st = State(tempfile.mkdtemp() + "/s.json")
L = outbox.Ledger(st, ttl=3600, cap=5, policy="skip", durable=False, clock=clk)
assert L.known("a") is None and L.claim("a", "x:1") is True
assert L.known("a") == "sending" and L.claim("a", "x:2") is False                       # ادعای دوم رد می‌شود
L.done("a"); assert L.known("a") == "sent"
L.release("a"); assert L.known("a") is None and L.claim("a")                            # آزادسازی فقط برای «قطعاً نرسید»
clk.t += 3601; assert L.known("a") is None                                              # TTL
for i in range(8): clk.t += 1; L.claim(f"k{i}"); L.done(f"k{i}")
L._prune(); assert len(L.d) <= 5                                                        # سقف
assert L.claim("") is True                                                              # بدون کلید: همیشه مجاز

# ------------------------------------------------------------------ send_once
def mk(policy="skip"):
    return outbox.Ledger(State(tempfile.mkdtemp() + "/s.json"), policy=policy, durable=False)

async def ok(): return None
def boom(exc):
    async def f(): raise exc
    return f

L = mk()
asyncio.run(outbox.send_once(L, "k", "r", ok)); assert L.known("k") == "sent"
try: asyncio.run(outbox.send_once(L, "k", "r", ok)); raise SystemExit("must skip")
except outbox.AlreadyDelivered: pass

L = mk(); e = BaleError("Bale HTTP 404 on sendMessage", delivered=False)
try: asyncio.run(outbox.send_once(L, "k", "r", boom(e))); raise SystemExit("must raise")
except BaleError: pass
assert L.known("k") is None                                                             # قطعاً نرسیده → قابل تلاش مجدد

L = mk(); e = BaleError("Bale network error on sendMessage: ReadTimeout", delivered=None)
try: asyncio.run(outbox.send_once(L, "k", "r", boom(e))); raise SystemExit("must raise")
except outbox.Unconfirmed: pass
assert L.known("k") == "sending"                                                        # نامشخص → ادعا می‌ماند → دوباره نمی‌رود

L = mk(); e = BaleError("x", delivered=False, partial=True)
try: asyncio.run(outbox.send_once(L, "k", "r", boom(e))); raise SystemExit("must raise")
except outbox.Unconfirmed: pass                                                         # جزئی‌رفته → هرگز از اول نفرست

L = mk("retry"); e = BaleError("Bale network error on sendMessage: ReadTimeout", delivered=None)
try: asyncio.run(outbox.send_once(L, "k", "r", boom(e))); raise SystemExit("must raise")
except BaleError: pass
assert L.known("k") is None                                                             # سیاست retry = رفتار قدیمی

L = mk()
try: asyncio.run(outbox.send_once(L, "k", "r", boom(OSError("download failed")))); raise SystemExit("must raise")
except OSError: pass
assert L.known("k") is None                                                             # خطای پیش از ارسال (دانلود مدیا) امن است

# ------------------------------------------------------------------ طبقه‌بندی خطای BaleClient
class Resp:
    def __init__(self, code=200, js=None): self.status_code = code; self._js = js if js is not None else {"ok": True, "result": {}}
    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(response=self); raise err
    def json(self): return self._js

class Sess:
    def __init__(self, *steps): self.steps = list(steps); self.calls = 0
    def post(self, *a, **k):
        self.calls += 1; s = self.steps.pop(0)
        if isinstance(s, Exception): raise s
        return s

def bale(*steps):
    c = BaleClient("TOKEN"); c.session = Sess(*steps); return c

def err_of(fn):
    try: fn()
    except BaleError as exc: return exc
    raise SystemExit("must raise")

e = err_of(lambda: bale(requests.ReadTimeout("t")).send_text(1, "x")); assert e.delivered is None and "Bale network error" in str(e)
e = err_of(lambda: bale(requests.ConnectTimeout("t")).send_text(1, "x")); assert e.delivered is False
e = err_of(lambda: bale(requests.ConnectionError("Connection aborted.", "RemoteDisconnected")).send_text(1, "x")); assert e.delivered is None
e = err_of(lambda: bale(requests.ConnectionError("Name or service not known")).send_text(1, "x")); assert e.delivered is False
e = err_of(lambda: bale(Resp(504)).send_text(1, "x")); assert e.delivered is None and str(e) == "Bale HTTP 504 on sendMessage"
e = err_of(lambda: bale(Resp(408)).send_text(1, "x")); assert e.delivered is None
for code in (400, 404, 429, 500, 502, 503): e = err_of(lambda c=code: bale(Resp(c)).send_text(1, "x")); assert e.delivered is False, code
e = err_of(lambda: bale(Resp(200, {"ok": False})).send_text(1, "x")); assert e.delivered is False
# متن‌ها همان قبلی‌اند (SERVICE_ERR به آن‌ها وابسته است)
for ex in (err_of(lambda: bale(Resp(503)).send_text(1, "x")), err_of(lambda: bale(requests.ReadTimeout("t")).send_text(1, "x"))):
    assert poll.SERVICE_ERR.search(str(ex)), str(ex)
# متن بلند: تکه‌ی دوم شکست بخورد = partial
long_text = ("جمله‌ی خبر. " * 600)
e = err_of(lambda: bale(Resp(), requests.ReadTimeout("t")).send_text(1, long_text)); assert e.partial is True
e = err_of(lambda: bale(requests.ReadTimeout("t")).send_text(1, long_text)); assert e.partial is False     # تکه‌ی اول: چیزی نرفته (ولی نامشخص)
# مدیا رفت، کپشن بلند جدا نرفت = partial
f = tempfile.mkdtemp() + "/p.jpg"; open(f, "wb").write(b"x")
e = err_of(lambda: bale(Resp(), Resp(503)).send_media(1, f, "ک" * 1500, "photo")); assert e.partial is True

# ------------------------------------------------------------------ سناریوهای کامل (process_source)
class Msg:
    def __init__(self, i, text): self.id = i; self.message = text; self.media = None; self.file = None
class EntA: id = 42; title = "ChanA"; username = "a"
class EntB: id = 43; title = "ChanB"; username = "b"
class FakeClient:
    def __init__(self, msgs): self.msgs = msgs
    async def get_messages(self, e, limit=1): return sorted(self.msgs, key=lambda m: -m.id)[:limit]
    def iter_messages(self, e, min_id=0, reverse=True, limit=100):
        async def g():
            for m in sorted(self.msgs, key=lambda m: m.id):
                if m.id > min_id: yield m
        return g()
class FakeBale:
    """mode: ok | lost_response (بله پیام را می‌گیرد ولی پاسخ برنمی‌گردد) | reject (قطعاً نمی‌رسد)"""
    def __init__(self): self.delivered = []; self.mode = "ok"
    def send_text(self, chat, text):
        if self.mode == "lost_response":
            self.delivered.append(text); raise BaleError("Bale network error on sendMessage: ReadTimeout", delivered=None)
        if self.mode == "reject": raise BaleError("Bale HTTP 404 on sendMessage", delivered=False)
        self.delivered.append(text)

def new_env():
    d = tempfile.mkdtemp(); path = d + "/state.json"
    msgs = [Msg(1, "خبر قدیمی")]; c = FakeClient(msgs); b = FakeBale(); s = State(path)
    poll.LEDGER = outbox.Ledger(s, policy="skip", durable=False)
    asyncio.run(poll.process_source(c, b, s, EntA(), d))        # اجرای اول: از «اکنون»
    return d, path, msgs, c, b, s

def go(c, b, s, ent=EntA, d=None):
    asyncio.run(poll.process_source(c, b, s, ent(), d or tempfile.mkdtemp()))

key = poll.key_for(EntA())
NEWS = "فوری: انفجار در اصفهان؛ ۳ نفر مصدوم شدند"

# س۱) پاسخ بله گم می‌شود ولی پیام رسیده: قبلاً دور بعد دوباره می‌رفت؛ حالا فقط یک‌بار
d, path, msgs, c, b, s = new_env(); msgs.append(Msg(2, NEWS)); b.mode = "lost_response"
u0 = poll.STATS["delivery_unknown"]
go(c, b, s); assert len(b.delivered) == 1 and poll.STATS["delivery_unknown"] == u0 + 1
assert s.last_id(key) == 2                                      # checkpoint جلو رفت؛ شکست/تلاش مجدد ثبت نشد
b.mode = "ok"; go(c, b, State(path)); go(c, b, s)
assert len(b.delivered) == 1, b.delivered                       # هرگز تکرار نشد

# س۲) رد قطعی (۴۰۴): ادعا آزاد می‌شود، پیام نگه داشته می‌شود و بعد از رفع مشکل دقیقاً یک‌بار می‌رود
d, path, msgs, c, b, s = new_env(); msgs.append(Msg(2, NEWS)); b.mode = "reject"
go(c, b, s); assert b.delivered == [] and s.last_id(key) == 1   # checkpoint جلو نرفت
b.mode = "ok"; poll.OUTAGE.update({"until": 0.0, "step": 0, "since": 0.0})   # backoff قطعی بله (منطق قدیمی) تمام شد
go(c, b, s); go(c, b, s)
assert len(b.delivered) == 1 and s.last_id(key) == 2, b.delivered

# س۳) ران وسط ارسال می‌میرد (ادعا پایدار شده ولی نه checkpoint نه seen): ران بعد نباید دوباره بفرستد
d, path, msgs, c, b, s = new_env(); msgs.append(Msg(2, NEWS))
led = poll.LEDGER; assert led.claim(poll.ledger_key(msgs[-1], poll.clean_message(NEWS, None, [], poll.settings.BLOCKLIST)), "crash:2")
asyncio.run(led.flush())                                        # مثل push پیش از ارسال
s2 = State(path); poll.LEDGER = outbox.Ledger(s2, policy="skip", durable=False)
assert len(poll.LEDGER.d) == 1                                  # از «دیسک» برگشت
n0 = poll.STATS["ledger_dup"]
go(c, b, s2); assert b.delivered == [] and poll.STATS["ledger_dup"] == n0 + 1 and s2.last_id(key) == 2

# س۴) لایه‌ی احتمالاتی (dedupe) خطا کند/کور باشد: متن یکسان از کانال دیگر باز هم فقط یک‌بار می‌رود، بدون هیچ تماس AI
d, path, msgs, c, b, s = new_env()
orig = poll.classify
poll.classify = lambda raw, text, state: (None, poll.signature(text))   # dedupe «همه چیز جدید است» می‌گوید
class Boom:
    mode = "on"
    def __getattr__(self, n): raise AssertionError("AI must not be called for an exact repeat: " + n)
aic, poll.AIC = poll.AIC, None
try:
    msgs.append(Msg(2, NEWS)); go(c, b, s)
    cB = FakeClient([Msg(1, "قدیمی")]); go(cB, b, s, EntB)                     # اجرای اول کانال B: از اکنون
    cB.msgs.append(Msg(2, NEWS + " 🔴 @chanB")); go(cB, b, s, EntB)
finally:
    poll.classify = orig; poll.AIC = aic
assert len(b.delivered) == 1, b.delivered

# س۵) خطا در حسابداریِ «بعد از ارسال»: (اندازه‌گیری شد) کد قدیمی هم اینجا تکرار نمی‌ساخت، ولی فقط به‌لطف dedupe احتمالاتی؛ حالا قطعی است
d, path, msgs, c, b, s = new_env(); msgs.append(Msg(2, NEWS))
real_event = poll.SINK.event
def bad_event(*a, **k):
    if len(a) > 2 and a[2] == "sent": raise RuntimeError("sink down")
    return real_event(*a, **k)
poll.SINK.event = bad_event
try:
    go(c, b, s); go(c, b, s); go(c, b, State(path))
finally:
    poll.SINK.event = real_event
assert len(b.delivered) == 1, b.delivered

# س۶) غیرمنتظره نباشد: پیام‌های متفاوت همه می‌روند (دفتر نباید خبر جدید را ببلعد)
d, path, msgs, c, b, s = new_env()
msgs += [Msg(2, NEWS), Msg(3, "فوری: انفجار در تبریز؛ ۳ نفر مصدوم شدند"), Msg(4, "فوری: حادثه رانندگی در مشهد؛ ۲ کشته")]
go(c, b, s); assert len(b.delivered) == 3, b.delivered

# ------------------------------------------------------------------ پایداری state
d = tempfile.mkdtemp(); p = d + "/s.json"; s = State(p); L = outbox.Ledger(s, durable=False)
L.claim("abc", "r"); L.done("abc"); asyncio.run(L.flush())
s3 = State(p); assert s3.data["ledger"].get("abc", {}).get("s") == "sent"
import json
raw = json.load(open(p)); raw["ledger"]["bad"] = "junk"; raw["ledger"]["bad2"] = {"s": "weird"}
json.dump(raw, open(p, "w")); s4 = State(p)                    # ledger در HMAC نیست؛ داده‌ی خراب فقط فیلتر می‌شود
assert "bad" not in s4.data["ledger"] and "bad2" not in s4.data["ledger"] and "abc" in s4.data["ledger"]
print("ALL OK")

# ------------------------------------------------------------------ مدار-شکن پوش پایدار
calls = []
def bad_push(): calls.append(1); return False
Lc = outbox.Ledger(State(tempfile.mkdtemp() + "/s.json"), durable=True, pusher=bad_push)
for _ in range(6): Lc.claim(f"x{_}"); asyncio.run(Lc.flush())
assert len(calls) == 3 and Lc.c["flush_fail"] == 3 and Lc.c["flush_skipped"] == 3       # بعد از ۳ شکست، ۵ دقیقه push نمی‌کند
good = []
Lg = outbox.Ledger(State(tempfile.mkdtemp() + "/s.json"), durable=True, pusher=lambda: good.append(1) or True)
asyncio.run(Lg.flush()); asyncio.run(Lg.flush()); assert len(good) == 2 and Lg.c["flush_ok"] == 2
print("ALL OK (breaker)")
