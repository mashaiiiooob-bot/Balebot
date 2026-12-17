"""کلید API سرویس‌های هوش مصنوعی را از پنل مدیریت اضافه/حذف می‌کند (دستور /api، فقط TG_ADMIN_IDS).

- کلید با secret_box رمز می‌شود و در state.data["api_keys"] می‌ماند؛ بیرون از HMAC (مثل groups_model).
- کلیدِ اضافه‌شده از ربات بر Secret/متغیر محیطیِ همان سرویس اولویت دارد؛ حذفش به Secret برمی‌گردد.
- فقط «چهار نویسه‌ی آخر» برای نمایش نگه داشته می‌شود. کلید هرگز لاگ یا در پیام نمایش داده نمی‌شود.
- کلید پیش از ذخیره زنده آزموده می‌شود؛ کلید ناسالم ذخیره نمی‌شود.
- فقط مسیرهای ai.AI (فیلتر خبر، دستیار گروه، /ask) این کلید را می‌بینند؛ semantic.py کلیدهای خودش را از env می‌خواند.
"""
import html
import re

import ai
import secret_box

KEY = "api_keys"
# نام کوتاه سرویس ← نام متغیر محیطی (از همان جدول ai.ORDER)
PROVIDERS = {cls.__name__.lower(): env for cls, env in ai.ORDER}
CLASSES = {cls.__name__.lower(): cls for cls, _ in ai.ORDER}
VALID = re.compile(r"^[\x21-\x7e]{8,400}$")            # نویسه‌ی قابل‌چاپِ ASCII بدون فاصله
USAGE = ("فرمت:\n"
         "<code>/api</code> ← وضعیت کلیدها\n"
         "<code>/api add groq کلید</code> ← افزودن یا جایگزینی\n"
         "<code>/api del groq</code> ← حذف (برگشت به Secret)\n"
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
        return ("del", name, "", "") if name in PROVIDERS else ("error", name, "", "provider")
    return "error", "", "", "syntax"


def stored(state):
    d = (getattr(state, "data", None) or {}).get(KEY)
    return d if isinstance(d, dict) else {}


def can_store():
    return secret_box.available()


def put(state, name, key):
    env = PROVIDERS[name]
    box = secret_box.seal(key, env)
    box["tail"] = key[-4:]
    state.data.setdefault(KEY, {})[env] = box
    state.dirty = True


def drop(state, name):
    had = stored(state).pop(PROVIDERS[name], None) is not None
    if had:
        state.dirty = True
    return had


def load(state):
    """{ENV: کلیدِ خام} برای ai.AI(keys=...)؛ رکورد ناخوانا (راز عوض شده/دستکاری) نادیده گرفته می‌شود."""
    out = {}
    for env, box in stored(state).items():
        if env not in PROVIDERS.values():
            continue
        try:
            out[env] = secret_box.open_(box, env)
        except secret_box.SecretError:
            continue
    return out


def apply(live, name, key):
    """(مسدودکننده/شبکه؛ در نخ جدا صدا شود) سرویس را با key (یا فقط با env اگر key=None) دوباره می‌سازد و آزمون می‌کند.
    خروجی: (ok، شمار سرویس‌های سالم، علت). تنها در صورت ok، `live` (ai.AI فعال) عوض می‌شود."""
    env = PROVIDERS[name]
    tmp = ai.AI(keys={env: key} if key else None, only=[env])
    if tmp.providers:
        tmp.init(retries=2, wait=2)
    if key and not tmp.providers:
        reason = tmp.failed[0].probe if tmp.failed else "no_provider"
        return False, 0, reason
    if live is not None:
        live.adopt(tmp, CLASSES[name])
    return True, len(tmp.providers), ""


def status(state, live):
    """HTML: هر سرویس، منبع کلید (ربات/Secret/ندارد) و سالم‌بودنش. کلید کامل هرگز نمایش داده نمی‌شود."""
    st = stored(state)
    import os
    active = {}
    for p in (list(getattr(live, "providers", []) or [])):
        fam = type(p).__name__.lower()
        active.setdefault(fam, p)
    lines = ["<b>🔑 کلیدهای API</b>", ""]
    for name, env in PROVIDERS.items():
        box = st.get(env)
        if isinstance(box, dict) and box.get("tail"):
            src = f"ربات (…{html.escape(str(box['tail'])[-4:])})"
        elif os.environ.get(env, "").strip():
            src = "Secret/متغیر"
        else:
            src = "ندارد"
        p = active.get(name)
        run = f"✅ <code>{html.escape(p.model or '')}</code>" if p else ("❌ غیرفعال" if src != "ندارد" else "—")
        lines.append(f"• <b>{name}</b>: {src} — {run}")
    if not can_store():
        lines += ["", "⚠️ رازِ رمزنگاری در دسترس نیست (TG_API_HASH یا API_KEYS_SECRET)؛ افزودن کلید غیرفعال است."]
    lines += ["", USAGE]
    return "\n".join(lines)
