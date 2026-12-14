import os, sys, time, asyncio, tempfile, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "x"
import council, poll, settings, ai as A, semantic
from dedupe import signature
from state import State

def R(imp=4, banned=False, ad=False, news=True, same=0, new=True, story=0, fu=""):
    return {"importance": imp, "banned": banned, "ad": ad, "newsworthy": news, "same_event_as": same, "adds_new_info": new, "story_of": story, "follow_up": fu, "summary": "s", "banned_why": ""}
V = poll._member_verdict

# ---------------- council.table: رأی‌گیری
dup, ok = R(same=1, new=False), R()
t = council.table([("a", dup), ("b", dup), ("c", ok)], V);  assert t["verdict"] == "duplicate" and t["n"] == 3 and not t["split"]      # ۲ از ۳
t = council.table([("a", dup), ("b", ok), ("c", ok)], V);   assert t["verdict"] is None and t["split"]                                # ۱ از ۳: ارسال
t = council.table([("a", dup), ("b", ok)], V);              assert t["verdict"] is None and t["split"]                                # ۱ از ۲: تساوی ⇒ ارسال
t = council.table([("a", dup), ("b", dup)], V);             assert t["verdict"] == "duplicate"                                         # ۲ از ۲
t = council.table([("a", ok), ("b", ok), ("c", ok)], V);    assert t["verdict"] is None and not t["split"]
t = council.table([("a", R(ad=True)), ("b", R(ad=True)), ("c", R(ad=True)), ("d", ok), ("e", ok)], V); assert t["verdict"] == "ai_ad"   # ۳ از ۵
t = council.table([("a", R(imp=1)), ("b", R(imp=1)), ("c", R(imp=5))], V)                                                          # کم‌اهمیت با اکثریت
assert t["verdict"] == "low_importance" and t["res"]["importance"] == 1
t = council.table([("a", R(imp=1)), ("b", R(imp=5)), ("c", R(imp=5)), ("d", R(imp=1))], V)                                         # تساوی: اهمیت میانه‌ی بالا ⇒ ارسال
assert t["verdict"] is None and t["res"]["importance"] == 5
t = council.table([("a", R(news=False)), ("b", R(news=False)), ("c", ok)], V); assert t["verdict"] == "not_newsworthy"
# ادامه‌ی ماجرا و تکراری یک دسته‌اند
fu = R(story=1, fu="repeat")
settings.STORY_MODE = "on"
t = council.table([("a", dup), ("b", fu), ("c", fu), ("d", ok)], V); assert t["verdict"] == "story_followup", t["votes"]
t = council.table([("a", dup), ("b", dup), ("c", fu), ("d", ok), ("e", ok)], V); assert t["verdict"] == "duplicate"
settings.STORY_MODE = "off"

# ---------------- AI: اعضا، تنوع بین خانواده‌ها، هم‌زمانی
class P:
    def __init__(s, name, fam=None, delay=0.0, res=None, ready=True, budget=None):
        s.name, s.family, s.delay, s.res, s._ready, s.budget, s.calls = name, fam or name, delay, res, ready, budget, 0
    def ready(s, state): return s._ready
    def analyze(s, text, olds, terms, state, hints=""):
        s.calls += 1; time.sleep(s.delay); return s.res
st = State(tempfile.mkdtemp() + "/s.json")
ai = A.AI.__new__(A.AI); ai.mode, ai.gate, ai.stats, ai._rr, ai.failed = "on", "on", {}, 0, []
bud = A._NvBudget(38)
nv = [P(f"nvidia_{i}", "nvidia", budget=bud) for i in range(6)]
ai.providers = nv + [P("groq"), P("gemini"), P("cerebras")]
m = ai.table_members(st, 5)
fams = [getattr(p, "family") for p in m]
assert len(m) == 5 and len(set(fams)) == 4 and fams.count("nvidia") == 2, fams            # هر خانواده یک جا، بعد دور دوم
assert len(ai.table_members(st, 0)) == 9                                                    # «همه»
for i in range(36): bud.win.append(time.monotonic())                                        # فقط ۲ درخواست از بودجه‌ی NVIDIA مانده
assert sum(1 for p in ai.table_members(st, 0) if p.family == "nvidia") == 2
bud.win.clear()

