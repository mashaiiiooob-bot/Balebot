import asyncio, math, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import ai as A, poll, settings, semantic
from dedupe import signature, compare as dcompare, context as dctx
from state import State

# ---------------------------------------------------------------- ai._analysis: فیلدهای ماجرا اختیاری و سخت‌گیرانه‌اند
base = {"summary": "s", "importance": 4, "banned": False, "ad": False, "newsworthy": True, "same_event_as": 0, "adds_new_info": False}
r = A._analysis(dict(base), 3); assert r["story_of"] == 0 and r["follow_up"] == ""                    # پاسخ قدیمی (بدون فیلد) هنوز معتبر
r = A._analysis({**base, "story_of": 2, "follow_up": "repeat"}, 3); assert (r["story_of"], r["follow_up"]) == (2, "repeat")
r = A._analysis({**base, "story_of": 2, "follow_up": "development"}, 3); assert r["follow_up"] == "development"
r = A._analysis({**base, "story_of": 2, "follow_up": "chitchat"}, 3); assert r["story_of"] == 2 and r["follow_up"] == ""     # برچسب نامعتبر = بدون برچسب
r = A._analysis({**base, "story_of": 9, "follow_up": "repeat"}, 3); assert r["story_of"] == 0 and r["follow_up"] == ""       # خارج از بازه
r = A._analysis({**base, "story_of": True, "follow_up": "repeat"}, 3); assert r["story_of"] == 0                              # bool عدد نیست
r = A._analysis({**base, "story_of": 0, "follow_up": "repeat"}, 3); assert r["follow_up"] == ""                              # بدون ماجرا = بدون نوع
assert A._analysis({**base, "importance": 9, "story_of": 1, "follow_up": "repeat"}, 3) is None                              # فیلدهای قدیمی هنوز سخت‌گیرند
t = A.analyst_prompt(True).format(terms="x"); assert "story_of" in t and "follow_up" in t and "STRICT" in t and t.count("Reply with JSON only") == 1
assert A.analyst_prompt(False) == A.ANALYST_PROMPT and "story_of" not in A.ANALYST_PROMPT and "follow_up" not in A.ANALYST_PROMPT   # off: پرامپت دقیقاً مثل قبل
A.ANALYST_PROMPT.format(terms="x")                                                                                              # آکولادها سالم
for mode, want in (("", False), ("off", False), ("OFF", False), ("shadow", True), ("on", True), (" On ", True), ("bogus", False)):
    os.environ["STORY_MODE"] = mode; assert ("story_of" in A.analyst_prompt()) is want, mode                                    # انتخاب از محیط
os.environ.pop("STORY_MODE", None)

# ---------------------------------------------------------------- Memory.linked: ماجرای زنجیره‌ای، veto مکان، پنجره، سقف
def unit(*v):
    n = math.sqrt(sum(x * x for x in v)); return [x / n for x in v]
VA, VB, VC = unit(1, 0, 0), unit(0.9, 0.43589, 0), unit(0.62, 0.78, 0)          # A~B≈0.9، B~C≈0.9، A~C≈0.62 (زنجیره)
assert abs(semantic.cosine(VA, VB) - 0.9) < 0.01 and abs(semantic.cosine(VB, VC) - 0.9) < 0.02 and semantic.cosine(VA, VC) < 0.7
ctx = ({}, 0)
def mem_with(items):
    m = semantic.Memory()
    for vec, text, age in items: m.add(vec, text, signature(text), now=time.time() - age)
    return m
