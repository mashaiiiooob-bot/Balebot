"""کلید API سرویس‌های هوش مصنوعی را از پنل مدیریت اضافه/حذف می‌کند (دستور /api، فقط TG_ADMIN_IDS).

- کلید با secret_box رمز می‌شود و در state.data["api_keys"] می‌ماند؛ بیرون از HMAC (مثل groups_model).
- برای هر سرویس هر تعداد کلید می‌شود افزود؛ کلیدهای ربات اول و سپس کلیدهای Secret/متغیر محیطی، به‌ترتیب تا اتمام سهمیه (keypool).
- فقط «چهار نویسه‌ی آخر» برای نمایش نگه داشته می‌شود. کلید هرگز لاگ یا در پیام نمایش داده نمی‌شود.
- کلید پیش از ذخیره زنده آزموده می‌شود؛ کلید ناسالم ذخیره نمی‌شود.
- فیلتر خبر، دستیار گروه، /ask و Embedding (semantic.py) همه همین کلیدها را می‌بینند.
"""
import concurrent.futures
import html
import re
import time

import ai
import keypool
import secret_box

KEY = "api_keys"
# نام کوتاه سرویس ← نام متغیر محیطی (از همان جدول ai.ORDER)
PROVIDERS = {cls.__name__.lower(): env for cls, env in ai.ORDER}
CLASSES = {cls.__name__.lower(): cls for cls, _ in ai.ORDER}
VALID = re.compile(r"^[\x21-\x7e]{8,400}$")            # نویسه‌ی قابل‌چاپِ ASCII بدون فاصله
USAGE = ("فرمت:\n"
         "<code>/api</code> ← آزمون زنده و وضعیت همه‌ی کلیدها\n"
         "<code>/api add groq کلید</code> ← افزودن (کلیدهای قبلی می‌مانند)\n"
         "<code>/api del groq</code> ← حذف همه‌ی کلیدهای رباتِ این سرویس\n"
         "<code>/api del groq 1a2b</code> ← حذف فقط کلیدی که به 1a2b ختم می‌شود\n"
         "کلید Cloudflare حساب دیگر: <code>account_id:token</code>\n"
         "سرویس‌ها: " + "، ".join(PROVIDERS) + "\n"
         "پیام حاوی کلید بلافاصله پاک می‌شود.")


def parse(text):
    """→ ("list"|"add"|"del"|"error", سرویس, کلید, علت)."""
    parts = (text or "").split()
    if len(parts) < 2:
        return "list", "", "", ""
    sub = parts[1].lower()
    if sub in ("list", "ls", "status"):
        return "list", "", "", ""
    if sub in ("add", "set") and len(parts) >= 4:
        name, key = parts[2].lower(), parts[3]
        if name not in PROVIDERS:
            return "error", name, "", "provider"
        if not VALID.match(key) or len(parts) > 4:
            return "error", name, "", "key"
        return "add", name, key, ""
    if sub in ("del", "rm", "remove") and len(parts) >= 3:
        name = parts[2].lower()
        tail = parts[3][-4:] if len(parts) > 3 else ""
        return ("del", name, tail, "") if name in PROVIDERS else ("error", name, "", "provider")
    return "error", "", "", "syntax"


def stored(state):
    d = (getattr(state, "data", None) or {}).get(KEY)
    return d if isinstance(d, dict) else {}


def can_store():
    return secret_box.available()


def boxes(state, env):
    """رکوردهای رمزشده‌ی یک سرویس (قالب قدیمیِ تک‌کلیدی هم خوانده می‌شود)."""
    rec = stored(state).get(env)
    if not isinstance(rec, dict):
        return []
    items = rec.get("keys") if "keys" in rec else [rec]
    return [b for b in items if isinstance(b, dict)] if isinstance(items, list) else []


def _open(box, env):
    try:
        return secret_box.open_(box, env)
    except secret_box.SecretError:
        return None


def put(state, name, key):
    env = PROVIDERS[name]
    box = secret_box.seal(key, env)
    box["tail"] = key[-4:]
    keep = [b for b in boxes(state, env) if _open(b, env) != key]
    state.data.setdefault(KEY, {})[env] = {"keys": keep + [box]}
    state.dirty = True
    load(state)


