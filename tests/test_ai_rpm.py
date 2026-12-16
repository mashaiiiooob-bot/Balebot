import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "x"
import ai as A
import ask
from state import State

st = State(tempfile.mkdtemp() + "/s.json")


class Fake(A.Provider):
    name = "fake"
    min_interval = 5.0

    def __init__(self):
        super().__init__("k"); self.ok = True; self.model = "m"; self.base = "http://x"


def mk(name="fake", env=None):
    for k in [k for k in os.environ if k.startswith("AI_RPM_")]:
        del os.environ[k]
    if env:
        os.environ.update(env)
    p = Fake(); p.name = name
    p.rpm_cap = A._rpm_cap(name)
    return p


# ---- بدون AI_RPM: رفتار قبلی (فاصله‌ی ثابت) دست‌نخورده
p = mk()
assert p.rpm_cap is None and p.ready(st)
p._stamp()
assert not p.ready(st), "legacy spacing must still block a 2nd call within min_interval"
p._last -= 6
assert p.ready(st)

# ---- با AI_RPM: پنجره‌ی لغزان؛ انفجار تا سقف مجاز، بعد بسته، بعد از ۶۰ ثانیه باز
p = mk("fake", {"AI_RPM_FAKE": "3"})
assert p.rpm_cap == 3
for i in range(3):
    assert p.ready(st), i                      # فاصله‌ی ۵ ثانیه‌ای دیگر مانع نیست
    p._stamp()
assert p.used() == 3 and not p.ready(st)
with A._WIN_LOCK:
    w = p._window(); old = [t - 61 for t in w]; w.clear(); w.extend(old)
assert p.used() == 0 and p.ready(st)

# ---- مقدار نامعتبر = نادیده (رفتار قبلی)
for bad in ("abc", "0", "-5", ""):
    assert mk("fake", {"AI_RPM_FAKE": bad}).rpm_cap is None, bad

# ---- NVIDIA سقف per-model نمی‌گیرد
os.environ["AI_RPM_NVIDIA"] = "5"
assert A.Nvidia("k").rpm_cap is None
del os.environ["AI_RPM_NVIDIA"]

# ---- موازنه‌ی بار
a, b = mk("a", {"AI_RPM_A": "10", "AI_RPM_B": "10"}), None
b = Fake(); b.name = "b"; b.rpm_cap = 10
aic = A.AI.__new__(A.AI); aic.providers = [a, b]; aic._rr = 0
os.environ.pop("AI_BALANCE", None)
for _ in range(8): a._note_call()
assert aic._order() == [a, b], "balance off: fixed priority order"
os.environ["AI_BALANCE"] = "on"
assert aic._order() == [b, a], "a is at 80% >= 60% so it goes last"
os.environ["AI_BALANCE_AT"] = "0.9"
assert aic._order() == [a, b], "below custom threshold: priority order kept"
os.environ["AI_BALANCE_AT"] = "bad"
assert aic._order() == [b, a], "bad threshold falls back to 0.6"
for k in ("AI_BALANCE", "AI_BALANCE_AT"): os.environ.pop(k, None)

# ---- ask._reserve: همان پنجره‌ی مشترک؛ شمارش روزانه و ثبت در پنجره
p = mk("grp", {"AI_RPM_GRP": "2"})
p.limit = 1000
assert ask._reserve(p, st) is None and ask._reserve(p, st) is None
assert p.used() == 2 and p._last == 0.0, "group calls enter the window but do not touch legacy spacing"
assert ask._reserve(p, st), "third call in the minute must be refused"

# ---- ask._call: ۴۲۹ → قفل برای همه‌ی مسیرها (با Retry-After سرویس)
p = mk("cl")
orig = A._post
A._post = lambda url, body, headers=None, timeout=20: (429, {"_rl": {"retry-after": "10"}})
try:
    ok, msg = ask._call(p, "q")
finally:
    A._post = orig
assert not ok and "429" in msg
left = p._blocked_until - time.monotonic()
assert 10 < left <= 12, left
assert not p.ready(st)

print("ALL AI RPM OK")
