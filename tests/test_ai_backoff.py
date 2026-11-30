import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ai as A
from state import State

# ---- تجزیه‌ی زمان‌ها (قالب‌های Groq / Gemini / Retry-After)
for text, want in (("2m52.8s", 172.8), ("1ms", 0.001), ("23s", 23.0), ("23.5s", 23.5), ("120", 120.0), ("1h2m3s", 3723.0), (" 7 s", 7.0)):
    got = A._dur(text); assert got is not None and abs(got - want) < 1e-6, (text, got)
for bad in (None, "", "soon", "12x", "s", "1 2 3 days"): assert A._dur(bad) is None, bad


class Fake(A.Provider):
    name = "fake"
    min_interval = 0.0

    def __init__(self):
        super().__init__("k"); self.ok = True; self.script = []; self.model = "m"
    def _generate(self, text):
        status, data = self.script.pop(0)
        self._note(data)
        return status, (data.get("_out") if status == 200 else None)


def remaining(p): return p._blocked_until - time.monotonic()
st = State(tempfile.mkdtemp() + "/s.json")
GOOD = {"_out": {"banned": False, "ad": False, "importance": 4, "same_event_as": None, "adds_new_info": False}}

# ---- _note: Retry-After و retryDelay (Gemini) → یادداشت؛ بدون راهنما → None
p = Fake(); p._note({"_rl": {"retry-after": "20"}}); assert p._retry_hint == 20.0
p._note({"error": {"details": [{"@type": "x.RetryInfo", "retryDelay": "23s"}]}}); assert p._retry_hint == 23.0
p._note({"_rl": {"x-ratelimit-reset-requests": "2m52.8s"}}); assert p._retry_hint is None       # هدرهای reset در پاسخ موفق هم هست؛ مبنا نیست

# ---- هر سه مسیر: ۴۲۹ با راهنما → قفل کوتاه (نه ۶۰۰ ثانیه)؛ ready() فوراً False و بعد از زمان اعلام‌شده True
calls = {"judge": lambda p: p.judge("n", ["o"], st), "analyze": lambda p: p.analyze("t", ["o"], [], st), "gate": lambda p: p.gate("t", [], st)}
for name, call in calls.items():
    p = Fake(); assert p.ready(st)
    p.script = [(429, {"_rl": {"retry-after": "20"}})]
    call(p)
    assert 20 < remaining(p) <= 22, (name, remaining(p))                       # ۲۰ + ۱ ثانیه
    assert not p.ready(st), name
    p._blocked_until = time.monotonic() - 0.01; p._last = 0.0
    assert p.ready(st), name                                                  # بعد از انقضا دوباره آماده

# ---- بدون راهنما: ۳۰ ثانیه؛ ۴۲۹ پشت‌سرهم دو برابر؛ سقف ۶۰۰؛ موفقیت صفر می‌کند
p = Fake(); p.ready(st)
seen = []
for _ in range(7):
    p.script = [(429, {})]; p.gate("t", [], st); seen.append(round(remaining(p)))
assert seen[:3] == [30, 60, 120] and max(seen) == 600 and seen[-1] == 600, seen
p.script = [(200, GOOD)]; assert p.gate("t", [], st) == (False, False, 4); assert p._strikes == 0
p.script = [(429, {})]; p.gate("t", [], st); assert round(remaining(p)) == 30     # دوباره از ۳۰ شروع

# ---- خطای غیر ۴۲۹ (۵۰۰/خطای شبکه) قفل نمی‌کند
p = Fake(); p.ready(st); p.script = [(500, {})]; p.gate("t", [], st); assert remaining(p) <= 0 and p._strikes == 0
print("ai backoff tests ok")