def drop(state, name, tail=""):
    """حذف همه‌ی کلیدهای ربات (یا فقط کلیدهای با این چهار نویسه‌ی آخر)؛ خروجی: شمار حذف‌شده."""
    env = PROVIDERS[name]
    have = boxes(state, env)
    keep = [b for b in have if tail and b.get("tail") != tail]
    if len(keep) == len(have):
        return 0
    if keep:
        state.data[KEY][env] = {"keys": keep}
    else:
        stored(state).pop(env, None)
    state.dirty = True
    load(state)
    return len(have) - len(keep)


def load(state):
    """{ENV: [کلیدهای خام]} برای ai.AI(keys=...)؛ رکورد ناخوانا (راز عوض شده/دستکاری) نادیده گرفته می‌شود."""
    out = {}
    for env in stored(state):
        if env not in PROVIDERS.values():
            continue
        found = [k for k in (_open(b, env) for b in boxes(state, env)) if k]
        if found:
            out[env] = found
    keypool.EXTRA.clear()
    keypool.EXTRA.update(out)
    return out


def apply(live, name, key, state=None):
    """(مسدودکننده/شبکه؛ در نخ جدا صدا شود) کلید تازه را تنها آزمون می‌کند و سپس سرویس را با «همه‌ی» کلیدها دوباره می‌سازد.
    key=None: فقط بازسازی (بعد از حذف). خروجی: (ok، شمار سرویس‌های سالم، علت). تنها در صورت موفقیت، `live` عوض می‌شود."""
    env = PROVIDERS[name]
    if key:
        test = ai.AI(keys={env: key}, only=[env], env=False, persist=False)
        if test.providers:
            test.init(retries=2, wait=2)
        if not test.providers:
            return False, 0, test.failed[0].probe if test.failed else "no_provider"
    bot = load(state).get(env, []) if state is not None else []
    full = ai.AI(keys={env: bot + ([key] if key else [])}, only=[env])
    if full.providers:
        full.init(retries=2, wait=2)
    if live is not None:
        live.adopt(full, CLASSES[name])
    return True, len(full.providers), ""


def _describe(pool, scope, key):
    why, until = pool.status(scope, key)
    if why == "ok":
        return "آماده"
    when = time.strftime("%H:%M UTC", time.gmtime(until))
    return f"{'رد شده' if why == 'dead' else 'سهمیه تمام'} تا {when}"


CHECK_TIMEOUT = 45.0


def all_keys(state, env):
    """[(منبع، چهار نویسه، کلید خام یا None)] به همان ترتیب مصرف."""
    out = [("ربات", str(b.get("tail", ""))[-4:], _open(b, env)) for b in boxes(state, env)]
    known = {k for _, _, k in out}
    return out + [("Secret/متغیر", k[-4:], k) for k in keypool.env_keys(env) if k not in known]


def _probe(cls, key, model, backend):
    """یک درخواست واقعی و کوچک با همین کلید. خروجی: (کد وضعیت، داده‌ی خطا، مدل، probe، تأخیر ثانیه)."""
    p = cls([key], pool=keypool.KeyPool([key], persist=False))
    p.max_out = 400                                  # مدل‌های تفکری
    t0 = time.monotonic()
    if model:                                        # همان مدلِ در حال کار
        p.model, p.backend = model, backend
        ai.Provider.init(p)
    else:
        p.init()
    code = 200 if p.probe in ("ok", "bad_json") or p.probe.startswith("slow_") else (
        int(p.probe[5:].split(":", 1)[0]) if p.probe.startswith("http_") else -1)
    return code, p._data, p.model, p.probe, time.monotonic() - t0


