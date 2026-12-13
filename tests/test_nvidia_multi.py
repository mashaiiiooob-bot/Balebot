import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ai as A
from state import State

for k in ("NVIDIA_MODEL", "NVIDIA_MODELS", "NVIDIA_MODELS_MAX", "NVIDIA_MULTI", "NVIDIA_RPM"): os.environ.pop(k, None)
CATALOG = ["meta/llama-3.3-70b-instruct", "nvidia/llama-3.1-nemotron-70b-instruct", "qwen/qwen2.5-72b-instruct", "mistralai/mixtral-8x22b-instruct-v0.1",
           "google/gemma-2-27b-it", "meta/llama-3.1-8b-instruct",
           "nvidia/nv-embedqa-e5-v5", "nvidia/llama-3.2-nv-embedqa-1b-v2", "meta/llama-3.2-90b-vision-instruct", "nvidia/nemoguard-8b-content-safety",
           "nvidia/nemotron-4-340b-reward", "meta/codellama-70b", "nvidia/parakeet-ctc", "baai/bge-m3"]
A.requests.get = lambda *a, **k: type("R", (), {"status_code": 200, "json": lambda s: {"data": [{"id": m} for m in CATALOG]}})()
used_models = []
def fake_gen(self, text):
    used_models.append(self.model); return 200, {"banned": False, "ad": False, "importance": 4}
A.OpenAICompat._generate = fake_gen
st = State(tempfile.mkdtemp() + "/s.json")

# ---- کشف: فقط مدل‌های چت، رتبه‌بندی‌شده؛ embedding/vision/guard/reward/code/صوت کنار می‌روند
base = A.Nvidia("k")
ids = base.discover()
assert ids[0] == "meta/llama-3.3-70b-instruct" and len(ids) == 6, ids
for bad in ("embed", "vision", "guard", "safety", "reward", "codellama", "parakeet", "bge"):
    assert not any(bad in i for i in ids), (bad, ids)
os.environ["NVIDIA_MODELS_MAX"] = "3"; assert len(A.Nvidia("k").discover()) == 3; os.environ.pop("NVIDIA_MODELS_MAX")
os.environ["NVIDIA_MODELS"] = "a/x, b/y\nc/z"; assert A.Nvidia("k").discover() == ["a/x", "b/y", "c/z"]; os.environ.pop("NVIDIA_MODELS")

# ---- AI.init: هر مدل یک سرویس، سقف نرخ مشترک
os.environ["NVIDIA_API_KEY"] = "k"; os.environ["AI_MODE"] = "on"
ai = A.AI(); ai.init()
nv = [p for p in ai.providers if p.family == "nvidia"]
assert len(nv) == 6 and len({p.name for p in nv}) == 6 and len({id(p.budget) for p in nv}) == 1
assert all(p.ok and p.model_fixed for p in nv)
used_models.clear(); nv[0].budget.win.clear()

# ---- چرخش: چند فراخوانی متوالی روی مدل‌های مختلف می‌رود
for p in nv: p.min_interval = 0.0
seen = []
for _ in range(12):
    r = ai.judge_gate("متن", ["x"], st)
    seen.append(ai.providers[0].name)  # فقط برای اجرا؛ مدل‌های استفاده‌شده در used_models
assert len(set(used_models)) == 6 and len(used_models) == 12, (set(used_models), len(used_models))   # هر فراخوانی فقط یک مدل؛ ۱۲ فراخوانی روی هر ۶ مدل

# ---- نظر دوم: مدلِ دیگر (exclude اولی)
A.Provider.analyze = lambda self, text, olds, terms, state: ({"m": self.model}, )
res1, first = ai.analyze("t", [], [], st)
res2, second = ai.analyze("t", [], [], st, exclude=(first,))
assert first != second and res1 != res2

# ---- سقف مشترک: مجموع همه‌ی مدل‌ها از ۳۸ در دقیقه بیشتر نمی‌شود
nv[0].budget.win.clear()
n = 0
while any(p.ready(st) for p in nv) and n < 200:
    p = next(p for p in nv if p.ready(st)); p._run("x"); n += 1
assert n == 38, n
assert not any(p.ready(st) for p in nv)

# ---- ۴۲۹ روی یک مدل: بقیه هم کوتاه صبر می‌کنند
nv[0].budget.win.clear(); nv[0].budget.blocked_until = 0.0
nv[2]._retry_hint = 5.0; nv[2]._block_after_429()
assert not nv[0].ready(st) and nv[0].budget.blocked_until > 0

# ---- خاموش کردن: NVIDIA_MODEL یا NVIDIA_MULTI=off ⇒ فقط یک مدل
for k, v in (("NVIDIA_MULTI", "off"), ("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct")):
    os.environ[k] = v; one = A.AI(); one.init()
    assert [p.family for p in one.providers].count("nvidia") == 1, k
    os.environ.pop(k)
print("test_nvidia_multi OK")
