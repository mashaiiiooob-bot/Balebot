import asyncio, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import poll, settings
from state import State
from dedupe import signature


class Msg:
    def __init__(self, i, text): self.id = i; self.message = text; self.media = None; self.file = None


class Ent: id = 77; title = "Chan"; username = "c"


class FakeClient:
    def __init__(self, msgs): self.msgs = msgs
    async def get_messages(self, e, limit=1): return sorted(self.msgs, key=lambda m: -m.id)[:limit]
    def iter_messages(self, e, min_id=0, reverse=True, limit=100):
        async def g():
            for m in sorted(self.msgs, key=lambda m: m.id):
                if m.id > min_id: yield m
        return g()


class FakeBale:
    def __init__(self): self.sent = []; self.fail = False
    def send_text(self, chat, text):
        if self.fail: raise RuntimeError("boom")
        self.sent.append(text)


# وضعیت سراسری را ذخیره و در پایان برمی‌گردانیم (آلوده‌نشدن تست‌های دیگر)
_S = (settings.DEFER_MODE, settings.DEFER_MIN_IMP, settings.DEFER_MAX_MIN, settings.DEFER_MAX_QUEUE, settings.MAX_PER_HOUR,
      list(poll.SENT_TS), dict(poll.STATS), poll.apply_gate, poll.AIC, dict(poll.SEM), list(poll.DEFER_Q), poll.BRAIN)
settings.DEFER_MODE, settings.DEFER_MIN_IMP, settings.DEFER_MAX_MIN, settings.DEFER_MAX_QUEUE, settings.MAX_PER_HOUR = "on", 4, 45, 3, 2
poll.AIC = None; poll.SEM["mode"] = "off"; poll.SEM["vec"] = None
for k in ("deferred", "defer_sent", "defer_expired", "defer_dropped", "defer_dup", "defer_failed", "rate_cap", "sent"): poll.STATS[k] = 0


def reset():
    poll.DEFER_Q.clear(); poll.SENT_TS.clear()
    for k in ("deferred", "defer_sent", "defer_expired", "defer_dropped", "defer_dup", "defer_failed", "rate_cap", "sent"): poll.STATS[k] = 0


def item(i, imp, t, text=None):
    return dict(key="k" * 16, msg=Msg(i, text or f"فوری: حادثه {i}"), raw=text or f"فوری: حادثه {i}", text=text or f"فوری: حادثه {i}",
                text_only=False, tmpdir=tempfile.mkdtemp(), imp=imp, t=t)


def enq(i, imp, t=None):
    it = item(i, imp, t or time.time())
    return poll.defer_enqueue(it["key"], it["msg"], it["raw"], it["text"], None, False, it["tmpdir"], imp, now=it["t"])


now = time.time()
# ---- شرایط ورود به صف
reset(); settings.DEFER_MODE = "off"; assert enq(1, 5) is False and not poll.DEFER_Q
settings.DEFER_MODE = "on"
assert enq(1, 3) is False and enq(2, None) is False and not poll.DEFER_Q          # اهمیت کمتر از DEFER_MIN_IMP یا نامشخص: وارد صف نمی‌شود
settings.MAX_PER_HOUR = 0; assert enq(3, 5) is False; settings.MAX_PER_HOUR = 2    # سقف خاموش = صفی لازم نیست
assert enq(4, 4, now - 100) is True and len(poll.DEFER_Q) == 1

# ---- سرریز: کم‌اهمیت‌ترین و در برابری قدیمی‌ترین قربانی می‌شود
reset(); assert enq(1, 4, now - 300) and enq(2, 5, now - 200) and enq(3, 4, now - 100)
assert enq(4, 5, now - 50) is True and poll.STATS["defer_dropped"] == 1
assert sorted(i["msg"].id for i in poll.DEFER_Q) == [2, 3, 4]                       # پیام ۱ (اهمیت ۴، قدیمی‌ترین) حذف شد
reset(); assert enq(1, 5, now - 3) and enq(2, 5, now - 2) and enq(3, 5, now - 1)
assert enq(4, 4, now) is False and len(poll.DEFER_Q) == 3                            # تازه‌وارد کم‌اهمیت‌ترین است: خودش رد می‌شود، صف دست‌نخورده