# هم‌زمان: ۴ عضو هرکدام ۰٫۵ ثانیه ⇒ کل زمان ≈ ۰٫۵ نه ۲
ai.providers = [P(f"m{i}", delay=0.5, res=R()) for i in range(4)]
t0 = time.monotonic(); out = ai.analyze_table("t", [], [], st); dt = time.monotonic() - t0
assert len(out) == 4 and dt < 1.5, (len(out), dt)
# عضو کند: از timeout بیشتر معطل نمی‌کند؛ عضوِ خراب (None) کنار می‌رود
ai.providers = [P("fast", res=R()), P("slow", delay=3.0, res=R()), P("bad", res=None), P("fast2", res=R())]
t0 = time.monotonic(); out = ai.analyze_table("t", [], [], st, timeout=0.6); dt = time.monotonic() - t0
assert sorted(n for n, _ in out) == ["fast", "fast2"] and dt < 1.5, (out, dt)
assert ai.stats.get("bad_error") == 1 and ai.stats.get("slow_error") == 1

# ---------------- جریان کامل پیام
class FakeAI:
    supports_hints = True; supports_table = True; mode = gate = "on"
    def __init__(s, results, ready_n=None): s.results, s.calls, s.gate_calls, s.single = results, [], 0, []; s.ready_n = len(results) if ready_n is None else ready_n
    def allow(s, state): return True
    def can_analyze(s, state, exclude=()): return True
    def table_ready(s, state, size=0, need=2): return s.ready_n >= need
    def analyze_table(s, text, olds, terms, state, hints="", size=0, timeout=40.0, grace=5.0): s.calls.append((size, bool(hints))); return list(s.results)
    def analyze(s, text, olds, terms, state, exclude=(), hints=""): s.single.append(tuple(exclude)); return (R(same=1, new=False), "single1" if not exclude else "single2")
    def judge_gate(s, text, terms, state): s.gate_calls += 1; return (False, False, 4)
def run(ai_obj, reason=None):
    poll.AIC = ai_obj; poll.ANALYST["on"] = True
    poll.SEM.update({"olds": ["قبلی"], "c": 0.5, "rules": reason, "cal": semantic.Calibrator()})
    for k in list(poll.STATS):
        if k.startswith(("table_", "analyst_")): poll.STATS[k] = 0
    s2 = State(tempfile.mkdtemp() + "/s.json")
    return asyncio.run(poll.apply_analyst_and_gate("متن", signature("متن"), s2, ["قبلی"]))
settings.ROUNDTABLE, settings.ROUNDTABLE_SIZE, settings.ROUNDTABLE_MIN = True, 5, 2

f = FakeAI([("a", dup), ("b", dup), ("c", ok), ("d", dup), ("e", ok)])
assert run(f) == ("duplicate", True)                      # ۳ از ۵
assert f.calls == [(5, True)] and f.single == [] and f.gate_calls == 0     # نظر دوم و دروازه‌ی جدا لازم نشد؛ سیگنال‌های شورا همراه بود
assert poll.STATS["table_runs"] == 1 and poll.STATS["table_members"] == 5 and poll.STATS["analyst_veto_confirmed"] == 1

f = FakeAI([("a", dup), ("b", ok), ("c", ok)])
assert run(f) == (None, True) and poll.STATS["table_split"] == 1 and f.gate_calls == 0              # اختلاف نظر ⇒ ارسال

f = FakeAI([("a", R(ad=True)), ("b", R(ad=True)), ("c", ok)])
assert run(f) == ("ai_ad", True)

# فقط یک پاسخ: همان نظر اول، مسیر قدیمی با نظر دوم از مدل دیگر
f = FakeAI([("only", dup)], ready_n=1)
r = run(f); assert f.single == [("only",)] and poll.STATS["table_fallback"] == 1, (f.single, r)
# هیچ پاسخی: تک‌مدل قدیمی
f = FakeAI([], ready_n=1); run(f); assert f.single and f.single[0] == () and f.gate_calls == 1       # دروازه چون میز ممکن نبود
# خاموش
settings.ROUNDTABLE = False
f = FakeAI([("a", dup), ("b", dup)]); run(f); assert f.calls == [] and f.single
settings.ROUNDTABLE = True
print("test_roundtable OK")