def check(state, live, timeout=CHECK_TIMEOUT):
    """(مسدودکننده/شبکه) همه‌ی کلیدهای همه‌ی سرویس‌ها را هم‌زمان می‌آزماید. خروجی: {(سرویس، کلید): نتیجه‌ی _probe | None}."""
    running = {}
    for p in list(getattr(live, "providers", []) or []):
        running.setdefault(type(p).__name__.lower(), p)
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=8)
    futs = {}
    for name, env in PROVIDERS.items():
        p = running.get(name)
        for _, _, key in all_keys(state, env):
            if key:
                futs[ex.submit(_probe, CLASSES[name], key, getattr(p, "model", None), getattr(p, "backend", None))] = (name, key)
    done, _ = concurrent.futures.wait(futs, timeout=timeout)
    ex.shutdown(wait=False, cancel_futures=True)
    out = {}
    for f, slot in futs.items():
        try:
            out[slot] = f.result() if f in done else None
        except Exception as exc:                     # noqa: BLE001
            msg = str(exc)
            for _, _, secret in all_keys(state, PROVIDERS[slot[0]]):
                if secret:
                    msg = msg.replace(secret, "[REDACTED]")
            out[slot] = (-1, None, None, f"{type(exc).__name__}: {msg[:160]}"[:200], 0.0)
    return out


def record(state, results):
    """نتیجه‌ی آزمون را در استخر کلیدها ثبت می‌کند (در نخ اصلی): کلید سالم آزاد و کلید تمام‌شده/ردشده کنار گذاشته می‌شود."""
    keypool.bind(state)
    for (name, key), res in results.items():
        if not res:
            continue
        pool = keypool.KeyPool([key])
        if res[0] == 200:
            pool.block(name, key, "quota", 0)
        verdict = keypool.classify(name, res[0], res[1])
        if verdict:
            pool.block(name, key, *verdict)
        pool.count(name, key)


def _verdict(name, res):
    """→ (سالم؟، متن)."""
    if res is None:
        return False, "⏱ پاسخ نداد (مهلت تمام شد)"
    code, data, _, probe, sec = res
    if code == 200:
        return True, f"✅ سالم ({sec:.1f} ثانیه)" + ("؛ کند" if probe.startswith("slow_") else "")
    verdict = keypool.classify(name, code, data)
    if verdict:
        return False, "❌ کلید رد شد" if verdict[0] == "dead" else "🔋 سهمیه‌ی روزانه/اعتبار تمام"
    if code == 429:
        return False, "⏳ محدودیت موقت (۴۲۹)"
    if code == 0:
        return False, "⚠️ خطای شبکه/مهلت"
    if probe == "no_account_id":
        return False, "❌ شناسه‌ی حساب Cloudflare پیدا نشد"
    return False, f"❌ خطا ({html.escape(probe)})"


def pages(text, limit=3800):
    """پیام بلند را از مرز خط‌ها تکه می‌کند (سقف تلگرام)."""
    out, cur = [], ""
    for line in text.split("\n"):
        if cur and len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + line
    return out + [cur]


def status(state, live, results=None):
    """HTML: هر سرویس، منبع کلید (ربات/Secret/ندارد) و سالم‌بودنش. کلید کامل هرگز نمایش داده نمی‌شود."""
    keypool.bind(state)
    active = {}
    for p in (list(getattr(live, "providers", []) or [])):
        fam = type(p).__name__.lower()
        active.setdefault(fam, p)
    lines = ["<b>🔑 کلیدهای API</b>", ""]
    if results is not None:
        good = sum(1 for (n, _), r in results.items() if _verdict(n, r)[0])
        lines[1:1] = [f"آزمون زنده {time.strftime('%H:%M:%S UTC', time.gmtime())}: {good} از {len(results)} کلید سالم"]
    for name, env in PROVIDERS.items():
        keys = all_keys(state, env)
        p = active.get(name)
        run = f"✅ <code>{html.escape(p.model or '')}</code>" if p else ("❌ غیرفعال" if keys else "—")
        lines.append(f"• <b>{name}</b>: {f'{len(keys)} کلید' if keys else 'ندارد'} — {run}")
        pool = getattr(p, "pool", None) or keypool.KeyPool([k for _, _, k in keys if k])
        for i, (src, tail, raw) in enumerate(keys, 1):
            if not raw:
                note = "ناخوانا (راز عوض شده)"
            elif results is not None and (name, raw) in results:
                note = _verdict(name, results[(name, raw)])[1]
            else:
                note = _describe(pool, name, raw)
            lines.append(f"    {i}) {src} (…{html.escape(tail)}) — {note}")
    if not can_store():
        lines += ["", "⚠️ رازِ رمزنگاری در دسترس نیست (TG_API_HASH یا API_KEYS_SECRET)؛ افزودن کلید غیرفعال است."]
    lines += ["", USAGE]
    return "\n".join(lines)