now = time.time(); WIN = 6 * 3600
tA, tB = "زلزله لس آنجلس ۵ ریشتر", "زلزله لس آنجلس ۵.۲ ریشتر آتش‌سوزی"
m = mem_with([(VA, tA, 600), (VB, tB, 300)])
sC = signature("لس آنجلس زلزله خسارت آتش")
got = m.linked(VC, sC, now, dcompare, ctx, 0.82, WIN); assert len(got) == 2, len(got)                    # ب مستقیم، الف با یک پله‌ی زنجیره‌ای
assert len(m.linked(VC, sC, now, dcompare, ctx, 0.82, WIN, hops=1)) == 1                                    # فقط همسایه‌ی مستقیم
assert len(m.linked(unit(0, 0, 1), sC, now, dcompare, ctx, 0.82, WIN)) == 0                                 # نامرتبط
assert len(mem_with([(VA, tA, 7 * 3600), (VB, tB, 300)]).linked(VC, sC, now, dcompare, ctx, 0.82, WIN)) == 1  # بیرون از پنجره‌ی ۶ ساعت
mp = mem_with([(VB, "انفجار در اصفهان ۲ کشته", 300)])
assert len(mp.linked(VC, signature("انفجار در تبریز ۲ کشته"), now, dcompare, ctx, 0.82, WIN)) == 0           # قفل مکان: واقعه‌ی دیگر
big = mem_with([(VB, f"خبر {i}", 100 + i) for i in range(30)])
assert len(big.linked(VC, sC, now, dcompare, ctx, 0.82, WIN, cap=12)) == 12                                 # سقف اندازه (جلوگیری از رانش)

# ---------------------------------------------------------------- story_followup و veto_confirmed
mk = lambda of, fu, imp=4: {"story_of": of, "follow_up": fu, "importance": imp, "banned": False, "ad": False, "same_event_as": 0, "adds_new_info": True}
assert poll.story_followup(mk(1, "repeat")) and poll.story_followup(mk(2, "commentary"))
assert not poll.story_followup(mk(1, "development")) and not poll.story_followup(mk(0, "")) and not poll.story_followup(mk(1, "repeat", 5))   # تحول و اهمیت ۵ همیشه می‌رود
assert not poll.story_followup({"importance": 3})                                                             # پاسخ بدون فیلد ماجرا
assert poll.veto_confirmed("story_followup", None) is False                                                   # بدون نظر دوم حذف نمی‌شود
assert poll.veto_confirmed("story_followup", mk(1, "commentary")) is True
assert poll.veto_confirmed("story_followup", mk(1, "development")) is False and poll.veto_confirmed("story_followup", mk(0, "")) is False
assert poll.veto_confirmed("ai_ad", None) is True and poll.veto_confirmed("duplicate", None) is False        # رفتار قبلی دست‌نخورده

# ---------------------------------------------------------------- apply_analyst: on / shadow / off و نظر دوم
SAVED = (poll.AIC, dict(poll.ANALYST), dict(poll.SEM), dict(poll.STATS), dict(poll.GATE_IMP), dict(poll.STORY_META), poll.BRAIN, poll.apply_semantic,
         settings.STORY_MODE, settings.STORY_UNCHECKED_MIN, poll.RECENT[:], list(poll.SENT_TS), settings.MAX_PER_HOUR)
class FakeAIC:
    mode = "on"; gate = "on"
    def __init__(s, first, second="none"): s.first, s.second, s.calls = first, second, []
    def can_analyze(s, state, exclude=()): return True if not exclude else s.second != "none"
    def analyze(s, text, olds, terms, state, exclude=()):
        s.calls.append(bool(exclude)); return ((s.first, "p1") if not exclude else (s.second, "p2"))
def an(first, second="none", mode="on", c=0.9):
    settings.STORY_MODE = mode; poll.ANALYST["on"] = True; poll.AIC = FakeAIC(first, second)
    poll.SEM["olds"] = ["old one", "old two"]; poll.SEM["c"] = c; poll.STORY_META.update(n=0, fu="", of=0)
    for k in ("story_followup", "story_followup_shadow", "analyst_veto_confirmed", "analyst_veto_overruled"): poll.STATS[k] = 0
    st = State(tempfile.mkdtemp() + "/s.json")
    return asyncio.run(poll.apply_analyst(None, signature("متن"), "متن", st))
