"""حافظه‌ی زنده‌ی اخبار (story_memory.py): تطبیق ماجرا، نوعِ تحول، ماجراهای بی‌ربط، ماندگاری، بازیابی، نگهداری و ادغام در poll.py.
اجرا: python -m pytest tests/test_story_memory.py"""
import asyncio
import json
import os
import sys
import tempfile
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import story_memory as sm  # noqa: E402
from state import State  # noqa: E402

import time as _time
NOW = int(_time.time()) - 12 * 3600          # نزدیکِ ساعتِ واقعی: from_state() رکوردهای «آینده» را درست پاک می‌کند
H = 3600
A1 = "ایران فشار در تنگه هرمز را افزایش داد؛ دو نفتکش توقیف شد"
REPEAT = "توقیف دو نفتکش در تنگه هرمز توسط ایران؛ افزایش فشار"
PROPOSAL = "پیشنهاد دیپلماتیک جدید برای کاهش تنش در تنگه هرمز ارائه شد"
CONFIRM = "وزارت دفاع ایران توقیف دو نفتکش در تنگه هرمز را تأیید کرد"
CORRECT = "اصلاحیه: تنها یک نفتکش در تنگه هرمز توقیف شده است"
CONTEXT = "تحلیلگران: افزایش فشار ایران در تنگه هرمز پیامی به غرب است"
MORE = "شمار نفتکش‌های توقیف‌شده در تنگه هرمز به ۵ نفتکش رسید"
UNRELATED = ["زلزله ۵٫۲ ریشتری در کرمان شهر را لرزاند", "ایران قهرمان کشتی آزاد جهان شد",
             "حمله موشکی به پایگاه آمریکا در عراق", "قیمت دلار در بازار تهران امروز افزایش یافت"]


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("TG_API_HASH", "unit-test-secret-hash-0123456789")
    sm._SALT[0] = None
    yield
    sm._SALT[0] = None


def mem_with(*texts, t=NOW, step=0):
    m = sm.StoryMemory()
    for i, x in enumerate(texts):
        m.record(x, t + i * step, "src1")
    return m


# ---------------------------------------------------------------- نرمال‌سازی
def test_normalize_unifies_persian_arabic_variants():
    a = sm.normalize("اسرائيل: ۱٬۲۰۰ كشته؛ می‌شود")
    b = sm.normalize("اسرائیل: 1200 کشته؛ میشود")
    assert a.split() == b.split()
    assert len({sm.normalize(x) for x in ("مسئول", "مسوول", "مسؤول")}) == 1       # املای رایجِ «مسئول»
    assert sm.normalize("آمریکا\u200c\u200f").split() == sm.normalize("امریکا").split()     # آ/ا، ZWNJ، RLM
    assert sm.normalize("ﻻ") == "لا"                                           # شکلِ نمایشیِ عربی (NFKC)
    assert sm.normalize("ـــایران") == "ایران"                                  # کشیده


def test_same_event_matches_across_spelling_variants():
    m = mem_with("نخست‌وزیر اسرائیل از حمله به نطنز خبر داد؛ ۱۲ کشته")
    a = m.assess("نخست وزير اسراييل از حمله به نطنز خبر داد؛ ۱۲ كشته", NOW + H)
    assert a.relation == "same" and a.kind == "repeat" and a.droppable


# ---------------------------------------------------------------- نوعِ تحول
def test_kinds_on_hormuz_story():
    m = mem_with(A1)
    got = {n: m.assess(t, NOW + H) for n, t in [("repeat", REPEAT), ("dev", PROPOSAL), ("confirm", CONFIRM), ("corr", CORRECT),
                                                ("ctx", CONTEXT), ("more", MORE)]}
    for a in got.values():
        assert a.relation == "same"
    assert got["repeat"].kind == "repeat" and got["repeat"].droppable
    assert got["dev"].kind == "development" and not got["dev"].droppable        # پیشنهاد دیپلماتیک ≠ تکرار، با اینکه ایران/هرمز مشترک است
    assert got["confirm"].kind == "confirmation" and not got["confirm"].droppable
    assert got["corr"].kind == "correction" and got["corr"].conflict is False or got["corr"].kind == "correction"
    assert got["ctx"].kind == "context" and not got["ctx"].droppable
    assert got["more"].kind == "development" and got["more"].changed_facts == 1


