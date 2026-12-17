"""تشخیص تکراری «معنایی»: Embedding چندزبانه (Cloudflare BGE‑M3 یا Gemini، رایگان) + قضاوت LLM فقط در بازه‌ی مبهم + کالیبراسیون خودکار.
- بردارها فقط در حافظه‌اند (هرگز در ریپو ذخیره نمی‌شوند)؛ بعد از ریستارت از آخرین پست‌های خود کانال دوباره ساخته می‌شوند.
- قفل مکان/عدد (dedupe.compare) همیشه veto قطعی است، چون Embedding «اصفهان» و «تبریز» را بسیار شبیه می‌بیند.
- هر خطا = برگشت به روش واژگانی (fail-open). کلیدها هرگز لاگ نمی‌شوند."""
import math
import os
import re
import time

import requests

import keypool

CF_MODEL = "@cf/baai/bge-m3"
GL = "https://generativelanguage.googleapis.com/v1beta"
WINDOW = 12 * 3600
CAP = 400
BATCH = 40

# Retry config for embedding API calls
EMBED_MAX_RETRIES = 3
EMBED_BASE_BACKOFF = 2.0  # seconds
EMBED_MAX_BACKOFF = 30.0  # seconds


def normalize(vec):
    n = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / n for x in vec]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