assert an(mk(1, "repeat"), mk(1, "commentary")) == ("story_followup", True) and poll.STATS["analyst_veto_confirmed"] == 1   # دو سرویس موافق: حذف
assert poll.STORY_META["of"] == 1 and poll.STORY_META["fu"] == "repeat"
assert an(mk(1, "repeat"), mk(1, "development")) == (None, True) and poll.STATS["analyst_veto_overruled"] == 1             # نظر دوم مخالف: ارسال
assert an(mk(1, "repeat"), "none", c=0.5) == (None, True)                                                                         # نظر دوم نیست: ارسال
assert an(mk(1, "repeat"), "none", c=0.9) == ("story_followup", True)                                                      # نظر دوم نیست ولی embedding هم تأیید می‌کند: حذف
assert an(mk(1, "repeat", 5), mk(1, "repeat", 5)) == (None, True)                                                          # اهمیت ۵: ارسال
assert an(mk(1, "development"), mk(1, "development")) == (None, True)                                                      # تحولِ تازه: ارسال
assert an(mk(0, ""), mk(0, "")) == (None, True)                                                                            # ماجرای جدید: ارسال
assert an(mk(1, "repeat"), mk(1, "repeat"), mode="shadow") == (None, True) and poll.STATS["story_followup_shadow"] == 1     # shadow: فقط می‌شمارد
assert an(mk(1, "repeat"), mk(1, "repeat"), mode="off") == (None, True) and poll.STATS["story_followup_shadow"] == 0        # off: بی‌اثر
d = mk(1, "repeat"); d["same_event_as"] = 1; d["adds_new_info"] = False                                                    # تکراری قطعی همچنان duplicate (قبل از ماجرا)
assert an(d, d)[0] == "duplicate"

# ---------------------------------------------------------------- اندازه‌ی ماجرا در apply_semantic (RAM + DB، بدون شمارش دوباره)
class FakeEmb:
    provider, model = "cloudflare", "m1"
    def __init__(s, v): s.v = v
    def embed(s, texts): return [s.v for _ in texts]
class FakeBrain:
    enabled = True; live = False; warm = False; mode = "shadow"
    def __init__(s, res): s.res = res
    def match(s, *a): return s.res
def sem_n(mem, brain, mode="shadow"):
    settings.STORY_MODE = mode; poll.ANALYST["on"] = False; poll.AIC = None
    poll.SEM.update({"mode": "on", "emb": FakeEmb(VC), "mem": mem, "cal": semantic.Calibrator(), "olds": [], "c": None})
    poll.BRAIN = brain; poll.STORY_META.update(n=0, fu="", of=0); poll.STATS["brain_errors"] = 0
    asyncio.run(poll.apply_semantic(None, sC, "لس آنجلس زلزله خسارت آتش", State(tempfile.mkdtemp() + "/s.json")))
    return poll.STORY_META["n"]
ent = lambda text, age, old=False: {"text": text, "t": time.time() - age, "sig": signature(text), "id": 7, "db": True, "old": old}
assert sem_n(mem_with([(VA, tA, 600), (VB, tB, 300)]), poll.BRAIN.__class__.__mro__[0] and FakeBrain(None)) == 2          # فقط RAM (DB خطا=None)
assert sem_n(mem_with([(VA, tA, 600), (VB, tB, 300)]), FakeBrain([(0.9, ent("پست دیگر در دیتابیس", 900))])) == 3          # + یک هم‌ماجرا فقط در DB (بعد از ریستارت)
assert sem_n(mem_with([(VA, tA, 600), (VB, tB, 300)]), FakeBrain([(0.9, ent(tB, 300))])) == 2                              # همان متنِ RAM دوباره شمرده نمی‌شود
assert sem_n(mem_with([(VA, tA, 600), (VB, tB, 300)]), FakeBrain([(0.9, ent("خیلی قدیمی", 7 * 3600)), (0.5, ent("شباهت کم", 100))])) == 2   # بیرون پنجره/زیر آستانه
assert sem_n(mem_with([(VA, tA, 600), (VB, tB, 300)]), FakeBrain(None), mode="off") == 0                                   # STORY_MODE=off: محاسبه‌ای نیست