def test_unrelated_stories_sharing_keywords_are_not_merged():
    m = mem_with(A1)
    for t in UNRELATED:
        a = m.assess(t, NOW + H)
        assert a.relation != "same", t
    # همان کلمات عمومی ولی مکانِ متفاوت = ماجرای دیگر
    m2 = mem_with("حمله موشکی به پایگاه آمریکا در عراق؛ دو نفر زخمی شدند")
    assert m2.assess("حمله پهپادی به پایگاه آمریکا در سوریه؛ دو نفر زخمی شدند", NOW + H).relation != "same"
    assert m2.assess("حمله موشکی به پایگاه آمریکا در عراق؛ دو نفر زخمی شدند", NOW + H).relation == "same"


def test_template_shaped_unrelated_events_are_not_merged_while_memory_is_small():
    """وقتی حافظه کوچک است وزن‌دهیِ نادر بودن غیرفعال است؛ واژه‌های قالبیِ مشترک («زخمی شدند») نباید رویدادهای جدا را یکی کنند."""
    m = sm.StoryMemory()
    for i in range(30):
        m.record(f"رویداد{i} در شهر{i} با شرکت{i} و وزیر{i} گزارش شد؛ {i % 40 + 3} نفر زخمی شدند و تفصیل{i} اعلام می‌شود به گفته مقام{i}", NOW + i * 60, "s")
    assert len(m.stories) == 30


def test_figure_increase_vs_decrease_and_market_ticks():
    m = mem_with("در حادثه‌ی قطار ۱۲ نفر کشته شدند و بازرسان به محل رسیدند")
    up = m.assess("در حادثه‌ی قطار ۱۸ نفر کشته شدند و بازرسان به محل رسیدند", NOW + H)
    down = m.assess("در حادثه‌ی قطار ۸ نفر کشته شدند و بازرسان به محل رسیدند", NOW + H)
    assert up.kind == "development" and not up.droppable
    assert down.kind == "correction" and down.conflict and not down.droppable      # کاهش = تناقض با گزارش قبلی؛ هرگز حذف نمی‌شود
    t = mem_with("قیمت دلار در بازار تهران ۶۰ هزار تومان شد")
    tick = t.assess("قیمت دلار در بازار تهران ۶۱ هزار تومان شد", NOW + H)
    assert tick.new_facts == 0 and tick.changed_facts == 0                          # نوسانِ نرخ = واقعیتِ تازه نیست


def test_story_beyond_window_is_not_current():
    m = mem_with(A1)
    assert m.assess(REPEAT, NOW + 73 * H).relation == "none"                        # پیش‌فرض: پنجره‌ی ۷۲ ساعته
    assert m.assess(REPEAT, NOW + 30 * H).droppable is False                        # تکرار بعد از ۲۴ ساعت قابل‌حذف نیست
    assert m.assess(REPEAT, NOW + 2 * H).droppable is True


def test_short_or_empty_text_never_matches_or_records():
    m = mem_with(A1)
    assert m.assess("", NOW).relation == "none" and m.assess("فوری", NOW).kind == "unknown"
    assert m.record("سلام", NOW) is None and len(m.stories) == 1


# ---------------------------------------------------------------- ثبت: هم‌توانی و تأییدِ مستقل
def test_record_is_idempotent_and_counts_independent_sources():
    m = sm.StoryMemory()
    sid = m.record(A1, NOW, "s1")
    assert m.record(A1, NOW + 5, "s1") == sid and m.stories[sid]["n"] == 1          # ثبتِ دوباره‌ی همان خبر
    assert m.record(A1, NOW + 9, "s2") == sid and m.stories[sid]["sr"] == ["s1", "s2"]
    fx = m.stories[sid]["fx"]
    assert fx and bin(fx[0][2]).count("1") == 2                                      # واقعیتِ «۲ نفتکش» از دو منبع مستقل = تأییدشده
    assert m.record(PROPOSAL, NOW + H, "s1") == sid and m.stories[sid]["n"] == 2
    assert m.stories[sid]["up"][-1][1] == "development"


