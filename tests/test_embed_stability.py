import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import semantic, poll
from state import State

# ---------------------------------------------------------------- انتخاب ارائه‌دهنده
KEYS = {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "a", "GEMINI_API_KEY": "g"}
def mk(cf_ok=True, gem_ok=True, keys=KEYS, prefer=None, pinned=None):
    for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GEMINI_API_KEY", "EMBED_PREFER", "GEMINI_EMBED_MODEL"): os.environ.pop(k, None)
    os.environ.update(keys)
    if prefer is not None: os.environ["EMBED_PREFER"] = prefer
    if pinned is not None: os.environ["GEMINI_EMBED_MODEL"] = pinned
    e = semantic.Embedder(); e.calls = []; e.listed = 0
    def cf(texts):
        e.calls.append("cf")
        if not cf_ok: raise RuntimeError("cf_http_429")
        return [[0.1] * 1024 for _ in texts]
    def gem(texts):
        e.calls.append("gem")
        if not gem_ok: raise RuntimeError("gem_http_503")
        return [[0.2] * 1024 for _ in texts]
    def pick():
        e.listed += 1; e._gem_model = "gemini-embedding-2-preview" if not os.environ.get("GEMINI_EMBED_MODEL") else os.environ["GEMINI_EMBED_MODEL"]
        if os.environ.get("GEMINI_EMBED_MODEL"): e.listed -= 1
    e._cf, e._gem, e._pick_gem_model = cf, gem, pick
    e.init(); return e

