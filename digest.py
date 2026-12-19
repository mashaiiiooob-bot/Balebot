"""مرور دوره‌ای خبرهای مهم («دایجست»): خبرهای ارسال‌شده‌ی اخیر در RAM جمع می‌شوند و در ساعت‌های تعیین‌شده (وقت تهران)
یک پیام خلاصه، گروه‌بندی‌شده بر اساس موضوع، ارسال می‌شود.

حریم خصوصی: فقط «خلاصه‌ی یک‌جمله‌ایِ» تحلیل‌گر (بدون منبع) و اهمیت/موضوع، آن هم فقط در حافظه‌ی همین اجرا نگه داشته می‌شود؛
چیزی در state یا لاگ نوشته نمی‌شود. (هر اجرا حدود ۵ ساعت زنده است؛ دایجست فقط خبرهای همین بازه را می‌بیند.)
فقط «زمان آخرین دایجست» (یک عدد، کلید digest_last در alerts از state) می‌ماند تا اجرای بعدی در همان ساعت دوباره نفرستد.
"""
import re
import time
from datetime import datetime, timezone

import presentation as pres

_SLOT_KEY = "digest_slot"


def parse_hours(spec):
    out = []
    for p in str(spec or "").replace("،", ",").split(","):
        p = p.strip()
        if p.isdigit() and 0 <= int(p) <= 23:
            out.append(int(p))
    return sorted(set(out))


def _norm(s):
    return re.sub(r"[\s\W_]+", " ", s or "").strip().lower()


def fallback_summary(text, limit=110):
    """وقتی تحلیل‌گر خلاصه نداد (AI خاموش/ناموفق): جمله‌ی اول متنِ پاک‌شده."""
    first = re.split(r"(?<=[.!؟?])\s|\n", (text or "").strip(), maxsplit=1)[0].strip()
    return first if len(first) <= limit else first[:limit].rstrip() + "…"


class Digest:
    def __init__(self, cap=80):
        self.items = []                  # {"t", "imp", "topic", "sum"}
        self.cap = cap

    def add(self, deco, text, now=None):
        summ = (deco or {}).get("sum") or fallback_summary(text)
        if not summ:
            return
        self.items.append({"t": now or time.time(), "imp": (deco or {}).get("imp"), "topic": (deco or {}).get("topic", ""), "sum": summ, "score": (deco or {}).get("score")})
        del self.items[:-self.cap]

    def due_slot(self, now_utc, hours, last_ts):
        """اسلاتِ ارسال‌نشده‌ی «همین ساعت» یا None. هر ساعتِ فهرست‌شده یک بار؛ last_ts = زمان آخرین دایجست (از state.alerts)."""
        local = pres.tehran_now(now_utc)
        if local.hour not in hours:
            return None
        slot = f"{local:%Y-%m-%d}@{local.hour}"
        if last_ts:
            lt = pres.tehran_now(datetime.fromtimestamp(float(last_ts), timezone.utc))
            if f"{lt:%Y-%m-%d}@{lt.hour}" == slot:
                return None
        return slot

    def pick(self, now, window_h, top):
        """مهم‌ترین‌های پنجره (اول اهمیت، بعد تازگی)؛ خلاصه‌های تقریباً یکسان یک بار می‌آیند."""
        fresh = [i for i in self.items if now - i["t"] <= window_h * 3600]
        fresh.sort(key=lambda i: (i["score"] if i.get("score") is not None else (i["imp"] if isinstance(i["imp"], int) else 0), i["t"]), reverse=True)
        seen, out = set(), []
        for i in fresh:
            k = _norm(i["sum"])[:60]
            if k in seen:
                continue
            seen.add(k)
            out.append(i)
            if len(out) >= top:
                break
        return out

    def clear_before(self, now):
        self.items = [i for i in self.items if i["t"] > now]


def build(items, hours_back, signature="", title=None):
    """متن دایجست. items از pick() می‌آید؛ بر اساس موضوع گروه‌بندی می‌شود (بدون موضوع: «سایر»). title: عنوان دلخواه (مرور فشرده)."""
    lines = [title or f"🗞 مرور خبرهای مهم ({hours_back} ساعت اخیر)", ""]
    groups, order = {}, []
    for i in items:
        t = i["topic"] if i["topic"] in pres.TOPICS else ""
        if t not in groups:
            groups[t] = []
            order.append(t)
        groups[t].append(i)
    multi = len(order) > 1
    for t in order:
        if multi:
            lines.append(("#" + pres.TOPICS[t]) if t else "#سایر")
        for i in groups[t]:
            lines.append(f"{pres.badge(i['imp']) or '•'} {i['sum']}".replace("🔴 فوری", "🔴").replace("🟠 مهم", "🟠"))
        if multi:
            lines.append("")
    out = "\n".join(lines).rstrip()
    return out + ("\n\n" + signature if signature else "")