class Embedder:
    def __init__(self):
        self.cf_token = next(iter(keypool.collect("CLOUDFLARE_API_TOKEN")), "")
        self.cf_acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
        self.gem_key = next(iter(keypool.collect("GEMINI_API_KEY")), "")
        self._data = None
        self._pools = {}
        self.provider = None
        self.model = None
        self.dims = None
        self.probe = "no_keys"
        self._gem_model = None

    # ---------- سرویس‌ها ----------
    def _post_with_retry(self, url, json, headers, timeout, error_prefix):
        """POST with exponential backoff retry for transient errors."""
        for attempt in range(EMBED_MAX_RETRIES):
            try:
                r = requests.post(url, json=json, headers=headers, timeout=timeout)
            except requests.RequestException as exc:
                if attempt == EMBED_MAX_RETRIES - 1:
                    raise RuntimeError(f"{error_prefix}_network") from exc
                time.sleep(min(EMBED_MAX_BACKOFF, EMBED_BASE_BACKOFF * (2 ** attempt)))
                continue

            if r.status_code == 200:
                return r
            try:
                self._data = r.json()
            except Exception:                                   # noqa: BLE001
                self._data = None
            if keypool.classify(error_prefix.replace("gem", "gemini"), r.status_code, self._data):
                raise RuntimeError(f"{error_prefix}_http_{r.status_code}")      # سهمیه‌ی روزانه/کلید رد شده: تکرار بی‌فایده
            if r.status_code in (408, 429, 500, 502, 503, 504):
                if attempt == EMBED_MAX_RETRIES - 1:
                    raise RuntimeError(f"{error_prefix}_http_{r.status_code}")
                time.sleep(min(EMBED_MAX_BACKOFF, EMBED_BASE_BACKOFF * (2 ** attempt)))
                continue
            raise RuntimeError(f"{error_prefix}_http_{r.status_code}")

    def _rotating(self, env, provider, attr, call):
        """همان مدل Embedding با کلید بعدی، وقتی سهمیه‌ی کلید فعلی تمام شود."""
        keys = keypool.collect(env)
        if not keys:
            return call()
        pool = self._pools.get(env)
        if pool is None or pool.keys != keys:
            pool = self._pools[env] = keypool.KeyPool(keys)
        scope, error = f"{provider}_embed", RuntimeError(f"{provider[:3] if provider == 'gemini' else 'cf'}_http_429")
        for _ in keys:
            key = pool.current(scope)
            if key is None:
                break
            setattr(self, attr, key)
            self._data = None
            try:
                out = call()
            except RuntimeError as exc:
                error, m = exc, re.search(r"_http_(\d+)$", str(exc))
                if m and pool.report(provider, scope, key, int(m.group(1)), self._data):
                    continue
                raise
            pool.count(scope, key)
            pool.report(provider, scope, key, 200)
            return out
        raise error

    def _cf(self, texts):
        return self._rotating("CLOUDFLARE_API_TOKEN", "cloudflare", "cf_token", lambda: self._cf_once(texts))

    def _gem(self, texts):
        return self._rotating("GEMINI_API_KEY", "gemini", "gem_key", lambda: self._gem_once(texts))

    def _cf_once(self, texts):
        acct, token = keypool.cloudflare_auth(self.cf_token)
        url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{CF_MODEL}"
        r = self._post_with_retry(url, json={"text": texts}, headers={"Authorization": f"Bearer {token}"}, timeout=30, error_prefix="cf")
        data = r.json()
        vecs = (data.get("result") or {}).get("data")
        if not vecs or len(vecs) != len(texts):
            raise RuntimeError("cf_bad_payload")
        return vecs

    def _gem_once(self, texts):
        extra = {"outputDimensionality": 1024} if "gemini-embedding" in (self._gem_model or "") else {}   # سازگار با ستون vector(1024)
        body = {"requests": [{"model": f"models/{self._gem_model}", "content": {"parts": [{"text": t}]},
                              "taskType": "SEMANTIC_SIMILARITY", **extra} for t in texts]}
        r = self._post_with_retry(f"{GL}/models/{self._gem_model}:batchEmbedContents", json=body,
                                  headers={"x-goog-api-key": self.gem_key}, timeout=30, error_prefix="gem")
        embs = r.json().get("embeddings")
        if not embs or len(embs) != len(texts):
            raise RuntimeError("gem_bad_payload")
        return [e["values"] for e in embs]

    def _pick_gem_model(self):
        pinned = os.environ.get("GEMINI_EMBED_MODEL", "").strip()
        if pinned:                  # مدل قفل‌شده: با انتشار مدل تازه‌ی Google بی‌صدا عوض نمی‌شود (بردار مدل‌ها قابل‌مقایسه نیست)
            self._gem_model = pinned
            return
        for attempt in range(EMBED_MAX_RETRIES):
            try:
                r = requests.get(f"{GL}/models?pageSize=200", headers={"x-goog-api-key": self.gem_key}, timeout=20)
                if r.status_code == 200:
                    names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                             if "embedding" in m["name"] and "embedContent" in m.get("supportedGenerationMethods", [])]
                    self._gem_model = sorted(names)[-1] if names else "gemini-embedding-001"
                    return
            except Exception:
                pass
            if attempt < EMBED_MAX_RETRIES - 1:
                time.sleep(min(EMBED_MAX_BACKOFF, EMBED_BASE_BACKOFF * (2 ** attempt)))
        self._gem_model = "gemini-embedding-001"

    def _try(self, name):
        """None = موفق (provider ست شد)؛ "" = کلید نیست (رد شد)؛ وگرنه متن خطا."""
        if name == "cloudflare":
            if not (self.cf_token and keypool.cloudflare_auth(self.cf_token)[0]):
                return ""
            try:
                v = self._cf(["آزمایش"])
                self.provider, self.model, self.dims, self.probe = "cloudflare", CF_MODEL, len(v[0]), "ok"
                return None
            except Exception as exc:
                return str(exc)[:20] if str(exc).startswith("cf_") else type(exc).__name__
        if not self.gem_key:
            return ""
        self._pick_gem_model()
        try:
            v = self._gem(["آزمایش"])
            self.provider, self.model, self.dims, self.probe = "gemini", self._gem_model, len(v[0]), "ok"
            return None
        except Exception as exc:
            return str(exc)[:20] if str(exc).startswith("gem_") else type(exc).__name__

    def init(self):
        """ارائه‌دهنده‌ی Embedding. EMBED_PREFER=cloudflare (پیش‌فرض) | gemini تعیین می‌کند کدام اول امتحان شود؛ دیگری پشتیبان است.
        هر جابه‌جاییِ مدل حافظه‌ی چندروزه را تکه‌تکه می‌کند (بردار مدل‌ها قابل‌مقایسه نیست)؛ پس مدلِ پایدارتر را ترجیح بدهید."""
        prefer = os.environ.get("EMBED_PREFER", "").strip().lower()
        order = ("gemini", "cloudflare") if prefer == "gemini" else ("cloudflare", "gemini")
        errors = []
        for name in order:
            err = self._try(name)
            if err is None:
                return
            if err:
                errors.append(err)
        self.probe = ",".join(errors) or "no_keys"

    def embed(self, texts):
        """لیست بردارِ نرمال‌شده یا None (خطا). متن‌ها به دسته‌های کوچک تقسیم می‌شوند."""
        if not self.provider:
            return None
        out = []
        try:
            for i in range(0, len(texts), BATCH):
                chunk = [t[:1500] for t in texts[i:i + BATCH]]
                vecs = self._cf(chunk) if self.provider == "cloudflare" else self._gem(chunk)
                out.extend(normalize(v) for v in vecs)
            return out
        except Exception:
            return None