# پیش‌فرض = رفتار قبلی: Cloudflare اول؛ Gemini فقط وقتی Cloudflare شکست بخورد
e = mk(); assert (e.provider, e.probe) == ("cloudflare", "ok") and e.calls == ["cf"] and e.model == semantic.CF_MODEL
e = mk(cf_ok=False); assert (e.provider, e.model) == ("gemini", "gemini-embedding-2-preview") and e.calls == ["cf", "gem"]
e = mk(cf_ok=False, gem_ok=False); assert e.provider is None and e.probe == "cf_http_429,gem_http_503", e.probe
e = mk(keys={"GEMINI_API_KEY": "g"}); assert e.provider == "gemini" and e.calls == ["gem"]                       # بدون کلید CF: فقط Gemini
e = mk(keys={"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "a"}, gem_ok=False); assert e.provider == "cloudflare"
e = mk(keys={}); assert e.provider is None and e.probe == "no_keys"
# EMBED_PREFER=gemini: Gemini اول و بدون صدا زدن Cloudflare؛ Cloudflare پشتیبان
e = mk(prefer="gemini"); assert e.provider == "gemini" and e.calls == ["gem"]
e = mk(prefer="gemini", gem_ok=False); assert e.provider == "cloudflare" and e.calls == ["gem", "cf"]
e = mk(prefer="gemini", cf_ok=False, gem_ok=False); assert e.provider is None and e.probe == "gem_http_503,cf_http_429"
for junk in ("", "CloudFlare", "bogus", " "):                                                                       # مقدار نامعتبر = پیش‌فرض
    assert mk(prefer=junk).provider == "cloudflare", junk
assert mk(prefer=" GEMINI ").provider == "gemini"
# قفل مدل Gemini: «کدِ واقعی» _pick_gem_model اجرا می‌شود و فقط requests.get ساختگی است
class RR:
    status_code = 200
    def json(self): return {"models": [{"name": "models/gemini-embedding-001", "supportedGenerationMethods": ["embedContent"]},
                                       {"name": "models/gemini-embedding-2-preview", "supportedGenerationMethods": ["embedContent"]},
                                       {"name": "models/text-bison", "supportedGenerationMethods": ["generateText"]}]}
_get, listing = semantic.requests.get, []
semantic.requests.get = lambda url, **kw: (listing.append(url), RR())[1]
def real_pick(env):
    for k in ("GEMINI_EMBED_MODEL",): os.environ.pop(k, None)
    if env is not None: os.environ["GEMINI_EMBED_MODEL"] = env
    del listing[:]; e = semantic.Embedder(); e.gem_key = "g"; e._pick_gem_model(); return e._gem_model, len(listing)
assert real_pick(None) == ("gemini-embedding-2-preview", 1)                       # بدون قفل: فهرست + آخرین نام به ترتیب حروف (رفتار قبلی)
assert real_pick("gemini-embedding-001") == ("gemini-embedding-001", 0)           # قفل: فهرست‌کردن اصلاً انجام نمی‌شود
assert real_pick("  gemini-embedding-001  ") == ("gemini-embedding-001", 0)       # فاصله‌ی اضافی
assert real_pick("   ") == ("gemini-embedding-2-preview", 1) and real_pick("") == ("gemini-embedding-2-preview", 1)   # خالی = بدون قفل
semantic.requests.get = lambda url, **kw: (_ for _ in ()).throw(RuntimeError("net"))
assert real_pick(None)[0] == "gemini-embedding-001"                               # خطای شبکه: همان پشتیبانِ قبلی
semantic.requests.get = _get
for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GEMINI_API_KEY", "EMBED_PREFER", "GEMINI_EMBED_MODEL"): os.environ.pop(k, None)

# ---------------------------------------------------------------- کالیبراسیونِ جدا برای هر مدل
LEG = {"0.80": [36, 80], "0.88": [9, 1]}
BM = {"gemini-x": {"0.88": [5, 0]}, "@cf/bge": {"0.86": [1, 7]}}
assert semantic.calibration_for("gemini-x", LEG, BM).b == BM["gemini-x"]                                           # داده‌ی همان مدل
assert semantic.calibration_for("@cf/bge", LEG, BM).b == BM["@cf/bge"]
c = semantic.calibration_for("brand-new", LEG, BM); assert c.b == {} and c.total() == 0                            # مدل تازه: قالب قدیمی/مدل دیگر به آن نمی‌رسد
c = semantic.calibration_for("gemini-x", LEG, {}); assert c.b == LEG                                               # مهاجرت: داده‌ی قدیمی به اولین مدل
assert semantic.calibration_for("gemini-x", None, {}).b == {} and semantic.calibration_for(None, LEG, {}).b == LEG
c = semantic.calibration_for("gemini-x", LEG, {}); c.add(0.5, True); assert LEG == {"0.80": [36, 80], "0.88": [9, 1]}     # کپی؛ ورودی دست‌نخورده
assert semantic.calibration_for("m", LEG, BM).DEFAULT == (0.80, 0.93)                                              # بدون داده: آستانه‌ی پیش‌فرض

# ---------------------------------------------------------------- ذخیره/بازیابی در poll: دو مدل هرگز داده‌ی هم را آلوده نمی‌کنند
class FE: provider, model = "gemini", "gemini-x"
_S = (dict(poll.SEM), dict(poll.CAL_STORE))
st = State(tempfile.mkdtemp() + "/s.json")
st.data["metrics"] = {"sem_cal": dict(LEG)}                                      # فایل وضعیتِ قدیمی (قبل از این تغییر)
poll.restore_metrics(st)
assert poll.CAL_STORE["legacy"] == LEG and poll.CAL_STORE["all"] == {}
poll.SEM["emb"] = FE(); poll.SEM["cal"] = semantic.calibration_for("gemini-x", poll.CAL_STORE["legacy"], poll.CAL_STORE["all"])
assert poll.SEM["cal"].b == LEG
poll.SEM["cal"].add(0.90, True)                                                  # یادگیریِ جدید روی مدل فعلی
snap = poll.cal_snapshot(); assert set(snap) == {"gemini-x"} and snap["gemini-x"]["0.90"] == [1, 0]
st.data["metrics"] = {"sem_cal": snap["gemini-x"], "sem_cal_by_model": snap}   # اجرای بعد، همان مدل
poll.restore_metrics(st); poll.SEM["cal"] = semantic.calibration_for("gemini-x", poll.CAL_STORE["legacy"], poll.CAL_STORE["all"])
assert poll.SEM["cal"].b["0.90"] == [1, 0]
class FE2: provider, model = "cloudflare", "@cf/bge"                              # اجرای بعد: ارائه‌دهنده عوض شد
poll.SEM["emb"] = FE2(); poll.SEM["cal"] = semantic.calibration_for("@cf/bge", poll.CAL_STORE["legacy"], poll.CAL_STORE["all"])
assert poll.SEM["cal"].b == {}                                                   # توزیع Gemini به BGE آلوده نشد
poll.SEM["cal"].add(0.70, False)
snap2 = poll.cal_snapshot(); assert set(snap2) == {"gemini-x", "@cf/bge"} and snap2["gemini-x"]["0.90"] == [1, 0] and snap2["@cf/bge"]["0.70"] == [0, 1]
st.data["metrics"] = {"sem_cal": snap2["@cf/bge"], "sem_cal_by_model": snap2}
poll.restore_metrics(st)
poll.SEM["emb"] = FE(); poll.SEM["cal"] = semantic.calibration_for("gemini-x", poll.CAL_STORE["legacy"], poll.CAL_STORE["all"])
assert poll.SEM["cal"].b["0.90"] == [1, 0]                                       # برگشت به Gemini: داده‌ی خودش سالم است
poll.SEM["emb"] = None; assert poll.cal_snapshot() == poll.CAL_STORE["all"]      # بدون Embedding: چیزی گم نمی‌شود
# خروجی ذخیره‌ی واقعی شامل کلید جدید و کلید قدیمی (برای برگشت‌پذیری) است
import inspect; src = inspect.getsource(poll.snapshot_metrics); assert '"sem_cal_by_model": cal_snapshot()' in src and '"sem_cal": SEM["cal"].b' in src

poll.SEM.clear(); poll.SEM.update(_S[0]); poll.CAL_STORE.clear(); poll.CAL_STORE.update(_S[1])
print("embed stability tests ok")
