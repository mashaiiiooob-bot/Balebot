"""تست یکپارچه روی فایل‌های واقعی پروژه (نه اسکلت): نصاب روی کپی مخزن اجرا می‌شود، سپس poll.py/state.py/tg_panel.py «هوک‌شده‌ی واقعی»
import و process_source و dm_restore_tick و Panel واقعی اجرا می‌شوند. فقط شبکه (تلگرام/بله/AI) جعلی است.
اجرا: python -m pytest tests/test_dup_manager_pipeline.py  یا  python tests/test_dup_manager_pipeline.py"""
import asyncio
import contextlib
import json
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ["TG_API_HASH"] = "x"
import apply_dup_hooks as hk  # noqa: E402

MODS = {f[:-3] for f in os.listdir(ROOT) if f.endswith(".py")}
BASE = "قیمت بنزین از امروز در تهران افزایش یافت و سهمیه‌بندی جدید اعمال می‌شود"
OLD = "وزیر نفت درباره افزایش تولید نفت در نشست اوپک سخن گفت و توافق جدیدی را اعلام کرد"
HIGH = "وزیر نفت درباره افزایش تولید نفت در نشست اوپک سخن گفت و توافق جدیدی را اعلام کرد و گفت آماده است"
STAGES = ["classify", "semantic", "analyst", "ai", "dupmgr", "gate", "ratecap", "deliver"]


def copy_project():
    d = tempfile.mkdtemp(prefix="dm_proj_")
    shutil.rmtree(d)
    shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.dm_tmp"))
    with contextlib.redirect_stdout(open(os.devnull, "w")):
        assert hk.main(["--revert", d]) == 0          # شروع همیشه از مخزن بدون هوک (چه مخزن اصلی هوک‌شده باشد چه نه)
    return d


@contextlib.contextmanager
def hooked(mode="on", policy="conservative", install=True):
    """کپی واقعی مخزن + نصب هوک‌ها با نصاب واقعی + import ماژول‌های هوک‌شده (جدا از ماژول‌های دیگر تست‌ها)."""
    d = copy_project()
    if install:
        assert hk.main([d]) == 0
    saved = {m: sys.modules.pop(m) for m in list(sys.modules) if m in MODS}
    path, env = list(sys.path), {k: os.environ.get(k) for k in ("DUP_MANAGER", "DUP_POLICY")}
    sys.path.insert(0, d)
    os.environ["DUP_MANAGER"], os.environ["DUP_POLICY"] = mode, policy
    try:
        import dup_manager, dup_panel, poll, settings, tg_panel
        from state import State
        settings.AUDIT_PER_DAY = settings.BENCH_PER_DAY = 0
        settings.DROP_WORDS[:] = ["ممنوعه"]
        reset(poll)
        yield types.SimpleNamespace(poll=poll, State=State, dm=dup_manager, panel=dup_panel, tgp=tg_panel, settings=settings, dir=d)
    finally:
        for m in [m for m in sys.modules if m in MODS]:
            del sys.modules[m]
        sys.modules.update(saved)
        sys.path[:] = path
        for k, v in env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(d, ignore_errors=True)


def reset(poll):
    for k in poll.STATS:
        poll.STATS[k] = 0
    poll.RECENT.clear()
    poll.SENT_TS.clear()
    poll.SEM.update({"olds": [], "c": None, "emb": None, "mode": "off", "vec": None, "top": None})
    poll.ANALYST["on"], poll.AIC = False, None
    poll.OUTAGE.update({"until": 0.0, "step": 0, "since": 0.0})


class Msg:
    def __init__(self, i, text, media=None):
        self.id, self.message, self.media, self.file, self.entities = i, text, media, None, None


class Ent:
    id, title, username = 42, "TestChan", "t"


class FakeClient:
    def __init__(self, msgs):
        self.msgs = msgs

    async def get_messages(self, e, limit=1, ids=None):
        if ids is not None:
            return next((m for m in self.msgs if m.id == ids), None)
        return sorted(self.msgs, key=lambda m: -m.id)[:limit]

    def iter_messages(self, e, min_id=0, reverse=True, limit=100):
        async def g():
            for m in sorted(self.msgs, key=lambda m: m.id):
                if m.id > min_id:
                    yield m
        return g()