# ---------------------------------------------------------------- شبکه‌ی ایمنی بدون-AI در process_source، و نشتِ وضعیت بین پیام‌ها
class Msg:
    def __init__(s, i, t): s.id = i; s.message = t; s.media = None; s.file = None
class Ent: id = 55; title = "Chan"; username = "c"
class FakeClient:
    def __init__(s, m): s.m = m
    async def get_messages(s, e, limit=1): return sorted(s.m, key=lambda x: -x.id)[:limit]
    def iter_messages(s, e, min_id=0, reverse=True, limit=100):
        async def g():
            for x in sorted(s.m, key=lambda x: x.id):
                if x.id > min_id: yield x
        return g()
class FakeBale:
    def __init__(s): s.sent = []
    def send_text(s, c, t): s.sent.append(t)
def pipeline(mode, n_for, imp=None, mn=2, text="فوری: حادثه در اهواز ۳ مصدوم"):
    settings.STORY_MODE, settings.STORY_UNCHECKED_MIN, settings.MAX_PER_HOUR = mode, mn, 0
    poll.ANALYST["on"] = False; poll.AIC = None; poll.SENT_TS.clear()
    for k in ("story_unchecked", "story_unchecked_shadow", "sent"): poll.STATS[k] = 0
    async def fake_sem(reason, sig, t, state):
        poll.STORY_META["n"] = n_for(t); return reason, False
    async def fake_ai(t, sig, state, olds, prior=None):                       # دروازه/تحلیل‌گر امروز در apply_analyst_and_gate ادغام است (imp=None ⇒ AI در دسترس نبود)
        poll.GATE_IMP["v"] = imp; return None, imp is not None
    async def fake_gate(t, state):                                # مسیر جدا (فقط وقتی معنایی «قطعی» تصمیم بگیرد)؛ اینجا اجرا نمی‌شود چون fake_sem decided=False می‌دهد
        poll.GATE_IMP["v"] = imp; return None
    poll.apply_semantic, poll.apply_gate, poll.apply_analyst_and_gate = fake_sem, fake_gate, fake_ai
    b, st = FakeBale(), State(tempfile.mkdtemp() + "/s.json"); msgs = [Msg(1, "قدیمی")]; c = FakeClient(msgs)
    run = lambda: asyncio.run(poll.process_source(c, b, st, Ent(), tempfile.mkdtemp()))
    run(); msgs.append(Msg(2, text)); run()
    return b, poll.STATS["story_unchecked"], poll.STATS["story_unchecked_shadow"]
_gate, _aag = poll.apply_gate, poll.apply_analyst_and_gate
b, on_n, sh_n = pipeline("on", lambda t: 3);      assert b.sent == [] and on_n == 1                                      # ماجرای شلوغ + AI ناموجود: ارسال نمی‌شود
b, on_n, sh_n = pipeline("on", lambda t: 1);      assert len(b.sent) == 1 and on_n == 0                                  # ماجرا هنوز خلوت: ارسال
b, on_n, sh_n = pipeline("on", lambda t: 3, imp=4); assert len(b.sent) == 1 and on_n == 0                                # AI اهمیت داد (بررسی شده): ارسال
b, on_n, sh_n = pipeline("shadow", lambda t: 3);  assert len(b.sent) == 1 and on_n == 0 and sh_n == 1                    # shadow: ارسال می‌شود، فقط می‌شمارد
b, on_n, sh_n = pipeline("off", lambda t: 3);     assert len(b.sent) == 1 and on_n == 0 and sh_n == 0                    # off: رفتار قبلی
# نشت‌نکردن بین پیام‌ها: پیام ۲ «ماجرای شلوغ» است ولی پیام ۳ (بدون ماجرا) نباید آن را به ارث ببرد
settings.STORY_MODE, settings.STORY_UNCHECKED_MIN, settings.MAX_PER_HOUR = "on", 2, 0
async def sem_by_text(reason, sig, t, state):
    if "شلوغ" in t: poll.STORY_META["n"] = 5
    return reason, False
