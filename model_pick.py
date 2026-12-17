"""انتخاب مدل هوش مصنوعیِ چت گروه از پنل مدیریت (دستور /model، فقط ادمین‌ها).

- انتخاب در state.data["groups_model"] = {"order": [...], "only": bool} ذخیره می‌شود و بین اجراها می‌ماند.
  عمداً در فهرست HMAC نیست (مثل ledger)، تا برگشت به نسخه‌ی قدیمی کد، state را دور نیندازد.
- بدون انتخاب ادمین، ترتیب پیش‌فرض (groups.ORDER / متغیر GROUPS_MODEL_ORDER) می‌ماند.
- حالت عادی: مدل‌های انتخابی اول امتحان می‌شوند و بقیه پشتیبان‌اند. حالت only: فقط همان مدل‌ها؛ اگر خراب یا پر بودند، پاسخی داده نمی‌شود.
"""
import html
import re

import ask

KEY = "groups_model"
RESET = {"auto", "default", "reset", "پیش‌فرض", "خودکار"}
USAGE = ("فرمت:\n"
         "<code>/model</code> ← نمایش وضعیت\n"
         "<code>/model groq</code> ← groq اول، بقیه پشتیبان\n"
         "<code>/model gemini,groq</code> ← ترتیب دلخواه\n"
         "<code>/model gemini only</code> ← فقط همین (بدون پشتیبان)\n"
         "<code>/model auto</code> ← برگشت به پیش‌فرض\n"
         "مدل‌ها: " + "، ".join(ask.NAMES))


def parse(text):
    """«/model gemini,groq only» ← ("show"|"reset"|"set"|"error", names, only)."""
    parts = (text or "").split(None, 1)
    args = parts[1].strip().lower() if len(parts) > 1 else ""
    if not args:
        return "show", [], False
    if args in RESET:
        return "reset", [], False
    tokens = [t for t in re.split(r"[\s,،;]+", args) if t]
    only = "only" in tokens or "فقط" in tokens
    names = []
    for t in tokens:
        if t in ("only", "فقط"):
            continue
        if t not in ask.NAMES:
            return "error", [t], False
        if t not in names:
            names.append(t)
    return ("set", names, only) if names else ("error", [], False)


def get(state):
    """انتخاب ذخیره‌شده؛ ساختار خراب = بدون انتخاب."""
    cfg = (getattr(state, "data", None) or {}).get(KEY)
    if not isinstance(cfg, dict):
        return [], False
    names = [n for n in cfg.get("order", []) if n in ask.NAMES] if isinstance(cfg.get("order"), list) else []
    return names, bool(cfg.get("only")) and bool(names)


def save(state, names, only):
    if names:
        state.data[KEY] = {"order": list(names), "only": bool(only)}
    else:
        state.data.pop(KEY, None)
    state.dirty = True


def order(state, default):
    """(فهرست نام‌ها به ترتیب امتحان، فقط-همین؟) برای groups.llm."""
    picked, only = get(state)
    if only:
        return picked, True
    return picked + [n for n in default if n not in picked], False


def status(state, providers, default, last_ok=None):
    """متن HTML وضعیت: انتخاب فعلی، ترتیب مؤثر و فعال‌بودن هر مدل."""
    picked, only = get(state)
    names, _ = order(state, default)
    lines = ["<b>🤖 مدل چت گروه</b>",
             ("انتخاب شما: <code>" + html.escape(", ".join(picked)) + "</code>" + (" — فقط همین (بدون پشتیبان)" if only else " (بقیه پشتیبان)"))
             if picked else "انتخاب شما: ندارد (ترتیب پیش‌فرض)", ""]
    for i, n in enumerate(names, 1):
        p = ask._match(n, providers)
        lines.append(f"{i}. {'✅' if p else '❌'} <b>{html.escape(n)}</b>"
                     + (f" <code>{html.escape(p.model or '')}</code>" if p and p.model else "" if p else " — غیرفعال (کلید یا مدل در دسترس نیست)"))
    if last_ok:
        lines += ["", f"آخرین پاسخ موفق: <code>{html.escape(last_ok)}</code>"]
    lines += ["", USAGE]
    return "\n".join(lines)