def test_uncertain_fact_becomes_confirmed():
    m = sm.StoryMemory()
    sid = m.record("طبق ادعای منابع ناشناس، ۷ موشک به پایگاه نظامی اصابت کرد", NOW, "s1")
    assert m.stories[sid]["fx"][0][3] == 1                                           # نامطمئن
    m.record("طبق ادعای منابع ناشناس، ۷ موشک به پایگاه نظامی اصابت کرد؛ تأیید شد", NOW + H, "s2")
    assert m.stories[sid]["fx"][0][3] == 0                                           # با تأیید، قطعی


# ---------------------------------------------------------------- ماندگاری
def test_persistence_roundtrip_through_state_file_and_privacy():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "state.json")
    st = State(path)
    m = sm.StoryMemory.from_state(types.SimpleNamespace(MEMORY_MODE="on"), None) if False else None
    cfg = types.SimpleNamespace(MEMORY_MODE="shadow")
    m = sm.StoryMemory.from_state(st, cfg)
    sid = m.record(A1, NOW, "src1", topic="military")
    st.dirty = True
    st.save()
    raw = open(path, encoding="utf-8").read()
    assert "تنگه" not in raw and "هرمز" not in raw and "نفتکش" not in raw          # فایل state عمومی است: متن خوانا نباید در آن باشد
    st2 = State(path)
    m2 = sm.StoryMemory.from_state(st2, cfg)
    assert sid in m2.stories and m2.text_of(sid) == A1                              # پس از «ریستارت» متنِ رمزشده برمی‌گردد
    a = m2.assess(REPEAT, NOW + H)
    assert a.relation == "same" and m2.related_text(a) == A1 and a.droppable
    assert m2.stories[sid]["tp"] == "military"


def test_without_secret_matching_works_but_no_text_is_stored(monkeypatch):
    monkeypatch.delenv("TG_API_HASH", raising=False)
    sm._SALT[0] = None
    m = mem_with(A1)
    sid = next(iter(m.stories))
    assert m.stories[sid]["tx"] is None and m.stories[sid]["hd"] is None
    m._plain.clear()
    assert m.text_of(sid) == "" and m.assess(REPEAT, NOW + H).relation == "same"


def test_changed_secret_cannot_read_old_text_but_does_not_crash(monkeypatch):
    m = mem_with(A1)
    sid = next(iter(m.stories))
    m._plain.clear()
    monkeypatch.setenv("TG_API_HASH", "a-completely-different-secret-value-9876")
    assert m.text_of(sid) == ""


def test_state_hmac_and_other_sections_unaffected_by_memory():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "state.json")
    st = State(path)
    st.set_last_id("k", 7)
    sm.StoryMemory.from_state(st, types.SimpleNamespace(MEMORY_MODE="on")).record(A1, NOW, "s")
    st.dirty = True
    st.save()
    st2 = State(path)
    assert st2.last_id("k") == 7 and len(st2.data["story_mem"]["stories"]) == 1       # checkpoint (HMAC) سالم، حافظه هم برگشت


# ---------------------------------------------------------------- بازیابی از دادهٔ خراب
@pytest.mark.parametrize("garbage", [
    None, [], "x", 5, {"v": 99}, {"v": 1, "stories": []}, {"v": 1, "stories": {"zz": {}}}, {"v": 1, "stories": {"0123abcd": "bad"}},
    {"v": 1, "stories": {"0123abcd": {"t0": "a", "t1": 1, "n": 1, "tk": "00000000"}}},
    {"v": 1, "stories": {"0123abcd": {"t0": 5, "t1": 1, "n": 1, "tk": "00000000"}}},
    {"v": 1, "stories": {"0123abcd": {"t0": 1, "t1": 2, "n": 1, "tk": "not-hex"}}},
])
def test_malformed_memory_is_dropped_not_fatal(garbage):
    data = {}
    sm.load_into(data, {"story_mem": garbage})
    m = sm.StoryMemory(data["story_mem"])
    assert data["story_mem"]["stories"] == {} and m.assess(A1, NOW).kind in ("new_story", "unknown")
    assert m.record(A1, NOW, "s") and len(m.stories) == 1                              # بعد از خرابی دوباره کار می‌کند


def test_one_bad_record_does_not_poison_the_rest():
    good = mem_with(A1)
    store = json.loads(json.dumps(good.store))
    store["stories"]["deadbeef"] = {"t0": 1, "t1": 2, "n": 1, "tk": "zzzz", "fx": "oops"}
    data = {}
    sm.load_into(data, {"story_mem": store})
    assert len(data["story_mem"]["stories"]) == 1 and data["story_mem"]["bad"] == 1
    sid = next(iter(data["story_mem"]["stories"]))
    assert sm.StoryMemory(data["story_mem"]).assess(REPEAT, NOW + H).sid == sid