class FakeBale:
    def __init__(self):
        self.sent, self.fail = [], None

    def send_text(self, chat, text):
        if self.fail:
            raise RuntimeError(self.fail)
        self.sent.append(text)


def A(same=0, adds=False, imp=5):
    return {"importance": imp, "banned": False, "ad": False, "newsworthy": True, "same_event_as": same, "adds_new_info": adds, "banned_why": "", "summary": "s"}


class FakeAI:
    def __init__(self, first=None, second=None, second_ok=True):
        self.mode, self.gate, self.stats, self.providers, self.failed = "on", "on", {}, [], []
        self.first, self.second, self.second_ok = first, second, second_ok

    def can_analyze(self, state, exclude=()):
        return self.second_ok if exclude else True

    def analyze(self, text, olds, terms, state, exclude=()):
        return (self.second, "p2") if exclude else (self.first, "p1")

    def allow(self, state):
        return True

    def judge_gate(self, text, terms, state):
        return (False, False, 5)


def setup(env, texts, state=None, ai=None, bale=None, first_id=2):
    """پیام‌ها را با process_source واقعی پردازش می‌کند. خروجی: (state, bale, client, ent)."""
    p = env.poll
    ent, bale = Ent(), bale or FakeBale()
    state = state or env.State(os.path.join(tempfile.mkdtemp(), "state.json"))
    state.data["checkpoints"].setdefault(p.key_for(ent), 1)
    msgs = [Msg(first_id + i, t) for i, t in enumerate(texts)]
    client = FakeClient(msgs)
    if ai is not None:
        p.AIC, p.ANALYST["on"] = ai, True
    asyncio.run(p.process_source(client, bale, state, ent, tempfile.mkdtemp()))
    return state, bale, client, ent


def rec(state, mid):
    return next(r for r in state.data["dm_log"] if r["mid"] == mid)


def trace(env, state, mid):
    return [(n, s, w) for n, s, w in env.panel._trace(rec(state, mid))]


def sent_texts(bale):
    return [t.split("\n\n")[0] for t in bale.sent]


# ---------------------------------------------------------------- نصاب (روی فایل‌های واقعی)
def test_installer_real_files_apply_verify_idempotent_revert_identical():
    d = copy_project()
    orig = {n: open(os.path.join(d, n), "rb").read() for n in hk.FILES}
    assert hk.main(["--check", d]) == 0 and hk.main([d]) == 0 and hk.main(["--check", d]) == 0
    assert hk.main([d]) == 0                                              # دوباره = بی‌اثر
    assert all(hk.TAG.encode() in open(os.path.join(d, n), "rb").read() for n in hk.FILES)
    assert hk.main(["--revert", d]) == 0 and hk.main(["--revert", d]) == 0
    assert {n: open(os.path.join(d, n), "rb").read() for n in hk.FILES} == orig      # بازگردانی بایت‌به‌بایت


def test_installer_detects_partial_install_and_never_reports_false_success():
    d = copy_project()
    assert hk.main([d]) == 0
    p = os.path.join(d, "poll.py")
    lines = open(p, encoding="utf-8").read().splitlines(keepends=True)
    i = next(k for k, ln in enumerate(lines) if '_dm.step("analyst_gate"' in ln)
    open(p, "w", encoding="utf-8").write("".join(lines[:i] + lines[i + 1:]))      # یک هوک گم شد
    before = open(p, "rb").read()
    assert hk.main(["--check", d]) == 2 and hk.main([d]) == 2                  # ناقص: موفقیت کاذب اعلام نمی‌شود
    assert open(p, "rb").read() == before                                       # و چیزی نوشته نشد
    assert hk.main(["--repair", d]) == 0 and hk.main(["--check", d]) == 0
    # نصب نیمه‌کاره بین فایل‌ها (فقط state.py هوک دارد)
    d2 = copy_project()
    assert hk.main([d2]) == 0
    assert hk.main(["--revert", d2]) == 0
    st = os.path.join(d2, "state.py")
    t = open(st, encoding="utf-8").read()
    t = t.replace("from pathlib import Path\n", "from pathlib import Path\nimport dup_manager " + hk.TAG + "\n")
    open(st, "w", encoding="utf-8").write(t)
    assert hk.main([d2]) == 2 and hk.main(["--revert", d2]) == 0 and hk.main(["--check", d2]) == 0


