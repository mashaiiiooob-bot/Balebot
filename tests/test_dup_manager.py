"""تست‌های منطق تصمیم Duplicate Manager. اجرا: python -m pytest tests/test_dup_manager.py  یا  python tests/test_dup_manager.py"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dedupe  # noqa: E402
import dup_manager as dm  # noqa: E402


class FakeState:
    def __init__(self, texts=()):
        self.entries = []
        for t in texts:
            s = dedupe.signature(t)
            self.entries.append({**s, "t": 1000.0, "text": t})

    def recent_seen(self, now):
        return list(self.entries)


def run(mode, policy, old, new, legacy="duplicate", sem=None, **kw):
    mgr = dm.DupManager(mode, policy, clock=lambda: 1100.0)
    stats = {}
    out = mgr.review(legacy, dedupe.signature(new), new, FakeState([old]), "abc", types.SimpleNamespace(id=7), sem_top=sem, sem_hi=0.9, stats=stats, **kw)
    return out, mgr, stats


BASE = "قیمت بنزین از امروز در تهران افزایش یافت و سهمیه‌بندی جدید اعمال می‌شود"
OLD = "وزیر نفت درباره افزایش تولید نفت در نشست اوپک سخن گفت و توافق جدیدی را اعلام کرد"
WEAK = "وزیر نفت در نشست اوپک درباره تولید نفت و قیمت جهانی انرژی بحث و گفت‌وگو کرد"
HIGH = "وزیر نفت درباره افزایش تولید نفت در نشست اوپک سخن گفت و توافق جدیدی را اعلام کرد و گفت آماده است"


def test_exact_text_is_strong_duplicate():
    out, mgr, _ = run("on", "conservative", BASE, BASE)
    assert out == "duplicate" and mgr.recent()[0]["decision"] == dm.DUPLICATE


def test_same_event_with_new_numbers_is_update_not_dropped():
    out, mgr, _ = run("on", "conservative", BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است")
    assert out is None and mgr.recent()[0]["decision"] == dm.UPDATE and "new_numbers" in mgr.recent()[0]["reasons"]


def test_new_place_and_correction_are_updates():
    assert run("on", "conservative", BASE, BASE + " در اصفهان نیز")[0] is None
    out, mgr, _ = run("on", "conservative", BASE, "اصلاحیه: " + BASE)
    assert out is None and mgr.recent()[0]["diff"]["markers"]


def test_weak_evidence_goes_to_review_and_is_published():
    out, mgr, _ = run("on", "conservative", OLD, WEAK)
    assert out is None and mgr.recent()[0]["decision"] == dm.REVIEW


def test_balanced_policy_never_drops_without_strong_evidence():
    out, _, _ = run("on", "balanced", OLD, WEAK)
    assert out is None


def test_analysed_flag_alone_never_permits_drop():
    out, _, _ = run("on", "conservative", OLD, WEAK, analysed=True)          # بدون confirmed
    assert out is None


def test_llm_confirmation_alone_is_not_enough_but_with_related_match_it_is():
    out, mgr, _ = run("on", "conservative", BASE, "تیم ملی فوتبال دیروز در ورزشگاه آزادی بازی دوستانه برگزار کرد", confirmed=True)
    assert out is None and "llm_only" in mgr.recent()[0]["reasons"]          # همتای مرتبط ندارد
    out, mgr, _ = run("on", "conservative", OLD, WEAK, confirmed=True)
    assert out == "duplicate" and "llm_confirmed" in mgr.recent()[0]["reasons"]


def test_semantic_only_needs_lexical_relation():
    assert run("on", "conservative", OLD, WEAK, sem=(0.95, "x"))[0] == "duplicate"
    out, mgr, _ = run("on", "conservative", BASE, "تیم ملی فوتبال دیروز در ورزشگاه آزادی بازی دوستانه برگزار کرد", sem=(0.97, "x"))
    assert out is None and "semantic_only" in mgr.recent()[0]["reasons"]


def test_ai_error_or_unavailable_publishes_except_exact_text():
    assert run("on", "conservative", OLD, HIGH, ai_trouble=True)[0] is None              # شباهت واژگانی بالا ولی AI در تردید
    assert run("on", "conservative", OLD, HIGH)[0] == "duplicate"                         # همان بدون خطای AI
    SHORT = "زلزله در تهران رخ داد"
    out, mgr, _ = run("on", "conservative", SHORT, SHORT, ai_trouble=True)
    assert out == "duplicate" and "exact_text" in mgr.recent()[0]["reasons"]       # متن کوتاه یکسان


def test_shadow_never_changes_decision_but_counts():
    out, mgr, stats = run("shadow", "conservative", BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است")
    assert out == "duplicate" and stats.get("dm_update") == 1 and stats.get("dm_would_rescue") == 1 and mgr.recent()[0]["applied"] is False


def test_independent_message_stays_new_and_untouched():
    out, mgr, _ = run("on", "conservative", BASE, "تیم ملی فوتبال دیروز در ورزشگاه آزادی بازی دوستانه برگزار کرد", legacy=None)
    assert out is None and mgr.recent()[0]["decision"] == dm.NEW


def test_off_mode_and_other_reasons_pass_through():
    assert dm.NullManager().review("duplicate", {}, "", None, "k", None) == "duplicate"
    out, mgr2, _ = run("on", "conservative", BASE, BASE, legacy="too_old")
    assert out == "too_old" and not mgr2.recent()


def test_internal_failure_publishes_in_on_and_keeps_legacy_in_shadow():
    class Boom:
        def recent_seen(self, now):
            raise RuntimeError("db down")
    sig = dedupe.signature(BASE)
    on, sh = dm.DupManager("on"), dm.DupManager("shadow")
    assert on.review("duplicate", sig, BASE, Boom(), "k", types.SimpleNamespace(id=1)) is None and on.c["errors"] == 1
    assert sh.review("duplicate", sig, BASE, Boom(), "k", types.SimpleNamespace(id=1)) == "duplicate"


def test_no_lexical_match_goes_to_review():
    mgr = dm.DupManager("on", "conservative", clock=lambda: 1100.0)
    out = mgr.review("duplicate", dedupe.signature(BASE), BASE, FakeState([]), "k", types.SimpleNamespace(id=1))
    assert out is None and mgr.recent()[0]["decision"] == dm.REVIEW


def test_render_case_contains_evidence():
    _, mgr, _ = run("on", "conservative", BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است")
    txt = dm.render_case(mgr.recent()[0])
    assert "خبر تکمیلی" in txt and "عدد جدید" in txt and "پیام مشابه قبلی" in txt


def test_load_into_survives_corrupt_state():
    data = {}
    dm.load_into(data, {"dm_log": "bad", "dm_restore": [1, {"id": 5}, {"id": "a:1"}]})
    assert data == {"dm_log": [], "dm_restore": [{"id": "a:1"}]}


if __name__ == "__main__":
    n = 0
    for k, v in list(globals().items()):
        if k.startswith("test_") and callable(v):
            v()
            n += 1
    print(f"{n} tests OK")
