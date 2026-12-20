"""ظاهر پیام برای خواننده‌ی کانال: برچسب اهمیت، «تحول تازه»، خلاصه‌ی یک‌خطی، هشتگ موضوعی و ساعت سکوت.

اصول:
- فقط توابع خالص؛ هیچ I/O و هیچ وابستگی به poll.py ندارد (تست‌پذیر).
- تزئین فقط روی «متنِ در حال ارسال» اعمال می‌شود (داخل forward)، نه روی متنی که به ضدتکرار، دفتر تحویل و حافظه می‌رود؛
  پس کلید محتوا، شباهت‌ها و آستانه‌ها دقیقاً مثل قبل می‌مانند.
- امضا (SIGNATURE) را build_caption بعد از تزئین اضافه می‌کند؛ پس همیشه آخرین بخش پیام می‌ماند.
"""
from datetime import datetime, timedelta, timezone

TEHRAN = timezone(timedelta(hours=3, minutes=30))     # ایران از ۱۴۰۱ ساعت تابستانی ندارد

# فهرست ثابتِ موضوع‌ها: مدل فقط یکی از کلیدهای انگلیسی را برمی‌گرداند؛ هشتگ فارسی از اینجا ساخته می‌شود
TOPICS = {
    "politics": "سیاسی", "military": "نظامی", "economy": "اقتصاد", "society": "اجتماعی", "accident": "حوادث",
    "sports": "ورزش", "science": "علم_و_فناوری", "health": "سلامت", "culture": "فرهنگ", "world": "جهان",
}
TOPIC_KEYS = tuple(TOPICS)

_BADGES = {5: "🔴 فوری", 4: "🟠 مهم"}
_LOW_BADGE = "⚪️"


def clean_topic(value):
    """مقدار خامِ فیلد topic از مدل → کلید معتبر یا رشته‌ی خالی (هر چیز نامعتبر = بدون هشتگ)."""
    v = str(value or "").strip().lower()
    return v if v in TOPICS else ""


def hashtag(topic):
    return "#" + TOPICS[topic] if topic in TOPICS else ""


def badge(imp):
    if isinstance(imp, bool) or not isinstance(imp, int) or not 1 <= imp <= 5:
        return ""                                  # اهمیت نامشخص (AI در دسترس نبود) = برچسب نمی‌زنیم، حدس نمی‌زنیم
    return _BADGES.get(imp, _LOW_BADGE)


def snapshot(imp, story_meta, extra=None):
    """عکسِ هم‌زمانِ متای پیام؛ باید «قبل از اولین await» گرفته شود چون globalهای poll بین پیام‌ها عوض می‌شوند."""
    sm = story_meta or {}
    ex = extra or {}
    return {"imp": imp, "fu": sm.get("fu", ""), "of": sm.get("of", 0),
            "topic": clean_topic(sm.get("topic")), "sum": str(sm.get("sum") or "").strip()}


def decorate(text, deco, *, badge_on=False, story_on=False, topic_on=False, tldr_min=0):
    """متن را با نشانه‌های ظاهری برمی‌گرداند. deco=None یا همه‌ی گزینه‌ها خاموش ⇒ همان متن بدون تغییر."""
    text = (text or "").strip()
    if not text or not deco:
        return text
    head = []
    if badge_on:
        b = badge(deco.get("imp"))
        if b:
            head.append(b)
    if story_on and deco.get("of") and deco.get("fu") == "development":
        head.append("🔄 تحول تازه")
    out = []
    if head:
        out.append(" · ".join(head))
    summ = deco.get("sum") or ""
    if tldr_min and len(text) >= tldr_min and summ and summ not in text:
        out.append("📝 " + summ)
    if deco.get("ctx"):
        out.append("🧭 " + str(deco["ctx"]))               # یادداشتِ زمینه‌ی حافظه‌ی اخبار (MEMORY_NOTE)؛ بدون آن = دقیقاً مثل قبل
    body = "\n\n".join(out)                         # سربرگ (نشان/تحول تازه) و خلاصه: دقیقاً یک خط خالی بینشان (HEADER_GAP)
    if body:
        text = body + "\n\n" + text
    if topic_on:
        tag = hashtag(deco.get("topic"))
        if tag and tag not in text:
            text = text + "\n\n" + tag
    return text


def parse_hours(spec):
    """'23-7' → (23, 7)؛ نامعتبر/خالی → None."""
    try:
        a, b = str(spec or "").replace(" ", "").split("-", 1)
        a, b = int(a), int(b)
    except ValueError:
        return None
    return (a, b) if 0 <= a <= 23 and 0 <= b <= 23 and a != b else None


def is_quiet(now_utc, spec, imp, max_imp=5):
    """True = پیام بی‌صدا برود: داخل بازه‌ی سکوت (وقت تهران) و اهمیتِ کمتر از max_imp (نامشخص هم بی‌صدا حساب می‌شود)."""
    hours = parse_hours(spec)
    if not hours:
        return False
    if isinstance(imp, int) and not isinstance(imp, bool) and imp >= max_imp:
        return False
    h = now_utc.astimezone(TEHRAN).hour
    a, b = hours
    return (a <= h < b) if a < b else (h >= a or h < b)


def tehran_now(now_utc=None):
    return (now_utc or datetime.now(timezone.utc)).astimezone(TEHRAN)