def test_installer_refuses_when_anchor_or_module_missing_without_touching_files():
    d = copy_project()
    snap = {n: open(os.path.join(d, n), "rb").read() for n in hk.FILES}
    p = os.path.join(d, "poll.py")
    open(p, "w", encoding="utf-8").write(open(p, encoding="utf-8").read().replace("reason = await apply_ai(reason, sig, text, state)", "reason = await apply_ai2(reason, sig, text, state)"))
    snap["poll.py"] = open(p, "rb").read()
    assert hk.main([d]) == 1
    assert {n: open(os.path.join(d, n), "rb").read() for n in hk.FILES} == snap
    d2 = copy_project()
    os.remove(os.path.join(d2, "dup_panel.py"))
    assert hk.main([d2]) == 1 and hk.TAG.encode() not in open(os.path.join(d2, "poll.py"), "rb").read()


def test_installer_refuses_when_hook_target_moved_to_another_function():
    """مثل بازآرایی‌ای که «ثبت ارسال موفق» را از process_source به تابع دیگری می‌برد: _dm آنجا تعریف نیست → NameError → ارسال دوباره."""
    d = copy_project()
    p = os.path.join(d, "poll.py")
    t = open(p, encoding="utf-8").read()
    assert t.count('                STATS["sent"] += 1\n') == 1
    t = t.replace('                STATS["sent"] += 1\n', '                record_sent()\n').replace(
        "\nasync def process_source(", '\ndef record_sent():\n    STATS["sent"] += 1\n\n\nasync def process_source(', 1)
    open(p, "w", encoding="utf-8").write(t)
    snap = {n: open(os.path.join(d, n), "rb").read() for n in hk.FILES}
    assert hk.main([d]) == 1                                              # نصاب به‌جای نصب خراب، رد می‌کند
    assert {n: open(os.path.join(d, n), "rb").read() for n in hk.FILES} == snap
    ok = open(os.path.join(ROOT, "poll.py"), encoding="utf-8").read()
    assert hk.scope_errors(hk.install_text(hk.strip(ok), hk.POLL, "poll.py")) == []   # poll.py واقعی سالم است


def test_installer_preserves_crlf():
    d = copy_project()
    for n in hk.FILES:
        p = os.path.join(d, n)
        raw = open(p, "rb").read().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        open(p, "wb").write(raw)
    assert hk.main([d]) == 0
    for n in hk.FILES:
        raw = open(os.path.join(d, n), "rb").read()
        assert raw.count(b"\n") == raw.count(b"\r\n")
    assert hk.main(["--check", d]) == 0


def test_workflow_passes_mode_variables():
    d = copy_project()
    hk.main([d])
    y = open(os.path.join(d, ".github/workflows/poll.yml"), encoding="utf-8").read()
    assert "DUP_MANAGER: ${{ vars.DUP_MANAGER }}" in y and "DUP_POLICY: ${{ vars.DUP_POLICY }}" in y


# ---------------------------------------------------------------- مسیر واقعی poll.process_source
def test_every_message_has_all_eight_stages_with_status_and_reason():
    with hooked("on") as env:
        state, bale, *_ = setup(env, [BASE, "سلام", "خبر ممنوعه مهم در تهران رخ داد امروز", BASE])
        assert len(state.data["dm_log"]) == 4
        for r in state.data["dm_log"]:
            tr = env.panel._trace(r)
            assert [n for n, _, _ in tr] == STAGES
            assert all(s in ("PASS", "REJECT", "SKIPPED", "ERROR") for _, s, _ in tr)
            assert all(w for _, s, w in tr if s != "PASS")                 # هر غیر-PASS دلیل دارد
        t = dict((n, (s, w)) for n, s, w in trace(env, state, 3))             # «سلام» = not_news
        assert t["classify"] == ("REJECT", "not_news") and t["semantic"] == ("SKIPPED", "prior_reject:not_news") and t["deliver"][0] == "SKIPPED"
        t = dict((n, (s, w)) for n, s, w in trace(env, state, 2))             # ارسال‌شده
        assert t["classify"][0] == "PASS" and t["semantic"] == ("SKIPPED", "semantic_off") and t["analyst"] == ("SKIPPED", "analyst_off") and t["gate"] == ("SKIPPED", "gate_off")
        assert t["ai"] == ("SKIPPED", "ai_off") and t["dupmgr"][0] == "PASS" and t["ratecap"][0] == "PASS" and t["deliver"] == ("PASS", "")
        assert rec(state, 5)["out"] == "rejected:duplicate" and dict((n, (s, w)) for n, s, w in trace(env, state, 5))["dupmgr"][0] == "REJECT"
        assert len(bale.sent) == 1