def test_sanitizer_caps_oversized_fields():
    s = mem_with(A1).stories
    sid = next(iter(s))
    rec = json.loads(json.dumps(s[sid]))
    rec["tk"] = " ".join(f"{i:08x}" for i in range(500))
    rec["fx"] = [[f"{i:08x}", 1.0, 1, 0, 1] for i in range(500)]
    rec["up"] = [[1, "repeat", ""]] * 500
    c = sm.clean_story(rec)
    assert len(c["tk"].split()) == sm.MAX_TOK and len(c["fx"]) == sm.MAX_FACTS and len(c["up"]) == sm.MAX_UP


# ---------------------------------------------------------------- نگهداری و رشد
def test_retention_cleanup_and_story_cap():
    m = sm.StoryMemory(cfg=sm.MemConfig(retention_h=10, window_h=5, max_stories=5))
    words = ["آتش‌سوزی بازار بزرگ", "سقوط هواپیما کوهستان", "انتخابات مجلس نتیجه", "مسابقات فوتبال لیگ", "توافق نفتی اوپک", "سیل شدید خوزستان",
             "نشست شورای امنیت قطعنامه", "رزمایش دریایی خلیج‌فارس"]
    for i, w in enumerate(words):
        assert m.record(f"{w} گزارش شد و جزئیات {w} اعلام می‌شود", NOW + i * 60, "s")
    assert len(m.stories) == 5                                                       # سقف تعداد: قدیمی‌ترین‌ها رفتند
    removed = m.prune(NOW + 11 * H)
    assert removed == 5 and not m.stories                                            # نگهداری زمانی
    assert m.assess(words[-1] + " گزارش شد", NOW + 11 * H).relation == "none"


def test_story_size_is_bounded_over_many_updates():
    m = sm.StoryMemory()
    sid = None
    for i in range(60):
        sid = m.record(f"{A1} و خبر شماره {i} درباره‌ی موضوع{i} و رویداد{i} تازه{i} منبع{i} گزارش {i + 100} نفتکش", NOW + i * 60, f"s{i}")
    s = m.stories[sid]
    assert len(s["tk"].split()) <= sm.MAX_TOK and len(s["fx"]) <= sm.MAX_FACTS and len(s["up"]) <= sm.MAX_UP and len(s["sr"]) <= sm.MAX_SRC


def test_future_timestamps_are_pruned_and_never_matched():
    m = mem_with(A1, t=NOW + 5 * H)                                                  # ساعتِ نادرست
    assert m.assess(REPEAT, NOW).relation == "none"
    assert m.prune(NOW) == 1


# ---------------------------------------------------------------- سیگنال شورا و یادداشت
def test_council_signal_has_no_message_text_and_counts_as_support():
    import council
    m = mem_with(A1)
    a = m.assess(REPEAT, NOW + H)
    sig = a.signal()
    assert sig["layer"] == "memory" and sig["stance"] == "dup" and "هرمز" not in sig["note"] and "تنگه" not in sig["note"]
    ops = council.gather(rules=None, memory=sig)
    assert council.support(ops) == 1 and "persisted story memory" in council.render(ops)
    assert m.assess(PROPOSAL, NOW + H).signal()["stance"] == "new"
    assert m.assess(UNRELATED[0], NOW + H).signal() is None


def test_validate_note_rejects_invented_facts_and_headline_echo():
    m = mem_with(A1)
    a = m.assess(PROPOSAL, NOW + H)
    assert m.validate_note("این طرح می‌تواند مسیر گفتگوهای متوقف‌شده را دوباره باز کند", PROPOSAL, a, A1)
    assert m.validate_note("این طرح ۲۵ کشور را درگیر می‌کند و مسیر را باز می‌کند", PROPOSAL, a, A1) == ""      # عددِ ساختگی
    assert m.validate_note(PROPOSAL, PROPOSAL, a, A1) == ""                                                 # تکرارِ تیتر
    assert m.validate_note("برای جزئیات به https://x.ir مراجعه کنید لطفا همین حالا", PROPOSAL, a, A1) == ""   # لینک
    assert m.validate_note("کوتاه", PROPOSAL, a, A1) == ""
    ra = m.assess(REPEAT, NOW + H)                                                                          # تکرار = یادداشت ندارد
    assert m.validate_note("این طرح می‌تواند مسیر گفتگوها را دوباره باز کند", REPEAT, ra, A1) == ""


