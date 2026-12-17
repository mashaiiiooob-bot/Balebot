import asyncio, os, sys, tempfile
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["TG_ADMIN_IDS"] = "111; 222,abc"
import ai, ask, tg_panel
from state import State

def run(c): return asyncio.run(c)
def mkstate():
    return State(os.path.join(tempfile.mkdtemp(), "s.json"))

def providers():
    g, q, m = ai.Gemini("kg"), ai.Groq("kq"), ai.Mistral("km")
    g.model, g.backend, q.model, m.model = "gemini-x", "gl", "llama-q", "mistral-small-latest"
    budget = ai._NvBudget(38)
    nv = [ai.Nvidia("kn", model=x, budget=budget) for x in (
        "minimaxai/minimax-m3", "nvidia/nemotron-3-ultra", "nvidia/nemotron-3.5-lightning",
        "mistralai/mistral-nemotron", "stepfun-ai/step-5-preview", "thinkingmachines/inkling-2-mini")]
    return [g, q, m] + nv

calls = []
def fake_post(url, body, headers=None, timeout=20):
    calls.append((url, body, headers))
    if "generativelanguage" in url:
        return 200, {"candidates": [{"content": {"parts": [{"text": "gem <b>&"}]}}]}
    if body["model"].startswith("minimaxai"):
        return 500, {}
    return 200, {"choices": [{"message": {"content": "<think>x</think>ans " + body["model"]}}]}
ai._post = fake_post

# parse
assert ask.parse("/ask groq سلام\nخوبی؟") == ("groq", "سلام\nخوبی؟") and ask.parse("/ask@bot ALL q")[0] == "all"
assert ask.parse("/ask") is None and ask.parse("/ask groq") is None and ask.parse("/ask gpt q") is None
assert ask.admin_ids() == {111, 222}

# mapping
ps = providers()
want = {"minimax": "minimaxai/minimax-m3", "nemotron": "nvidia/nemotron-3.5-lightning", "mistral": "mistral-small-latest",
        "stepfun": "stepfun-ai/step-5-preview", "inkling": "thinkingmachines/inkling-2-mini", "groq": "llama-q", "gemini": "gemini-x"}
assert {n: ask._match(n, ps).model for n in ask.NAMES} == want
assert ask._match("mistral", [p for p in ps if p.name != "mistral"]).model == "mistralai/mistral-nemotron"
assert ask._match("groq", [p for p in ps if p.name != "groq"]) is None

def go(text, provs, st=None):
    out = []
    async def send(t): out.append(t)
    run(ask.run(text, NS(providers=provs), st or mkstate(), send))
    return out

# all: one failure does not stop the rest; HTML escaped; think removed; each API/key
calls.clear()
out = "\n".join(go("/ask all q", ps))
assert len(calls) == 7 and "HTTP 500" in out and "gem &lt;b&gt;&amp;" in out and "<think>" not in out
hosts = {u.split("/")[2] for u, _, _ in calls}
assert hosts == {"generativelanguage.googleapis.com", "api.groq.com", "api.mistral.ai", "integrate.api.nvidia.com"}

# inactive only
calls.clear()
out = go("/ask gemini q", ps[1:]); assert not calls and "غیرفعال" in out[0] and len(out) == 1
assert "غیرفعال" in go("/ask all q", [])[0] and not calls

# quota counted, news provider state untouched, 429 lock respected
import time
st = mkstate(); day = time.strftime("%Y-%m-%d", time.gmtime())
st.data["ai"] = {"day": day, "groq": 0}
q = providers()[1]
go("/ask groq q", [q], st); assert st.data["ai"]["groq"] == 1 and q.calls == 0 and q._last == 0
q.pool.block("groq", q.key, "quota", __import__("time").time() + 3600); calls.clear(); go("/ask groq q", [q], st); assert not calls
q._blocked_until = time.monotonic() + 99; st.data["ai"]["groq"] = 0; go("/ask groq q", [q], st); assert not calls

# long answer split
ms = ask.messages("groq", "m", True, ("a&<" * 5000))
assert len(ms) > 1 and all(len(m) <= 4000 for m in ms)

# panel authorization: only TG_ADMIN_IDS (session owner 555 is a panel admin but not an /ask admin)
sent = []
bot = NS(send=lambda c, t, markup=None: sent.append(t))
async def panel_flow():
    p = tg_panel.Panel(bot, [111, 555], mkstate(), None, "@c", lambda: {})
    p.ai = NS(providers=providers())
    def msg(uid, chat="private"):
        return {"message": {"chat": {"id": uid, "type": chat}, "from": {"id": uid}, "text": "/ask groq q"}}
    calls.clear()
    for u in (msg(999), msg(555), msg(111, "group")):
        await p.handle(u)
    assert not calls and not sent and p.counters["unauthorized"] == 2
    await p.handle(msg(111))
    await asyncio.gather(*p._ask_tasks)
    assert len(calls) == 1 and "ans llama-q" in sent[-1]
run(panel_flow())
print("ALL ASK OK")
