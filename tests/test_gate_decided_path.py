import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import poll, settings
from state import State

class Msg:
    def __init__(s, i, t): s.id = i; s.message = t; s.media = None; s.file = None
class Ent: id = 7; title = "C"; username = "c"
class FC:
    def __init__(s, m): s.m = m
    async def get_messages(s, e, limit=1): return sorted(s.m, key=lambda x: -x.id)[:limit]
    def iter_messages(s, e, min_id=0, reverse=True, limit=100):
        async def g():
            for x in sorted(s.m, key=lambda x: x.id):
                if x.id > min_id: yield x
        return g()
class FB:
    def __init__(s): s.sent = []
    def send_text(s, c, t): s.sent.append(t)

_S = (poll.AIC, dict(poll.ANALYST), dict(poll.STATS), dict(poll.GATE_IMP), poll.apply_semantic, poll.apply_gate, poll.apply_analyst_and_gate, settings.MAX_PER_HOUR, settings.MIN_IMPORTANCE, dict(poll.OUTAGE))
poll.OUTAGE.update({"until": 0.0, "step": 0, "since": 0.0}); settings.MAX_PER_HOUR = 0

def scenario(sem, gate_result=("ad",), combined=None):
    """sem: (reason, decided) از مرحله‌ی معنایی؛ gate_result: دلیلی که دروازه‌ی جدا برمی‌گرداند؛ combined: (reason, analysed) از مسیر ادغام‌شده."""
    calls = {"gate": 0, "combined": 0}
    async def fake_sem(reason, sig, text, state): return sem
    async def fake_gate(text, state):
        calls["gate"] += 1; poll.GATE_IMP["v"] = 4; return gate_result[0] if gate_result[0] else None
    async def fake_combined(text, sig, state, olds, prior=None):
        calls["combined"] += 1; return combined
    poll.apply_semantic, poll.apply_gate, poll.apply_analyst_and_gate = fake_sem, fake_gate, fake_combined
    poll.AIC = None; poll.ANALYST["on"] = False
    st = State(tempfile.mkdtemp() + "/s.json"); b = FB(); msgs = [Msg(1, "قدیمی")]; c = FC(msgs)
    run = lambda: asyncio.run(poll.process_source(c, b, st, Ent(), tempfile.mkdtemp()))
    run(); msgs.append(Msg(2, "فوری: حمله به پایگاه نظامی در اصفهان با ۳ کشته")); run()
    return b, calls

# ---- ۱) رگرسیونِ واقعی: معنایی «قطعاً جدید» (decided=True) ⇒ تحلیل‌گر ادغام‌شده اجرا نمی‌شود، ولی دروازه‌ی AI باید اجرا شود
b, c = scenario((None, True), gate_result=("ai_ad",));  assert c == {"gate": 1, "combined": 0} and b.sent == [], (c, b.sent)         # تبلیغ مسدود
b, c = scenario((None, True), gate_result=("ai_banned",)); assert b.sent == [] and c["gate"] == 1                                  # ممنوعه مسدود
b, c = scenario((None, True), gate_result=("low_importance",)); assert b.sent == [] and c["gate"] == 1                           # کم‌اهمیت مسدود
b, c = scenario((None, True), gate_result=(None,));       assert len(b.sent) == 1 and c == {"gate": 1, "combined": 0}                # پیامِ خوب می‌رود (دروازه یک‌بار)
# ---- ۲) مسیر ادغام‌شده (decided=False): دروازه «دوباره» صدا زده نمی‌شود (یک تماس AI به‌ازای پیام، نه دو تا)
for comb in ((None, True), ("ai_ad", True), (None, False)):
    b, c = scenario((None, False), combined=comb)
    assert c == {"gate": 0, "combined": 1}, (comb, c)
b, c = scenario((None, False), combined=("ai_ad", True)); assert b.sent == []                                                       # نتیجه‌ی ادغام‌شده محترم است
b, c = scenario((None, False), combined=(None, True));    assert len(b.sent) == 1
# ---- ۳) رد/تصمیم قبلی دست‌نخورده: اگر معنایی «تکراری قطعی» گفت، دروازه نمی‌آید و پیام رد می‌شود
b, c = scenario(("duplicate", True), gate_result=(None,))
assert b.sent == [] and c["combined"] == 0, (b.sent, c)

(poll.AIC, an_, st_, gi_, poll.apply_semantic, poll.apply_gate, poll.apply_analyst_and_gate, settings.MAX_PER_HOUR, settings.MIN_IMPORTANCE, out_) = _S
for d, v in ((poll.ANALYST, an_), (poll.STATS, st_), (poll.GATE_IMP, gi_), (poll.OUTAGE, out_)): d.clear(); d.update(v)
print("gate decided-path tests ok")