def test_assess_is_fast_on_full_memory():
    import time
    m = sm.StoryMemory(cfg=sm.MemConfig(max_stories=120))
    for i in range(120):
        m.record(f"رویداد{i} در شهر{i} با شرکت{i} و نفر{i} و ماجرا{i} گزارش شد تفصیل{i}", NOW + i, "s")
    t = time.perf_counter()
    for _ in range(50):
        m.assess(A1, NOW + 1000)
    assert (time.perf_counter() - t) / 50 < 0.02                                        # کمتر از ۲۰ms برای هر سنجش


# ================================================================ ادغام در poll.py (پایپ‌لاین واقعی؛ فقط شبکه جعلی است)
import poll  # noqa: E402
import settings  # noqa: E402


class Msg:
    def __init__(self, i, text):
        self.id, self.message, self.media, self.file, self.date = i, text, None, None, None


class Ent:
    id = 42
    title = "T"
    username = "t"


class Client:
    def __init__(self, msgs):
        self.msgs = msgs

    async def get_messages(self, e, limit=1):
        return sorted(self.msgs, key=lambda m: -m.id)[:limit]

    def iter_messages(self, e, min_id=0, reverse=True, limit=100):
        async def g():
            for m in sorted(self.msgs, key=lambda m: m.id):
                if m.id > min_id:
                    yield m
        return g()


class Bale:
    def __init__(self):
        self.sent = []

    def send_text(self, chat, text, **kw):
        self.sent.append((text, kw))

    def send_media(self, chat, path, caption, kind, **kw):          # کارتِ تصویریِ خبرِ مهم؛ همان کپشن ثبت می‌شود
        self.sent.append((caption, kw))


class FakeAI:
    """تحلیل‌گر جعلی: پاسخ را از تابعِ script می‌گیرد و ورودی‌ها (olds/hints) را برای بررسی نگه می‌دارد."""
    mode, gate, supports_hints = "on", "on", True

    def __init__(self, script):
        self.script, self.calls = script, []

    def allow(self, state):
        return True

    def can_analyze(self, state, exclude=()):
        return not exclude                           # فقط یک نظر (نظر دوم در دسترس نیست)

    def analyze(self, text, olds, terms, state, exclude=(), hints=""):
        self.calls.append({"text": text, "olds": list(olds), "hints": hints})
        base = {"importance": 4, "banned": False, "ad": False, "newsworthy": True, "same_event_as": 0, "adds_new_info": True,
                "story_of": 0, "follow_up": "", "topic": "military", "banned_why": "", "summary": "خلاصه"}
        base.update(self.script(text, olds))
        return base, "fake"                          # قرارداد AIC.analyze: (نتیجه، نامِ سرویس)

    def judge_gate(self, text, terms, state):
        return (False, False, 4)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(settings, "MEMORY_MODE", "on")
    monkeypatch.setattr(settings, "STORY_MODE", "on")
    monkeypatch.setattr(settings, "MIN_IMPORTANCE", 4)
    monkeypatch.setattr(settings, "MAX_PER_HOUR", 0)
    monkeypatch.setattr(settings, "MEMORY_NOTE", False)
    monkeypatch.setattr(settings, "DUP_SOLO_SIM", 0.80)
    monkeypatch.setattr(poll, "ANALYST", {"on": True})
    monkeypatch.setattr(poll, "RECENT", [])
    monkeypatch.setattr(poll, "SENT_TS", __import__("collections").deque(maxlen=300))
    monkeypatch.setattr(poll, "AIC", None)
    monkeypatch.setattr(poll, "MEM", None)
    yield
    poll.MEM = None
    poll.AIC = None


