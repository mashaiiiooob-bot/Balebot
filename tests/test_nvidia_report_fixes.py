import os, sys, time, tempfile, importlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import ai as A
from state import State
for k in ("NVIDIA_MODELS", "NVIDIA_MODELS_MAX", "NVIDIA_MULTI", "NVIDIA_MODEL", "NVIDIA_MAX_LATENCY"): os.environ.pop(k, None)

# ---------- ۱) مدل‌های «تفکری»: content=None
posted = []
def reply(content=None, reasoning=None, fin="stop"):
    msg = {"content": content}
    if reasoning is not None: msg["reasoning_content"] = reasoning
    return 200, {"choices": [{"message": msg, "finish_reason": fin}]}
def fake_post(seq):
    it = iter(seq)
    def _p(url, body, headers=None): posted.append(dict(body)); return next(it)
    return _p
p = A.Nvidia("k", model="nvidia/x")
A._post = fake_post([reply('{"ok": true}')]);                                          assert p._generate("t") == (200, {"ok": True})
A._post = fake_post([reply(None, 'Let me think... the answer is {"ok": true} done')]);  assert p._generate("t") == (200, {"ok": True})          # از reasoning_content
A._post = fake_post([reply('Sure! Here: {"ok": true}\nHope it helps')]);                assert p._generate("t") == (200, {"ok": True})          # متن اضافه دور JSON
posted.clear(); A._post = fake_post([reply(None, "thinking", "length"), reply('{"ok": true}')])                                                      # توکن تمام شد ⇒ یک بار با بودجه‌ی ×۳
assert p._generate("t") == (200, {"ok": True}) and len(posted) == 2 and posted[1]["max_tokens"] == posted[0]["max_tokens"] * 3
A._post = fake_post([reply(None, "")]);                                                 assert p._generate("t") == (200, None)                  # واقعاً خالی: bad_json
A._post = fake_post([reply("garbage no json at all")]);                                 assert p._generate("t") == (200, None)

# ---------- ۲) فیلتر تأخیر در شروع
def slow_gen(delay):
    def g(self, text): time.sleep(delay); return 200, {"ok": True}
    return g
os.environ["NVIDIA_MAX_LATENCY"] = "0.2"
A.OpenAICompat._generate = slow_gen(0.5); q = A.Nvidia("k", model="a/slow"); q.init(); assert not q.ok and q.probe.startswith("slow_")
A.OpenAICompat._generate = slow_gen(0.0); q = A.Nvidia("k", model="a/fast"); q.init(); assert q.ok and q.probe == "ok"
os.environ.pop("NVIDIA_MAX_LATENCY")

# ---------- ۳) فهرست: مدل‌های غیرچتِ حساب تو کنار می‌روند؛ مدل‌های چتِ سالم می‌مانند
CATALOG = ["bigcode/starcoder2-15b", "fastino/gliner2-pii", "google/gemma-3-12b-it", "minimaxai/minimax-m3.1-flash", "mistralai/mistral-large-4-1t-a52b",
           "moonshotai/kimi-k3.1-pro", "nvidia/ai-synthetic-video-detector", "nvidia/cosmos-reason2-8b", "nvidia/embed-qa-4", "nvidia/ising-calibration-1.5-31b",
           "nvidia/llama-3.1-nemoguard-8b-topic-control", "nvidia/llama-3.1-nemotron-safety-guard-8b-v3", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
           "nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-content-safety", "nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/riva-translate-4b-instruct-v2",
           "nvidia/nvclip", "perplexity-ai/pplx-decider-v1.3", "snowflake/arctic-embed-l", "stepfun-ai/step-5-preview", "thinkingmachines/inkling-2-mini", "z-ai/glm-5.3-flash"]
A.requests.get = lambda *a, **k: type("R", (), {"status_code": 200, "json": lambda s: {"data": [{"id": m} for m in CATALOG]}})()
ids = A.Nvidia("k").discover()
for bad in ("starcoder", "gliner", "detector", "cosmos", "embed", "ising", "nemoguard", "safety", "content-safety", "riva", "nvclip", "decider", "reasoning"):
    assert not any(bad in i for i in ids), (bad, ids)
assert ids[:3] == ["minimaxai/minimax-m3.1-flash", "nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/nemotron-3-ultra-550b-a55b"], ids
assert "mistralai/mistral-large-4-1t-a52b" in ids and "stepfun-ai/step-5-preview" in ids

# ---------- ۴) میز گرد: بعد از حدنصاب فقط grace ثانیه برای عضو کند صبر می‌کند
class P:
    def __init__(s, name, delay): s.name, s.family, s.delay, s.budget = name, name, delay, None
    def ready(s, state): return True
    def analyze(s, text, olds, terms, state, hints=""): time.sleep(s.delay); return {"importance": 4}
st = State(tempfile.mkdtemp() + "/s.json")
ai = A.AI.__new__(A.AI); ai.mode, ai.gate, ai.stats, ai._rr, ai.failed = "on", "on", {}, 0, []
ai.providers = [P("a", 0.05), P("b", 0.05), P("c", 0.05), P("slow", 6.0)]
t0 = time.monotonic(); out = ai.analyze_table("t", [], [], st, "", 0, 40.0, 0.4); dt = time.monotonic() - t0
assert sorted(n for n, _ in out) == ["a", "b", "c"] and dt < 1.5, (out, dt)                   # ۳ از ۴ جواب دادند ⇒ ۰٫۴ ثانیه صبر و ادامه
assert ai.stats.get("slow_error") == 1

# ---------- ۵) ابزار آزمون: روی خروجی ساختگی اجرا می‌شود و خط NVIDIA_MODELS می‌دهد
import nvidia_probe as NP
def fake_gen(self, text):
    if "fail/" in self.model: return 200, None
    if "ad/" in self.model or "پکیج" in text:
        return 200, {"importance": 1, "banned": False, "ad": True, "newsworthy": False, "same_event_as": 0, "adds_new_info": True}
    if "OLD 1:" in text:
        return 200, {"importance": 4, "banned": False, "ad": False, "newsworthy": True, "same_event_as": 1, "adds_new_info": False}
    return 200, {"importance": 4, "banned": False, "ad": False, "newsworthy": True, "same_event_as": 0, "adds_new_info": True}
A.OpenAICompat._generate = fake_gen
rows, good = NP.run(["good/one", "good/two", "fail/broken"], "k", pace=0, out_csv=tempfile.mkdtemp() + "/r.csv", log=lambda *a: None)
assert good == ["good/one", "good/two"] and rows[-1]["model"] == "fail/broken" and rows[-1]["valid_json"] == 0, (rows, good)
print("test_nvidia_report_fixes OK")