def test_duplicate_removed_only_with_strong_evidence_new_info_published():
    with hooked("on") as env:
        state, bale, *_ = setup(env, [BASE, BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است", "اصلاحیه: " + BASE, BASE + " در اصفهان نیز"])
        assert len(bale.sent) == 4                                               # فقط تکرار قطعی (پیام ۳) حذف شد
        assert rec(state, 3)["out"] == "rejected:duplicate" and rec(state, 3)["dm"]["decision"] == "DUPLICATE"
        for mid, why in ((4, "new_nums"), (6, "new_places")):
            assert rec(state, mid)["out"] == "sent" and rec(state, mid)["dm"]["decision"] == "UPDATE" and rec(state, mid)["dm"][why] >= 1
        assert rec(state, 5)["out"] == "sent" and rec(state, 5)["dm"]["markers"] >= 1


def test_shadow_does_not_affect_publishing_but_records():
    seq = [BASE, BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است", "اصلاحیه: " + BASE, "فوری: تیم ملی فوتبال دیروز در ورزشگاه آزادی بازی دوستانه برگزار کرد"]
    outs = {}
    for mode in ("off", "shadow"):
        with hooked(mode) as env:
            state, bale, *_ = setup(env, seq)
            outs[mode] = (sent_texts(bale), dict(env.poll.STATS))
            if mode == "shadow":
                assert len(state.data["dm_log"]) == 5 and rec(state, 4)["shadow"] is True and rec(state, 4)["dm"]["applied"] is False
                assert rec(state, 4)["out"] == "rejected:duplicate" and rec(state, 4)["dm"]["decision"] == "UPDATE"
            else:
                assert state.data["dm_log"] == [] and "dupmgr" not in json.dumps(env.poll.BASE_STATUS)
    assert outs["off"][0] == outs["shadow"][0]                                   # انتشار دقیقاً یکسان
    for k in ("sent", "duplicate", "not_news", "failed"):
        assert outs["off"][1][k] == outs["shadow"][1][k]


def test_ai_error_or_disagreement_publishes_and_llm_alone_is_never_enough():
    with hooked("on") as env:                                                     # خطای AI: تحلیل‌گر None می‌دهد
        state, bale, *_ = setup(env, [OLD, HIGH], ai=FakeAI(first=None))
        assert len(bale.sent) == 2 and rec(state, 3)["dm"]["ai_trouble"] is True and rec(state, 3)["dm"]["decision"] == "REVIEW"
        t = dict((n, (s, w)) for n, s, w in trace(env, state, 3))
        assert t["analyst"] == ("ERROR", "analyst_failed")
    with hooked("shadow") as env:                                                # همان در shadow: رفتار قبلی (حذف)
        state, bale, *_ = setup(env, [OLD, HIGH], ai=FakeAI(first=None))
        assert len(bale.sent) == 1 and rec(state, 3)["dm"]["decision"] == "REVIEW"
    with hooked("on") as env:                                                     # اختلاف نظر مدل‌ها → منتشر
        state, bale, *_ = setup(env, [OLD, HIGH], ai=FakeAI(first=A(same=1), second=A(same=0)))
        assert len(bale.sent) == 2
    with hooked("on") as env:                                                     # هر دو مدل تأیید + شاهد واژگانی → حذف
        state, bale, *_ = setup(env, [OLD, HIGH], ai=FakeAI(first=A(same=1), second=A(same=1)))
        assert len(bale.sent) == 1 and rec(state, 3)["dm"]["confirmed"] is True
        t = dict((n, (s, w)) for n, s, w in trace(env, state, 3))
        assert t["analyst"] == ("REJECT", "duplicate:confirmed") and t["gate"] == ("SKIPPED", "prior_reject:duplicate")
    with hooked("on") as env:                                                     # تأیید دو مدل ولی هیچ همتای مرتبطی نیست → llm_only → منتشر
        state, bale, *_ = setup(env, [BASE, "فوری: تیم ملی فوتبال دیروز در ورزشگاه آزادی بازی دوستانه برگزار کرد"], ai=FakeAI(first=A(same=1), second=A(same=1)))
        assert len(bale.sent) == 2 and rec(state, 3)["dm"]["reasons"] == ["llm_only"]


def test_state_persistence_restart_and_no_resend():
    with hooked("on") as env:
        state, bale, *_ = setup(env, [BASE, BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است"])
        state.save()
        s2 = env.State(str(state.path))                                         # ری‌استارت Actions
        assert [r["id"] for r in s2.data["dm_log"]] == [r["id"] for r in state.data["dm_log"]]
        s3, b3, *_ = setup(env, [BASE], state=s2, first_id=5)
        assert b3.sent == [] and rec(s3, 5)["out"] == "rejected:duplicate"        # بعد از ری‌استارت دوباره فرستاده نشد


def test_state_has_no_message_text_and_log_is_capped():
    with hooked("on") as env:
        texts = [f"گزارش {i} درباره رویداد کاملاً متفاوت شماره {i * 7} در شهر اهواز و تبریز" for i in range(1, env.dm.LOG_CAP + 25)]
        texts[0] = BASE
        state, bale, *_ = setup(env, texts)
        state.save()
        raw = open(state.path, encoding="utf-8").read()
        assert len(state.data["dm_log"]) == env.dm.LOG_CAP
        assert "بنزین" not in raw and "گزارش" not in raw and "رویداد" not in raw and "اهواز" not in raw
        assert all(set(r) <= set(env.dm._REC_KEYS) | {"restored", "restore_error"} for r in state.data["dm_log"])


def test_send_failure_is_recorded_then_retry_replaces_record():
    with hooked("on") as env:
        bale = FakeBale()
        bale.fail = "Bale HTTP 400 on sendMessage"
        state, bale, client, ent = setup(env, [BASE], bale=bale)
        assert rec(state, 2)["out"] == "failed" and dict((n, (s, w)) for n, s, w in trace(env, state, 2))["deliver"] == ("ERROR", "send_failed")
        bale.fail = None
        asyncio.run(env.poll.process_source(client, bale, state, ent, tempfile.mkdtemp()))
        assert [r["out"] for r in state.data["dm_log"] if r["mid"] == 2] == ["sent"] and len(bale.sent) == 1


def test_media_message_goes_through_same_pipeline():
    with hooked("on") as env:
        p, ent = env.poll, Ent()
        state, bale = env.State(os.path.join(tempfile.mkdtemp(), "s.json")), FakeBale()
        state.data["checkpoints"][p.key_for(ent)] = 1
        m = Msg(2, BASE, media="photo")
        m.file = types.SimpleNamespace(size=10 ** 9, mime_type="image/jpeg")       # بزرگ‌تر از سقف: فقط متن فرستاده می‌شود
        asyncio.run(p.process_source(FakeClient([m, Msg(3, BASE, media="photo")]), bale, state, ent, tempfile.mkdtemp()))
        assert rec(state, 2)["out"] == "sent" and rec(state, 3)["out"] == "rejected:duplicate"


# ---------------------------------------------------------------- بازیابی (dm_restore_tick واقعی در poll.py)
def restore_env(env, bale_fail=None):
    state, bale, client, ent = setup(env, [BASE, BASE])               # پیام ۳ تکراریِ ردشده
    assert rec(state, 3)["out"] == "rejected:duplicate" and len(bale.sent) == 1
    ok, _ = env.dm.request_restore(state, rec(state, 3)["id"])
    assert ok
    return state, bale, client, ent


def tick(env, state, bale, client, ent):
    asyncio.run(env.poll.dm_restore_tick(client, bale, state, [ent], tempfile.mkdtemp(), ()))


def test_restore_sends_exactly_once_and_records_only_after_success():
    with hooked("on") as env:
        state, bale, client, ent = restore_env(env)
        tick(env, state, bale, client, ent)
        assert len(bale.sent) == 2 and bale.sent[1].split("\n\n")[0] == BASE
        assert rec(state, 3)["out"] == "restored" and rec(state, 3)["restored"] is True and state.data["dm_restore"] == []
        tick(env, state, bale, client, ent)
        assert len(bale.sent) == 2                                              # دوباره فرستاده نشد
        assert env.dm.request_restore(state, rec(state, 3)["id"])[0] is False
        assert env.poll.STATS["dm_restored"] == 1
        state.save()
        again = env.State(str(state.path))                                        # ماندگار شد؛ بعد از ری‌استارت هم «بازیابی‌شده» است
        assert next(r for r in again.data["dm_log"] if r["mid"] == 3)["restored"] is True and again.data["dm_restore"] == []


def test_restore_failure_is_not_recorded_as_success_and_retries_limited():
    with hooked("on") as env:
        state, bale, client, ent = restore_env(env)
        bale.fail = "Bale HTTP 500 on sendMessage"
        tick(env, state, bale, client, ent)
        assert rec(state, 3)["out"] == "rejected:duplicate" and "restored" not in rec(state, 3) and bale.sent[1:] == []
        assert state.data["dm_restore"][0]["tries"] == 1 and state.data["dm_restore"][0]["st"] == "queued"
        bale.fail = None
        state.data["dm_restore"][0]["after"] = 0
        tick(env, state, bale, client, ent)
        assert rec(state, 3)["out"] == "restored" and len(bale.sent) == 2
    with hooked("on") as env:                                                     # سه شکست پیاپی = ترک با خطای ثبت‌شده
        state, bale, client, ent = restore_env(env)
        bale.fail = "Bale HTTP 500 on sendMessage"
        for _ in range(3):
            state.data["dm_restore"] and state.data["dm_restore"][0].update(after=0)
            tick(env, state, bale, client, ent)
        assert state.data["dm_restore"] == [] and rec(state, 3)["restore_error"] == "send_failed" and rec(state, 3)["out"] == "rejected:duplicate"


def test_restore_ambiguous_error_or_interrupted_run_is_never_resent():
    with hooked("on") as env:
        state, bale, client, ent = restore_env(env)
        bale.fail = "Bale network error on sendMessage: ReadTimeout"              # شاید رسیده باشد
        tick(env, state, bale, client, ent)
        bale.fail = None
        tick(env, state, bale, client, ent)
        assert rec(state, 3)["out"] == "restore_unconfirmed" and len(bale.sent) == 1 and state.data["dm_restore"] == []
        assert env.dm.request_restore(state, rec(state, 3)["id"])[0] is False
    with hooked("on") as env:                                                     # اجرا وسط ارسال قطع شده بود (st=sending ذخیره‌شده)
        state, bale, client, ent = restore_env(env)
        state.data["dm_restore"][0]["st"] = "sending"
        tick(env, state, bale, client, ent)
        assert rec(state, 3)["out"] == "restore_unconfirmed" and len(bale.sent) == 1


def test_restore_source_missing_paused_and_outage():
    with hooked("on") as env:
        state, bale, client, ent = restore_env(env)
        client.msgs[:] = [m for m in client.msgs if m.id != 3]                    # پیام در تلگرام حذف شده
        tick(env, state, bale, client, ent)
        assert rec(state, 3)["restore_error"] == "source_unavailable" and rec(state, 3)["out"] == "rejected:duplicate" and len(bale.sent) == 1
    with hooked("on") as env:
        state, bale, client, ent = restore_env(env)
        state.data["paused"] = True
        tick(env, state, bale, client, ent)
        assert len(bale.sent) == 1 and len(state.data["dm_restore"]) == 1        # ارسال متوقف است: دست‌نخورده می‌ماند
        state.data["paused"] = False
        env.poll.OUTAGE["until"] = 10 ** 12
        tick(env, state, bale, client, ent)
        assert len(bale.sent) == 1                                                # قطعی بله: صبر می‌کند
        env.poll.OUTAGE["until"] = 0.0
        tick(env, state, bale, client, ent)
        assert len(bale.sent) == 2


def test_only_rejected_duplicates_are_restorable():
    with hooked("on") as env:
        state, bale, *_ = setup(env, [BASE, BASE, "سلام"])
        assert env.dm.request_restore(state, rec(state, 2)["id"])[0] is False     # ارسال‌شده
        assert env.dm.request_restore(state, rec(state, 4)["id"])[0] is False     # ردشده به دلیل دیگر
        assert env.dm.request_restore(state, "nope:1")[0] is False


# ---------------------------------------------------------------- پنل واقعی (tg_panel.Panel هوک‌شده)
class Bot:
    def __init__(self):
        self.sent, self.edited, self.answers = [], [], []

    def send(self, chat, text, markup=None):
        self.sent.append((chat, text, markup))

    def edit(self, chat, mid, text, markup=None):
        self.edited.append((text, markup))

    def answer(self, cid, text=None, alert=False):
        self.answers.append((text, alert))


def make_panel(env, state):
    woke = []

    async def collector(c, ch, n, admin):
        return {"posts": [], "channel": {"title": "t", "subs": 1}, "admin": None}

    p = env.tgp.Panel(Bot(), {7}, state, None, "@c", lambda: {"totals": {"dm_new": 5, "dm_duplicate": 2, "dm_rescued": 1}}, collector=collector, wake=lambda: woke.append(1))
    p.dup_mgr = env.poll.DUPMGR
    return p, woke


def cb(p, data, user=7):
    asyncio.run(p.on_callback({"id": "1", "from": {"id": user}, "data": data, "message": {"message_id": 9, "chat": {"id": 7}}}))
    if not p.bot.edited:
        return None
    text, markup = p.bot.edited[-1]
    return text, markup["inline_keyboard"]


def test_panel_shows_stats_lists_reasons_and_restores_via_real_callbacks():
    with hooked("on") as env:
        state, bale, client, ent = setup(env, [BASE, BASE, BASE + " و قیمت جدید ۵۰۰۰ تومان است"])
        p, woke = make_panel(env, state)
        text, kb = cb(p, "dm")
        assert "مدیریت پیام‌ها" in text and "تکرار: 1" in text and "تکمیلی: 1" in text and "جمع از ابتدای ثبت" in text and "حالت: <b>on</b>" in text
        assert any(b["callback_data"] == "dm:d" for row in kb for b in row)
        text, kb = cb(p, "dm:d")
        rid = rec(state, 3)["id"]
        assert rid in text and any(b["callback_data"] == "dmr:" + rid for row in kb for b in row)
        assert rid in cb(p, "dm:u")[0] or rec(state, 4)["id"] in cb(p, "dm:u")[0]
        assert rec(state, 4)["id"] in cb(p, "dm:h")[0] and "رد شد: duplicate" in cb(p, "dm:j")[0]
        ex = cb(p, "dmx:" + rid)[0]
        assert "قوانین" in ex and "مدیر تکراری" in ex and "شاهد قوی" in ex and "♻️" not in ex
        assert "در صف بازیابی" in cb(p, "dmr:" + rid)[0] and woke == [1] and state.data["dm_restore"][0]["id"] == rid
        assert "از قبل" in cb(p, "dmr:" + rid)[0]
        tick(env, state, bale, client, ent)
        assert "بازیابی و ارسال شد" in cb(p, "dm:h")[0]
        assert "قبلاً بازیابی" in cb(p, "dmr:" + rid)[0]


def test_panel_denies_non_admin_and_main_menu_has_entry():
    with hooked("on") as env:
        state, *_ = setup(env, [BASE])
        p, _ = make_panel(env, state)
        assert cb(p, "dm", user=99) is None and p.bot.answers[-1][1] is True
        s = {"posts": 0, "views_total": 0, "reactions_total": 0, "forwards_total": 0, "views_avg": 0}
        text, kb = env.tgp.render_main({"channel": {"title": "t", "subs": 1}}, s, s, {}, False)
        assert [b["callback_data"] for row in kb for b in row].count("dm") == 1 and kb[-1][-1]["callback_data"] == "rf"


def test_off_mode_panel_pages_still_work_on_empty_state():
    with hooked("off") as env:
        state, *_ = setup(env, [BASE])
        p, _ = make_panel(env, state)
        text, kb = cb(p, "dm")
        assert "آخرین 0 پیام" in text


def test_status_json_gets_dupmgr_block():
    with hooked("on") as env:
        setup(env, [BASE, BASE])
        info = env.poll.DUPMGR.status_info()
        assert info["mode"] == "on" and info["stages"]["dupmgr.REJECT"] == 1 and info["counts"]["DUPLICATE"] == 1
        assert env.poll.STATS["dm_duplicate"] == 1


if __name__ == "__main__":
    n = 0
    for k, v in list(globals().items()):
        if k.startswith("test_") and callable(v):
            v()
            print("ok", k)
            n += 1
    print(f"{n} tests OK")