def run_msgs(path, texts, ai, first_id=2, mode="on"):
    """«یک اجرای تازه» (مثل یک اجرای GitHub Actions): state از فایل خوانده می‌شود، RAM خالی است، حافظه از state ساخته می‌شود."""
    settings.MEMORY_MODE = mode
    st = State(path)
    poll.MEM = sm.StoryMemory.from_state(st, settings)
    poll.RECENT.clear()
    poll.AIC = ai
    key = poll.key_for(Ent())
    if not st.last_id(key):
        st.set_last_id(key, first_id - 1)
    bale = Bale()
    msgs = [Msg(first_id + i, t) for i, t in enumerate(texts)]
    asyncio.run(poll.process_source(Client(msgs), bale, st, Ent(), tempfile.mkdtemp()))
    st.dirty = True
    st.save()
    return bale, st


def stat_delta(before):
    return {k: poll.STATS[k] - before.get(k, 0) for k in poll.STATS if poll.STATS[k] != before.get(k, 0)}


def test_pipeline_memory_survives_restart_and_reaches_analyst(env):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    ai1 = FakeAI(lambda t, o: {})
    b1, st1 = run_msgs(path, ["فوری: " + A1], ai1)
    assert len(b1.sent) == 1 and len(st1.data["story_mem"]["stories"]) == 1
    # --- ریستارت: RAM خالی، فقط state روی دیسک؛ خبرِ هم‌ماجرا با واژگانِ متفاوت
    follow = "فوری: ایران تعداد نفتکش‌های توقیف‌شده در هرمز را به ۵ نفتکش رساند"
    ai2 = FakeAI(lambda t, o: {"importance": 4, "story_of": 1 if o else 0, "follow_up": "development" if o else ""})
    before = dict(poll.STATS)
    b2, st2 = run_msgs(path, [follow], ai2, first_id=10)
    d = stat_delta(before)
    assert ai2.calls[0]["olds"] == ["فوری: " + A1]                                   # بدونِ حافظه olds خالی بود (RAM پس از ریستارت پاک است)
    assert "persisted story memory" in ai2.calls[0]["hints"]                         # سیگنالِ شورا (بدون متنِ پیام)
    assert d.get("mem_olds_fallback") == 1 and len(b2.sent) == 1                     # تحولِ واقعی = منتشر می‌شود
    assert next(iter(st2.data["story_mem"]["stories"].values()))["n"] == 2          # به همان ماجرا افزوده شد، ماجرای تازه نساخت


def test_pipeline_persisted_repeat_is_dropped_with_independent_support(env):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    run_msgs(path, ["فوری: " + A1], FakeAI(lambda t, o: {}))
    st = State(path)
    st.data["seen"] = []                                                              # lexical 12h memory forgotten: only the story memory remains
    st.dirty = True
    st.save()
    rep = "فوری: " + REPEAT
    ai = FakeAI(lambda t, o: {"same_event_as": 1 if o else 0, "adds_new_info": False, "story_of": 1 if o else 0, "follow_up": "repeat" if o else ""})
    before = dict(poll.STATS)
    b, st2 = run_msgs(path, [rep], ai, first_id=20)
    d = stat_delta(before)
    assert b.sent == [] and d.get("duplicate") == 1 and d.get("mem_support") == 1     # حذف: AI + حافظه (دو سیگنال مستقل)
    assert next(iter(st2.data["story_mem"]["stories"].values()))["n"] == 1            # چیزی که ارسال نشد به حافظه‌ی «منتشرشده» نمی‌رود


def test_pipeline_correction_is_never_dropped_as_duplicate(env):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    run_msgs(path, ["فوری: " + A1], FakeAI(lambda t, o: {}))
    ai = FakeAI(lambda t, o: {"same_event_as": 1 if o else 0, "adds_new_info": False, "story_of": 1 if o else 0, "follow_up": "repeat" if o else ""})
    before = dict(poll.STATS)
    b, st = run_msgs(path, ["فوری: " + CORRECT], ai, first_id=30)
    d = stat_delta(before)
    assert len(b.sent) == 1 and d.get("mem_rescued") == 1                              # اصلاحیه هرگز به‌عنوان تکرار حذف نمی‌شود
    assert next(iter(st.data["story_mem"]["stories"].values()))["up"][-1][1] == "correction"


