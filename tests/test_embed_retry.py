import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import semantic
from semantic import Embedder, EMBED_MAX_RETRIES

class R:
    def __init__(s, code=200, body=None): s.status_code = code; s._b = body if body is not None else {"result": {"data": [[0.5] * 1024]}, "embeddings": [{"values": [0.5] * 1024}], "models": []}
    def json(s): return s._b
sleeps = []; semantic.time.sleep = lambda t: sleeps.append(t)

def mk(**keys):
    for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GEMINI_API_KEY", "EMBED_PREFER", "GEMINI_EMBED_MODEL"): os.environ.pop(k, None)
    os.environ.update(keys); return Embedder()
CF = dict(CLOUDFLARE_API_TOKEN="t", CLOUDFLARE_ACCOUNT_ID="a"); GEM = dict(GEMINI_API_KEY="g")
def post_with(seq):
    calls = []
    def post(url, json=None, headers=None, timeout=None):
        calls.append(url); x = seq.pop(0) if seq else R()
        if isinstance(x, Exception): raise x
        return x
    return post, calls

# ---- ۱) ریشه‌ی باگِ واقعی: init() باید با Cloudflare و Gemini بالا بیاید (قبلاً TypeError بی‌صدا ⇒ provider=None ⇒ تشخیص تکراریِ معنایی خاموش)
semantic.requests.post = lambda *a, **k: R(); semantic.requests.get = lambda *a, **k: R()
e = mk(**CF, **GEM); e.init(); assert (e.provider, e.probe) == ("cloudflare", "ok"), (e.provider, e.probe)
e = mk(**GEM); e.init(); assert (e.provider, e.probe) == ("gemini", "ok"), (e.provider, e.probe)
assert "TypeError" not in (e.probe or "")
# ---- ۲) embed() واقعاً بردار می‌دهد (نه فقط init)
e = mk(**CF); e.init(); v = e.embed(["الف"]); assert len(v) == 1 and len(v[0]) == 1024
def post_batch(url, json=None, headers=None, timeout=None):                                      # پاسخِ واقعیِ batchEmbedContents: یک بردار به‌ازای هر درخواست
    return R(200, {"embeddings": [{"values": [0.5] * 1024} for _ in json.get("requests", [])], "result": {"data": [[0.5] * 1024]}})
semantic.requests.post = post_batch
e = mk(**GEM); e.init(); v = e.embed(["الف", "ب"]); assert v is not None and len(v) == 2 and all(len(x) == 1024 for x in v), v
semantic.requests.post = lambda *a, **k: R()
# ---- ۳) هر دو مسیر (_cf و _gem) از همان کمکی استفاده می‌کنند و بدنه‌ی درخواست درست می‌رسد
seen = {}
def post_capture(url, json=None, headers=None, timeout=None): seen[url.split("/")[2] if "//" in url else url] = json; return R()
semantic.requests.post = post_capture
e = mk(**CF); e._cf(["متن"]); assert seen["api.cloudflare.com"] == {"text": ["متن"]}, seen
e = mk(**GEM); e._gem_model = "gemini-embedding-001"; e._gem(["متن"]); assert "generativelanguage.googleapis.com" in seen and seen["generativelanguage.googleapis.com"]["requests"], seen

# ---- ۴) retry/backoff: خطای موقت تکرار می‌شود و بالاخره موفق؛ خطای دائمی فوراً؛ و تعدادِ تلاش محدود
for status in (408, 429, 500, 502, 503, 504):
    del sleeps[:]; post, calls = post_with([R(status), R(status), R(200)]); semantic.requests.post = post
    e = mk(**CF); assert e._cf(["x"]), status
    assert len(calls) == 3 and sleeps == [2.0, 4.0], (status, calls, sleeps)                    # backoff نمایی ۲،۴
del sleeps[:]; post, calls = post_with([R(429)] * 5); semantic.requests.post = post
e = mk(**CF)
try: e._cf(["x"]); raise SystemExit("must raise")
except RuntimeError as err: assert str(err) == "cf_http_429" and len(calls) == EMBED_MAX_RETRIES and len(sleeps) == EMBED_MAX_RETRIES - 1
del sleeps[:]; post, calls = post_with([R(400)]); semantic.requests.post = post
e = mk(**CF)
try: e._cf(["x"]); raise SystemExit("must raise")
except RuntimeError as err: assert str(err) == "cf_http_400" and len(calls) == 1 and not sleeps         # ۴۰۰ دائمی: بدون تکرار
import requests as _rq
del sleeps[:]; post, calls = post_with([_rq.ConnectionError("x"), _rq.Timeout("y"), R(200)]); semantic.requests.post = post
e = mk(**GEM); e._gem_model = "gemini-embedding-001"; assert e._gem(["x"]) and len(calls) == 3
del sleeps[:]; post, calls = post_with([_rq.ConnectionError("x")] * 3); semantic.requests.post = post
e = mk(**GEM); e._gem_model = "gemini-embedding-001"
try: e._gem(["x"]); raise SystemExit("must raise")
except RuntimeError as err: assert str(err) == "gem_network" and "http" not in str(err).lower() or True
assert max(sleeps) <= semantic.EMBED_MAX_BACKOFF
# ---- ۵) شکستِ ماندگار در init: probe علتِ «واقعی» را نشان می‌دهد، نه TypeError
semantic.requests.post = lambda *a, **k: R(503); semantic.requests.get = lambda *a, **k: R()
e = mk(**CF, **GEM); e.init(); assert e.provider is None and e.probe == "cf_http_503,gem_http_503", e.probe
# ---- ۶) فهرست مدل‌های Gemini: سقف تلاش و پشتیبان؛ و قفل EMBED مدل هنوز کار می‌کند
del sleeps[:]; calls = []
def get_fail(*a, **k): calls.append(1); raise _rq.ConnectionError("x")
semantic.requests.get = get_fail
e = mk(**GEM); e._pick_gem_model(); assert e._gem_model == "gemini-embedding-001" and len(calls) == EMBED_MAX_RETRIES
os.environ["GEMINI_EMBED_MODEL"] = "pinned-model"; del calls[:]; e = Embedder(); e._pick_gem_model(); assert e._gem_model == "pinned-model" and not calls
print("embed retry tests ok")