class Calibrator:
    """از جفت‌های (شباهت، قضاوت LLM) آستانه‌ها را خودکار تنظیم می‌کند: بالاتر از t_high قطعاً تکراری، پایین‌تر از t_low قطعاً جدید."""
    DEFAULT = (0.80, 0.93)
    STEP = 0.02

    def __init__(self, data=None):
        self.b = {k: list(v) for k, v in (data or {}).items()}

    def _key(self, cos):
        return f"{math.floor(cos / self.STEP) * self.STEP:.2f}"

    def add(self, cos, dup):
        rec = self.b.setdefault(self._key(cos), [0, 0])
        rec[0 if dup else 1] += 1

    def thresholds(self):
        lo, hi = self.DEFAULT
        keys = sorted(self.b, key=float)
        # t_high: کوچک‌ترین ناحیه‌ی «بالا» که ≥۹۰٪ نمونه‌هایش «تکراری» باشد (حداقل ۱۰ نمونه)
        d = n = 0
        for k in reversed(keys):
            d += self.b[k][0]; n += sum(self.b[k])
            if n >= 10 and d / n >= 0.9:
                hi = float(k)
            elif n >= 10 and d / n < 0.8:
                break
        # t_low: بزرگ‌ترین ناحیه‌ی «پایین» که ≤۵٪ نمونه‌هایش «تکراری» باشد
        d = n = 0
        for k in keys:
            d += self.b[k][0]; n += sum(self.b[k])
            if n >= 10 and d / n <= 0.05:
                lo = float(k) + self.STEP
            elif n >= 10 and d / n > 0.15:
                break
        lo = min(max(lo, 0.6), 0.9)
        hi = min(max(hi, lo + 0.03), 0.99)
        return round(lo, 2), round(hi, 2)

    def total(self):
        return sum(sum(v) for v in self.b.values())


def calibration_for(model, legacy, by_model):
    """آستانه‌های شباهت به توزیع «همان مدل» وابسته‌اند (BGE-M3 و Gemini توزیع cosine متفاوتی دارند)؛ پس کالیبراسیون برای هر مدل جداست.
    مهاجرت: اگر هنوز هیچ کالیبراسیونِ مدل‌به‌مدل ذخیره نشده، داده‌ی قالب قدیمی به اولین مدلی که بالا بیاید می‌رسد (رفتار فعلی حفظ شود)."""
    by_model = by_model or {}
    if model and model in by_model:
        return Calibrator(by_model[model])
    if not by_model and legacy:
        return Calibrator(legacy)
    return Calibrator()


class Memory:
    """حافظه‌ی معنایی پیام‌های ارسال‌شده‌ی اخیر (فقط در RAM)."""

    def __init__(self):
        self.items = []   # {"v","text","t","sig"}

    def prune(self, now):
        self.items = [e for e in self.items if now - e["t"] <= WINDOW][-CAP:]

    def add(self, vec, text, sig, now=None):
        now = now or time.time()
        self.items.append({"v": vec, "text": text[:700], "t": now, "sig": sig})
        self.prune(now)

    def warm(self):
        return len(self.items) >= 30

    def linked(self, vec, sig, now, compare, ctx, thr, window_s, hops=2, cap=12):
        """هم‌ماجراها: پیام‌های ارسال‌شده‌ی اخیر که (تا `hops` پله، زنجیره‌ای) به این پیام وصل‌اند. اتصال = شباهت ≥ thr و بدون قفل مکان/عدد.
        ماجراها زنجیره‌ای رشد می‌کنند (الف~ب، ب~ج ولی الف≁ج)، پس فقط همسایه‌ی مستقیم کافی نیست؛ سقف پله/اندازه از رانش جلوگیری می‌کند."""
        live = [e for e in self.items if now - e["t"] <= window_s]
        sg = lambda e: {"w": e["sig"]["w"], "n": e["sig"]["n"], "p": e["sig"].get("p", [])}
        comp = [e for e in live if cosine(vec, e["v"]) >= thr and not compare(sig, sg(e), ctx)["conflict"]]
        comp.sort(key=lambda e: -cosine(vec, e["v"]))      # سقف از شبیه‌ترین‌ها شروع می‌شود
        comp = comp[:cap]
        seen = {id(e) for e in comp}
        frontier = list(comp)
        for _ in range(max(0, hops - 1)):
            nxt = []
            for cur in frontier:
                for e in live:
                    if id(e) in seen or len(comp) >= cap:
                        continue
                    if cosine(cur["v"], e["v"]) >= thr and not compare(sg(cur), sg(e), ctx)["conflict"]:
                        seen.add(id(e)); comp.append(e); nxt.append(e)
            frontier = nxt
        return comp

    def top(self, vec, sig, now, compare, ctx, k=3):
        """نزدیک‌ترین‌ها به‌جز آن‌هایی که قفل مکان/عدد دارند. خروجی: [(cos, entry)]"""
        out = []
        for e in self.items:
            if now - e["t"] > WINDOW:
                continue
            c = compare(sig, {"w": e["sig"]["w"], "n": e["sig"]["n"], "p": e["sig"].get("p", [])}, ctx)
            if c["conflict"]:
                continue   # مکان یا عدد متفاوت = واقعه‌ی دیگر (veto قطعی)
            out.append((cosine(vec, e["v"]), e))
        out.sort(key=lambda x: -x[0])
        return out[:k]
