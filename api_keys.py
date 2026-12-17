"""کلید API سرویس‌های هوش مصنوعی را از پنل مدیریت اضافه/حذف می‌کند (دستور /api، فقط TG_ADMIN_IDS).

- کلید با secret_box رمز می‌شود و در state.data["api_keys"] می‌ماند؛ بیرون از HMAC (مثل groups_model).
- برای هر سرویس هر تعداد کلید می‌شود افزود؛ کلیدهای ربات اول و سپس کلیدهای Secret/متغیر محیطی، به‌ترتیب تا اتمام سهمیه (keypool).
- فقط «چهار نویسه‌ی آخر» برای نمایش نگه داشته می‌شود. کلید هرگز لاگ یا در پیام نمایش داده نمی‌شود.
- کلید پیش از ذخیره زنده آزموده می‌شود؛ کلید ناسالم ذخیره نمی‌شود.
- فیلتر خبر، دستیار گروه، /ask و Embedding (semantic.py) همه همین کلیدها را می‌بینند.
"""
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
         "<code>/api</code> ← وضعیت کلیدها\n"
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


def status(state, live):
    """HTML: هر سرویس، منبع کلید (ربات/Secret/ندارد) و سالم‌بودنش. کلید کامل هرگز نمایش داده نمی‌شود."""
    keypool.bind(state)
    active = {}
    for p in (list(getattr(live, "providers", []) or [])):
        fam = type(p).__name__.lower()
        active.setdefault(fam, p)
    lines = ["<b>🔑 کلیدهای API</b>", ""]
    for name, env in PROVIDERS.items():
        keys = []                                             # (منبع، چهار نویسه، کلید خام یا None)
        for box in boxes(state, env):
            keys.append(("ربات", str(box.get("tail", ""))[-4:], _open(box, env)))
        known = {k for _, _, k in keys}
        keys += [("Secret/متغیر", k[-4:], k) for k in keypool.env_keys(env) if k not in known]
        p = active.get(name)
        run = f"✅ <code>{html.escape(p.model or '')}</code>" if p else ("❌ غیرفعال" if keys else "—")
        lines.append(f"• <b>{name}</b>: {f'{len(keys)} کلید' if keys else 'ندارد'} — {run}")
        pool = getattr(p, "pool", None) or keypool.KeyPool([k for _, _, k in keys if k])
        for i, (src, tail, raw) in enumerate(keys, 1):
            note = _describe(pool, name, raw) if raw else "ناخوانا (راز عوض شده)"
            lines.append(f"    {i}) {src} (…{html.escape(tail)}) — {note}")
    if not can_store():
        lines += ["", "⚠️ رازِ رمزنگاری در دسترس نیست (TG_API_HASH یا API_KEYS_SECRET)؛ افزودن کلید غیرفعال است."]
    lines += ["", USAGE]
    return "\n".join(lines)