# ---- تخلیه: اولویت اهمیت، سپس تازه‌ترین؛ تا سقف ساعتی؛ انقضا
settings.DEFER_MAX_QUEUE = 10
reset(); b = FakeBale(); st = State(tempfile.mkdtemp() + "/s.json"); t0 = time.time()
for i, imp, age in ((1, 4, 600), (2, 5, 500), (3, 4, 100), (4, 4, 300)): assert enq(i, imp, t0 - age)
poll.SENT_TS.extend([t0] * 4)                                                     # دو برابر سقف (۲×۲): حتی اهمیت ۵ هم مجاز نیست
asyncio.run(poll.drain_deferred(b, st, FakeClient([]), tempfile.mkdtemp())); assert b.sent == [] and len(poll.DEFER_Q) == 4      # ظرفیتی نیست: چیزی نمی‌رود، چیزی هم گم نمی‌شود
poll.SENT_TS.clear()
asyncio.run(poll.drain_deferred(b, st, FakeClient([]), tempfile.mkdtemp()))
assert [m.split("\n")[0] for m in b.sent] == ["فوری: حادثه 2", "فوری: حادثه 3"], b.sent                          # اهمیت ۵ اول، بعد تازه‌ترینِ اهمیت ۴؛ سپس سقف دوباره پر
assert poll.STATS["defer_sent"] == 2 and poll.STATS["sent"] == 2 and sorted(i["msg"].id for i in poll.DEFER_Q) == [1, 4]
for it in poll.DEFER_Q: it["t"] -= 3000                                             # بیش از ۴۵ دقیقه گذشته
asyncio.run(poll.drain_deferred(b, st, FakeClient([]), tempfile.mkdtemp())); assert not poll.DEFER_Q and poll.STATS["defer_expired"] == 2 and len(b.sent) == 2

# ---- پیش از ارسال دوباره تکراری‌بودن سنجیده می‌شود
reset(); b = FakeBale(); st = State(tempfile.mkdtemp() + "/s.json")
text = "فوری: انفجار در اصفهان ۲ کشته داشت"
assert enq(9, 5) is True; poll.DEFER_Q[0].update(text=text, raw=text, msg=Msg(9, text))
st.add_seen(signature(text), time.time())                                           # در این فاصله همین خبر از منبع دیگری رفته
asyncio.run(poll.drain_deferred(b, st, FakeClient([]), tempfile.mkdtemp())); assert b.sent == [] and poll.STATS["defer_dup"] == 1 and poll.STATS["defer_sent"] == 0

# ---- شکست ارسال: گم‌نمی‌شود بی‌صدا؛ شمارنده بالا می‌رود و صف گیر نمی‌کند
reset(); b = FakeBale(); b.fail = True; st = State(tempfile.mkdtemp() + "/s.json")
assert enq(10, 5) and enq(11, 5, time.time() + 1)
asyncio.run(poll.drain_deferred(b, st, FakeClient([]), tempfile.mkdtemp())); assert poll.STATS["defer_failed"] == 2 and not poll.DEFER_Q and poll.STATS["sent"] == 0

# ---- یکپارچگی با process_source: پیامِ مهمِ مواجه با سقف حذف نمی‌شود؛ checkpoint جلو می‌رود؛ بعد ارسال می‌شود
# Mock AI gate to return importance=4 for the test message
class MockProvider:
    def gate(self, text, terms, state):
        poll.GATE_IMP["v"] = 4
        return (False, False, 4)  # not banned, not ad, importance=4
    def analyze(self, text, olds, terms, state):
        return None  # analyst disabled
    def judge_duplicate(self, new_text, old_texts, state):
        return None

class MockAIC:
    mode = "on"
    gate = "on"
    providers = [MockProvider()]
    failed = []
    def allow(self, state): return True
    def can_analyze(self, state, exclude=()): return False
    def judge_gate(self, text, terms, state):
        poll.GATE_IMP["v"] = 4
        return (False, False, 4)
    def judge_duplicate(self, new_text, old_texts, state):
        return None

poll.AIC = MockAIC()
poll.ANALYST["on"] = False

