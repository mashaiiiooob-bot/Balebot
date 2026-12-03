"""یادگیری خودکارِ امضا/زیرنویسِ هر منبع.

منبع‌ها زیر پیام‌هایشان یک خطِ ثابت می‌چسبانند (نامِ کانال، «دوستاتو خبردار کن»، یادداشتِ بازنشر، ...). هر خطِ «آخر» که در پیام‌های
«متفاوتِ» یک منبع بارها تکرار شود، امضای آن منبع است و از پیام‌های بعدی حذف می‌شود؛ بدون نیاز به ثبتِ دستیِ هر منبع/عبارت.

حریم خصوصی: شاخه‌ی state عمومی است؛ فقط «هشِ» خط‌ها (و هشِ بدنه‌ها) ذخیره می‌شود، هرگز متن (وگرنه نامِ منبع در فایل عمومی می‌افتاد).
تنظیم: TAIL_LEARN=off خاموش می‌کند؛ TAIL_LEARN_MIN (پیش‌فرض ۳) = حداقلِ پیام‌های «متفاوت» برای یادگرفتن.
"""
import hashlib
import os
import re
import time

from cleaner import _norm

MAX_CHARS, MAX_WORDS = 140, 14          # امضا کوتاه است؛ جمله‌ی خبری بلند هرگز «امضا» نمی‌شود
MAX_PER_SRC, KEEP_BODIES = 30, 4        # سقفِ حافظه (state.json به شاخه‌ی state commit می‌شود)
FORGET_AFTER = 14 * 86400
_NON = re.compile(r"[\W_]+", re.U)
_DIGITS = re.compile(r"\d+")


def enabled():
    return os.environ.get("TAIL_LEARN", "on").strip().lower() not in ("off", "0", "false", "no", "خاموش")


def min_bodies():
    try:
        return max(2, min(10, int(os.environ.get("TAIL_LEARN_MIN", "") or 3)))
    except ValueError:
        return 3


def _h(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def _line_key(line):
    """خطِ «امضا» → کلید پایدار: ي/ك نرمال، عدد → #، نماد/فاصله حذف («تأخیر ۱۲۰ ثانیه» و «۶۰ ثانیه» یکی می‌شوند)."""
    t = _DIGITS.sub("#", _norm(line).lower())
    return _NON.sub(" ", t).strip()


def _body_key(text):
    """«بدنه» → کلیدِ تمایز بین پیام‌ها. عددها عمداً حفظ می‌شوند: «۳ مصدوم» و «۵ کشته» دو پیامِ «متفاوت»‌اند؛
    اگر عدد حذف شود، پیام‌هایی که فقط در عدد فرق دارند یکی حساب می‌شوند و امضا هرگز یاد گرفته نمی‌شود."""
    return _NON.sub(" ", _norm(text).lower()).strip()


def _split(text):
    lines = (text or "").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def _eligible(line):
    s = line.strip()
    return bool(s) and len(s) <= MAX_CHARS and len(s.split()) <= MAX_WORDS and bool(_line_key(s))


def process(state, src, text, now=None):
    """text را برمی‌گرداند با امضاهای یادگرفته‌شده‌ی «همین منبع» حذف‌شده؛ و همزمان از همین پیام یاد می‌گیرد.
    خروجی: (متن، تعدادِ خط‌های حذف‌شده)."""
    if not enabled() or not text or not src:
        return text, 0
    now = now or time.time()
    store = state.data.setdefault("tail_learn", {}).setdefault(src, {})
    lines = _split(text)
    removed = 0
    # ۱) یادگیری: از «دو خطِ آخر» (امضاهای دوخطی هم یاد گرفته شوند)؛ فقط وقتی «بدنه‌ای» جلوی خط هست (پیامِ تک‌خطی امضا نیست)
    for depth in (1, 2):
        if len(lines) < depth + 1:
            break
        cand = lines[-depth]
        if not cand.strip():
            continue
        if not _eligible(cand):
            break                                               # خطِ بلند/خبری: بالاترش هم امضا نیست
        body = _h(_body_key("\n".join(lines[:-depth])))
        rec = store.setdefault(_h(_line_key(cand)), {"b": [], "t": now, "L": 0})
        if body not in rec["b"]:
            rec["b"] = (rec["b"] + [body])[-KEEP_BODIES:]
            rec["n"] = rec.get("n", 0) + 1
        rec["t"] = now
        if not rec["L"] and rec.get("n", 0) >= min_bodies():
            rec["L"] = 1
        state.dirty = True
    # ۲) حذف: از انتها، حداکثر ۲ خط، فقط خط‌هایی که برای «همین منبع» یاد گرفته شده‌اند
    while lines and removed < 2:
        last = lines[-1]
        if not _eligible(last):
            break
        rec = store.get(_h(_line_key(last)))
        if not rec or not rec["L"]:
            break
        lines.pop()
        removed += 1
        while lines and not lines[-1].strip():
            lines.pop()
    if removed:
        state.dirty = True
    _prune(store, now)
    return "\n".join(lines).strip(), removed


def _prune(store, now):
    stale = [h for h, r in store.items() if now - r.get("t", 0) > FORGET_AFTER]
    for h in stale:
        del store[h]
    if len(store) > MAX_PER_SRC:                                   # اول یادگرفته‌نشده‌های قدیمی؛ امضاهای یادگرفته‌شده را نگه می‌داریم
        for h, _ in sorted(store.items(), key=lambda kv: (kv[1].get("L", 0), kv[1].get("t", 0)))[: len(store) - MAX_PER_SRC]:
            del store[h]


def stats(state):
    """شمارنده‌ها برای وضعیت (بدون هیچ متن/هش): تعداد منبع‌ها و امضاهای یادگرفته‌شده."""
    d = state.data.get("tail_learn") or {}
    return {"sources": len(d), "learned": sum(1 for s in d.values() for r in s.values() if r.get("L"))}