async def gate_none(t, state): poll.GATE_IMP["v"] = None; return None
async def ai_none(t, sig, state, olds, prior=None): poll.GATE_IMP["v"] = None; return None, False
poll.apply_semantic, poll.apply_gate, poll.apply_analyst_and_gate = sem_by_text, gate_none, ai_none
b, st = FakeBale(), State(tempfile.mkdtemp() + "/s.json"); msgs = [Msg(1, "قدیمی")]; c = FakeClient(msgs)
run = lambda: asyncio.run(poll.process_source(c, b, st, Ent(), tempfile.mkdtemp()))
run(); msgs.append(Msg(2, "فوری: حادثه شلوغ در شیراز ۴ مصدوم")); run(); msgs.append(Msg(3, "فوری: انفجار تازه در کرج ۲ کشته")); run()
assert len(b.sent) == 1 and "کرج" in b.sent[0], b.sent
poll.apply_gate, poll.apply_analyst_and_gate = _gate, _aag

# ---------------------------------------------------------------- brain_remember: متادیتای ماجرا فقط وقتی فعال است و فقط برای غیرِ زودهنگام
import admin_brain
class Rec(admin_brain.NullBrain):
    enabled = True
    def __init__(s): s.rows = []
    def remember(s, *a, **k): s.rows.append(a)
class M: id = 5
poll.BRAIN = rec = Rec(); poll.SEM.update({"vec": [0.1] * 4, "top": (0.9, 3), "emb": FakeEmb(VC)}); poll.GATE_IMP["v"] = 4
poll.STORY_META.update(n=3, fu="commentary", of=2); sg = signature("خبر")
settings.STORY_MODE = "shadow"; poll.brain_remember("k" * 16, M(), "خبر", sg, "sent", None)
assert rec.rows[-1][3]["story"] == {"n": 3, "fu": "commentary", "of": 2} and "story" not in sg                              # کپی؛ sig اصلی دست‌نخورده
poll.brain_remember("k" * 16, M(), "خبر", sg, "rejected", "ad"); assert "story" not in rec.rows[-1][3]                      # ردِ زودهنگام: متادیتای بازمانده‌ی پیام قبلی نمی‌چسبد
settings.STORY_MODE = "off"; poll.brain_remember("k" * 16, M(), "خبر", sg, "sent", None); assert "story" not in rec.rows[-1][3]

# ---------------------------------------------------------------- گزارش روزانه برچسب‌های فارسی دارد
assert "story_followup" in admin_brain._LABELS and "story_unchecked" in admin_brain._LABELS
assert "ادامه‌ی بی‌اطلاعاتِ همان ماجرا" in admin_brain.render_digest({"hours": 24, "cur": {"sent": 5, "story_followup": 9}, "prev": {}, "cap": {}, "peak": [], "mem": {}})

# ---------------------------------------------------------------- بازگردانی وضعیت سراسری (آلوده‌نشدن تست‌های دیگر)
(poll.AIC, an_, sem_, st_, gi_, sm_, poll.BRAIN, poll.apply_semantic, settings.STORY_MODE, settings.STORY_UNCHECKED_MIN, rc_, ts_, settings.MAX_PER_HOUR) = SAVED
for d, v in ((poll.ANALYST, an_), (poll.SEM, sem_), (poll.STATS, st_), (poll.GATE_IMP, gi_), (poll.STORY_META, sm_)): d.clear(); d.update(v)
poll.RECENT[:] = rc_; poll.SENT_TS.clear(); poll.SENT_TS.extend(ts_)
print("story tests ok")