reset(); b = FakeBale(); st = State(tempfile.mkdtemp() + "/s.json"); key = poll.key_for(Ent())
msgs = [Msg(1, "قدیمی")]; c = FakeClient(msgs)
run = lambda: asyncio.run(poll.process_source(c, b, st, Ent(), tempfile.mkdtemp()))
run(); msgs.append(Msg(2, "فوری: حادثه در تهران ۳ مصدوم"))
poll.SENT_TS.extend([time.time(), time.time()])                                     # سقف پر
run()
assert b.sent == [] and len(poll.DEFER_Q) == 1 and poll.STATS["deferred"] == 1 and poll.STATS["rate_cap"] == 1     # rate_cap = دفعات رسیدن به سقف؛ deferred = چندتایش در صف ماند
assert st.last_id(key) == 2                                                         # پیام مصرف شد (دوباره از تلگرام نمی‌آید)
poll.SENT_TS.clear(); asyncio.run(poll.drain_deferred(b, st, c, tempfile.mkdtemp()))
assert [m.split("\n")[0] for m in b.sent] == ["فوری: حادثه در تهران ۳ مصدوم"] and poll.STATS["defer_sent"] == 1
# ---- هم‌ارزیِ دو مسیر ارسال: process_source (درون‌خطی، به‌خاطر لنگرهای نصاب dup_manager) و send_deferred (record_sent)
def snapshot(st):
    return {"sent": poll.STATS["sent"], "recent": len(poll.RECENT), "sent_ts": len(poll.SENT_TS), "seen": len(list(st.recent_seen(time.time()))),
            "recent_keys": sorted(poll.RECENT[-1]) if poll.RECENT else None}
settings.DEFER_MODE = "on"
reset(); poll.RECENT.clear(); b = FakeBale(); st = State(tempfile.mkdtemp() + "/s.json"); msgs = [Msg(1, "قدیمی")]; c = FakeClient(msgs)
run(); msgs.append(Msg(2, "فوری: حادثه در شیراز ۴ مصدوم")); run()                      # مسیر معمول: ظرفیت هست
normal = snapshot(st)
reset(); poll.RECENT.clear(); b = FakeBale(); st = State(tempfile.mkdtemp() + "/s.json")
text = "فوری: حادثه در شیراز ۴ مصدوم"
assert enq(7, 5); poll.DEFER_Q[0].update(text=text, raw=text, msg=Msg(7, text))
asyncio.run(poll.drain_deferred(b, st, c, tempfile.mkdtemp()))                                             # مسیر صف
deferred = snapshot(st)
assert normal == deferred and normal["sent"] == 1 and normal["recent"] == 1 and normal["sent_ts"] == 1 and normal["seen"] == 1, (normal, deferred)
# لنگرهای نصاب dup_manager هنوز دقیقاً یک‌بار هستند و نصب «complete» است (تغییر ساختار poll.py بی‌صدا نصاب را خراب نکند)
import re, subprocess
src = open(os.path.join(os.path.dirname(__file__), "..", "poll.py"), encoding="utf-8").read()
for line in ('STATS["sent"] += 1', "STATS[reason] += 1", 'STATS["failed"] += 1'):
    assert len([l for l in src.split("\n") if l.strip() == line]) == 1, line
out = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "tools", "apply_dup_hooks.py"), "--check"], capture_output=True, text=True)
assert out.returncode == 0 and "partial" not in out.stdout and "absent" not in out.stdout, out.stdout
settings.DEFER_MODE = "off"
# DEFER_MODE=off: رفتار قبلی (حذف قطعی با rate_cap)
settings.DEFER_MODE = "off"; reset(); b = FakeBale(); st = State(tempfile.mkdtemp() + "/s.json"); msgs = [Msg(1, "قدیمی")]; c = FakeClient(msgs)
run(); msgs.append(Msg(2, "فوری: حادثه در تهران ۳ مصدوم")); poll.SENT_TS.extend([time.time(), time.time()]); run()
assert b.sent == [] and not poll.DEFER_Q and poll.STATS["rate_cap"] == 1 and poll.STATS["deferred"] == 0

(settings.DEFER_MODE, settings.DEFER_MIN_IMP, settings.DEFER_MAX_MIN, settings.DEFER_MAX_QUEUE, settings.MAX_PER_HOUR) = _S[:5]
poll.SENT_TS.clear(); poll.SENT_TS.extend(_S[5]); poll.apply_gate, poll.AIC, poll.BRAIN = _S[7], _S[8], _S[11]
for _d, _v in ((poll.STATS, _S[6]), (poll.SEM, _S[9])): _d.clear(); _d.update(_v)
poll.DEFER_Q.clear(); poll.DEFER_Q.extend(_S[10])
print("defer tests ok")
