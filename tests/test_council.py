import os, sys, asyncio, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "x"
import council, poll, settings, semantic
import dup_panel
from dedupe import signature
from state import State

# ---- gather/render/support: فقط عدد و برچسب
ops = council.gather(rules="duplicate", sem_c=0.93, thr=(0.6, 0.9), story_n=2, sent_hour=17, max_hour=20, min_imp=4)
assert [o["layer"] for o in ops] == ["rules", "semantic", "story", "rate", "policy"]
assert council.support(ops) == 2
txt = council.render(ops)
assert "SYSTEM SIGNALS" in txt and "0.93" in txt and "hourly cap" in txt and "2 earlier post" in txt
assert council.support(council.gather(rules=None, sem_c=0.5, thr=(0.6, 0.9))) == 0
assert council.support(council.gather(rules="duplicate", sem_c=None)) == 1
assert council.render([]) == ""

# ---- تأیید مستقل: نظر دوم نیست ⇒ فقط با حداقل یک لایه‌ی غیر-LLM
assert poll.veto_confirmed("duplicate", None, None, 0) is False
assert poll.veto_confirmed("duplicate", None, None, 1) is True
assert poll.veto_confirmed("story_followup", None, 0.5, 1) is True
assert poll.veto_confirmed("duplicate", {"same_event_as": 0, "adds_new_info": True}, None, 2) is False   # نظر دومِ مخالف همچنان غالب است

# ---- hints فقط به AIای که پشتیبانی می‌کند می‌رسد و نظر دوم هم همان را می‌بیند
class Fake:
    mode = gate = "on"; stats = {}
    def __init__(s, hints_ok): s.supports_hints = hints_ok; s.kw = []
    def can_analyze(s, state, exclude=()): return True
    def analyze(s, text, olds, terms, state, exclude=(), **kw):
        s.kw.append((tuple(exclude), kw)); return ({"importance": 4, "banned": False, "ad": False, "newsworthy": True, "same_event_as": 1, "adds_new_info": False,
                                                    "banned_why": "", "summary": "s"}, "p2" if exclude else "p1")
def run(ai, rules):
    poll.AIC = ai; poll.ANALYST["on"] = True
    poll.SEM.update({"olds": ["قبلی"], "c": 0.93, "rules": rules, "cal": semantic.Calibrator()})
    for k in ("council_hints", "council_solo_confirm", "analyst_veto_confirmed"): poll.STATS[k] = 0
    st = State(tempfile.mkdtemp() + "/s.json")
    return asyncio.run(poll.apply_analyst("duplicate", signature("متن"), "متن", st))
settings.COUNCIL = True
a = Fake(True); res = run(a, "duplicate")
assert all("hints" in kw and "SYSTEM SIGNALS" in kw["hints"] for _, kw in a.kw), a.kw
assert res[0] == "duplicate" and poll.STATS["council_hints"] >= 1
b = Fake(False); run(b, "duplicate"); assert all(kw == {} for _, kw in b.kw)            # AI بدون پشتیبانی: هیچ hints نمی‌رود
settings.COUNCIL = False; c = Fake(True); run(c, "duplicate"); assert all(kw == {} for _, kw in c.kw)
settings.COUNCIL = True

# ---- پنل: صفحه‌ی شورا و دکمه
assert "dmc" in dup_panel.KINDS
class P:
    clock = staticmethod(lambda: 0); state = None; dup_mgr = None
    def project_fn(s): return {"totals": {"analyst_calls": 7, "council_hints": 5, "council_solo_confirm": 2}, "ai_providers": [{"name": "nvidia_llama", "ok": True}, {"name": "groq", "ok": False}]}
text, kb = dup_panel.page(P(), ["dmc"])
assert "شورا" in text and "nvidia_llama" in text and "groq" in text and "5" in text
print("test_council OK")