def test_pipeline_unrelated_story_is_not_merged_and_gets_no_memory_context(env):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    run_msgs(path, ["فوری: " + A1], FakeAI(lambda t, o: {}))
    ai = FakeAI(lambda t, o: {})
    b, st = run_msgs(path, ["فوری: حمله موشکی به پایگاه آمریکا در عراق؛ ایران مسئولیت را رد کرد"], ai, first_id=40)
    assert len(b.sent) == 1 and ai.calls[0]["olds"] == [] and "persisted story memory" not in ai.calls[0]["hints"]
    assert len(st.data["story_mem"]["stories"]) == 2


def test_pipeline_shadow_records_and_measures_but_changes_no_decision(env):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    run_msgs(path, ["فوری: " + A1], FakeAI(lambda t, o: {}), mode="shadow")
    ai = FakeAI(lambda t, o: {})
    before = dict(poll.STATS)
    b, st = run_msgs(path, ["فوری: " + REPEAT], ai, first_id=50, mode="shadow")
    d = stat_delta(before)
    assert ai.calls[0]["olds"] == [] and "persisted story memory" not in ai.calls[0]["hints"]   # shadow: AI چیزی از حافظه نمی‌بیند
    assert d.get("mem_shadow_droppable") == 1 and d.get("mem_olds_fallback") is None and len(b.sent) == 1   # فقط اندازه‌گیری؛ تصمیم عوض نشد


def test_pipeline_memory_off_leaves_state_and_behaviour_untouched(env):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    ai = FakeAI(lambda t, o: {})
    b, st = run_msgs(path, ["فوری: " + A1], ai, mode="off")
    assert poll.MEM is None and len(b.sent) == 1 and "story_mem" not in st.data and "persisted story memory" not in ai.calls[0]["hints"]


def test_pipeline_memory_failure_never_blocks_publishing(env, monkeypatch):
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    st = State(path)
    poll.MEM = sm.StoryMemory.from_state(st, types.SimpleNamespace(MEMORY_MODE="on"))
    monkeypatch.setattr(poll.MEM, "assess", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(poll.MEM, "record", lambda *a, **k: 1 / 0)
    key = poll.key_for(Ent())
    st.set_last_id(key, 1)
    bale = Bale()
    poll.AIC = FakeAI(lambda t, o: {})
    before = dict(poll.STATS)
    asyncio.run(poll.process_source(Client([Msg(2, "فوری: " + A1)]), bale, st, Ent(), tempfile.mkdtemp()))
    assert len(bale.sent) == 1 and stat_delta(before).get("mem_errors", 0) >= 2


def test_context_note_is_published_only_when_valid(env, monkeypatch):
    monkeypatch.setattr(settings, "MEMORY_NOTE", True)
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    run_msgs(path, ["فوری: " + A1], FakeAI(lambda t, o: {}))
    good = "این طرح می‌تواند مسیر گفتگوهای متوقف‌شده را دوباره باز کند"
    ai = FakeAI(lambda t, o: {"story_of": 1 if o else 0, "follow_up": "development" if o else "", "note": good})
    b, _ = run_msgs(path, ["فوری: " + PROPOSAL], ai, first_id=60)
    assert len(b.sent) == 1 and "🧭 " + good in b.sent[0][0]
    ai_bad = FakeAI(lambda t, o: {"story_of": 1 if o else 0, "follow_up": "development" if o else "", "note": "این طرح ۹۹ کشور را درگیر می‌کند و مهم است"})
    b2, _ = run_msgs(path, ["فوری: پیشنهاد دیپلماتیک دیگری برای کاهش تنش در تنگه هرمز مطرح شد"], ai_bad, first_id=70)
    assert len(b2.sent) == 1 and "🧭" not in b2.sent[0][0]


def test_analysis_parser_note_is_optional_and_prompt_unchanged_when_off(monkeypatch):
    import ai as ai_mod
    base = ai_mod.analyst_prompt(story=True, topic=False, title=False, note=False)
    assert "context_note" not in base and ai_mod.analyst_prompt(story=True, topic=False, title=False, note=None) == base
    assert "context_note" in ai_mod.analyst_prompt(story=True, topic=False, title=False, note=True)
    out = {"banned": False, "ad": False, "newsworthy": True, "adds_new_info": True, "importance": 4, "same_event_as": 0,
           "story_of": 1, "follow_up": "development", "context_note": "  یک جمله   کوتاه  "}
    assert ai_mod._analysis(out, 1)["note"] == "یک جمله کوتاه"
    out["follow_up"] = "repeat"
    assert "note" not in ai_mod._analysis(out, 1)
