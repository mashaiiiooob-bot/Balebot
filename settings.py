"""تنظیمات. مقادیر حساس فقط از متغیرهای محیطی (GitHub Secrets) خوانده می‌شوند."""
import os
import re

def _get(name, default):
    value = os.environ.get(name, "")
    return value.strip() if value and value.strip() else default

BALE_DESTINATION = _get("BALE_DESTINATION", "@maklpo")
SIGNATURE = _get("SIGNATURE", "✍️  F16\n\n⚔️ @Bale_Dr")
STATE_FILE = _get("STATE_FILE", "state/state.json")

# مدت زنده ماندن هر اجرا و فاصله‌ی بررسی‌ها (ثانیه)
LOOP_SECONDS = int(_get("LOOP_SECONDS", "19800"))
POLL_INTERVAL = int(_get("POLL_INTERVAL", "20"))
# تعداد پیام اخیری که فقط در اولین اجرا (بدون checkpoint) ارسال می‌شود؛ 0 یعنی از اکنون به بعد
BACKFILL_LIMIT = int(_get("BACKFILL_LIMIT", "0"))
# اختیاری: شناسه‌ی چت خصوصی خودت در بله برای هشدار خطا، و آدرس healthchecks.io برای اطلاع از توقف
BALE_ADMIN_CHAT = _get("BALE_ADMIN_CHAT", "")
HEALTHCHECK_URL = _get("HEALTHCHECK_URL", "")
# عبارت‌هایی که باید از متن حذف شوند (هر مورد در یک خط): نام کانال‌ها/رسانه‌ها، شعارها، آیدی‌ها
BLOCKLIST = [x.strip() for x in (os.environ.get("BLOCKLIST", "") + "\n" + os.environ.get("BLOCKLIST_EXTRA", "")).splitlines() if x.strip()]
# پیامی که این واژه‌ها را (به‌صورت واژه‌ی کامل) داشته باشد ارسال نمی‌شود؛ هر مورد در یک خط
# واژه‌های ممنوعه‌ی ثابت (به فهرست Secretهای DROP_WORDS/DROP_WORDS_EXTRA اضافه می‌شوند؛ تکراری‌ها حذف می‌شوند)
_DEFAULT_DROP_WORDS = [
    "پهلوی", "بی بی", "بی‌بی", "اتاق", "کیر", "رایگان", "عجب", "بدو", "آرایش", "شاه",
    "نیوشا صارمی", "حضرت", "اعلی", "شاهزاده",
    # کوییز / اطلاعات عمومی (تعاملی‌ها و سرگرمی؛ نه خبر)
    "کوییز", "کویز", "quiz", "اطلاعات عمومی",
    # شرط‌بندی (واژه‌ی کامل؛ «بت» با «=» فقط خودِ واژه. «جایزه»/«پیش‌بینی»/«ضریب» عمداً نیستند: خبر واقعی هم هستند)
    "شرط بندی", "شرط‌بندی", "شرطبندی", "=بت", "bet", "betting", "1xbet", "winkobet", "وینکوبت", "وین کو بت", "وان ایکس بت", "کازینو", "اسلات",
    # بازی‌های «چالش دو گزینه‌ای» کانال Bale_Dr («کی پایست؟»، لیست اسم بازیکن‌ها، امضای @Bale_Dr). فقط عبارت‌های اختصاصی این قالب؛
    # «F16»، «سطح سوالات» و «تعداد سوالات» عمداً نیستند (جنگنده‌ی F-16 و خبر کنکور خبر واقعی‌اند)
    "bale_dr", "بازی چالش دو گزینه ای", "کی پایست", "زمان پاسخ دهی هر سوال", "نمایش درستی پاسخ ها",
]
DROP_WORDS = list(dict.fromkeys(_DEFAULT_DROP_WORDS + [x.strip() for x in (os.environ.get("DROP_WORDS", "") + "\n" + os.environ.get("DROP_WORDS_EXTRA", "")).splitlines() if x.strip()]))
# حداقل سطح فحش که حذف شود: 1 = همه (ملایم تا رکیک)، 2 = متوسط و رکیک، 3 = فقط رکیک
PROFANITY_MIN_LEVEL = int(_get("PROFANITY_MIN_LEVEL", "1"))
BENCH_PER_DAY = int(_get("AI_BENCH_PER_DAY", "60"))   # تعداد پیام‌های نمونه برای مقایسه‌ی سرویس‌ها در روز
BENCH_RATE = float(_get("AI_BENCH_RATE", "0.3"))
# حلقه‌ی پیام تکرارشونده (پیش‌فرض خاموش). روشن کردن: Secret با نام PROMO_LOOP و مقدار on
PROMO_LOOP = _get("PROMO_LOOP", "off").lower()
PROMO_TEXT = _get("PROMO_TEXT", "آیدی ما در تلگرام : @Bale_Dr")
PROMO_INTERVAL = max(20, int(_get("PROMO_INTERVAL", "60")))      # فاصله‌ی ارسال‌ها (حداقل ۲۰ ثانیه)
PROMO_VISIBLE = max(1, int(_get("PROMO_VISIBLE", "50")))         # مدت ماندن پیام قبل از حذف
MAX_PER_HOUR = int(_get("MAX_PER_HOUR", "20"))   # سقف نرم ساعتی: بالاتر از آن فقط اهمیت ۵؛ دو برابر آن هیچ (۰ = خاموش)
STRIP_URLS = _get("STRIP_URLS", "1").strip().lower() not in ("0", "off", "false", "no", "خاموش")   # حذفِ همه‌ی لینک‌ها از متنِ خروجی (هویتِ منبع)
TAIL_PATTERNS = [l.strip() for l in _get("TAIL_PATTERNS", "").splitlines() if l.strip()]   # regexهای اضافه برای خط‌های تبلیغاتیِ انتهایی (هر خط یکی)
STORY_MODE = _get("STORY_MODE", "off").lower()            # off | shadow | on: جلوگیری از تکرارِ «ماجرا» (ادامه‌ی بی‌اطلاعاتِ همان خبر)
if STORY_MODE not in ("off", "shadow", "on"):
    STORY_MODE = "off"
STORY_SIM = float(_get("STORY_SIM", "0.82"))               # آستانه‌ی «هم‌ماجرا» (شباهت معنایی)؛ برای شبکه‌ی ایمنیِ بدون-AI
STORY_WINDOW_H = float(_get("STORY_WINDOW_H", "6"))         # پنجره‌ی ماجرا (ساعت)
STORY_UNCHECKED_MIN = int(_get("STORY_UNCHECKED_MIN", "2"))  # وقتی AI در دسترس نیست و ماجرا از قبل ≥ این تعداد پست دارد، پیام بی‌بررسی نمی‌رود

# ---- حافظه‌ی زنده‌ی اخبار (story_memory.py)؛ off = هیچ اثری ندارد | shadow = فقط ثبت و اندازه‌گیری | on = وارد تصمیم/زمینه‌ی تحلیل‌گر می‌شود
MEMORY_MODE = _get("MEMORY_MODE", "off").lower()
if MEMORY_MODE not in ("off", "shadow", "on"):
    MEMORY_MODE = "off"
def _mem_num(name, default):
    try:
        return float(_get(name, str(default)) or default)
    except ValueError:
        return float(default)
MEMORY_WINDOW_H = _mem_num("MEMORY_WINDOW_H", 72)          # ماجرای به‌روزنشده بیش از این ساعت «جاری» نیست
MEMORY_RETENTION_H = _mem_num("MEMORY_RETENTION_H", 96)    # نگهداریِ رکورد در state (پاک‌سازی خودکار)
MEMORY_MAX_STORIES = int(_mem_num("MEMORY_MAX_STORIES", 120))   # سقف رشد state
MEMORY_REPEAT_H = _mem_num("MEMORY_REPEAT_H", 24)          # «تکرار» فقط در این پنجره حامیِ حذف است
MEMORY_TEXT = _get("MEMORY_TEXT", "on").lower() not in ("0", "off", "false", "no")   # متنِ رمزشده برای زمینه‌ی تحلیل‌گر
DEFER_MODE = _get("DEFER_MODE", "off").lower()           # on = پیام مهمِ ردشده به‌خاطر سقف ساعتی حذف نمی‌شود؛ در صف می‌ماند تا ظرفیت آزاد شود
DEFER_MIN_IMP = int(_get("DEFER_MIN_IMP", "4"))           # فقط اهمیت ≥ این مقدار در صف می‌ماند
DEFER_MAX_MIN = int(_get("DEFER_MAX_MIN", "45"))          # بیشینه‌ی ماندن در صف (دقیقه)؛ بعد از آن خبر کهنه است
DEFER_MAX_QUEUE = int(_get("DEFER_MAX_QUEUE", "25"))      # گنجایش صف؛ سرریز = حذف کم‌اهمیت‌ترین
# موتور هوشمند کوت (quote.py، در لایه‌ی تحویل بله): off | bar (نوار یونیکد؛ امن، بدون parse_mode) | md (خطوط «> »؛ فقط پس از آزمون probe_bale.py)
# پیش‌فرضِ کد off است (مثل RICH_MODE)؛ workflow آن را `bar` می‌گذارد. ریپلای واقعی بله (reply_to_message_id) مستقل از این کلید و همیشه فعال است.
QUOTE_MODE = _get("QUOTE_MODE", "off").lower()
if QUOTE_MODE not in ("off", "bar", "md"):
    QUOTE_MODE = "off"
QUOTE_BAR = _get("QUOTE_BAR", "▎")                          # نویسه‌ی نوار کوت
QUOTE_SHORT_MAX = int(_get("QUOTE_SHORT_MAX", "160"))       # پیامِ بدون امضا تا این طول = «کوتاه/سیستمی» (کوتِ سبک)
QUOTE_RTL = _get("QUOTE_RTL", "on").lower() not in ("0", "off", "false", "no", "خاموش")   # نوار همیشه سمت راستِ متن فارسی
QUOTE_KINDS = _get("QUOTE_KINDS", "news,update,analysis,system")   # نوع‌هایی که کوت می‌شوند
# نرمال‌سازی حجم (volume.py): off | shadow (فقط می‌شمارد: norm_shadow_*) | on
NORM_MODE = _get("NORM_MODE", "off").lower()
if NORM_MODE not in ("off", "shadow", "on"):
    NORM_MODE = "off"
NORM_TARGET = float(_get("NORM_TARGET", "6"))              # هدف نرخ پایدار (پیام در ساعتِ شلوغ)؛ در ساعت‌های خلوت همه می‌روند
NORM_BURST = float(_get("NORM_BURST", "4"))                # بیشترین پیام پشت‌سرهم
NORM_HALF_LIFE_H = float(_get("NORM_HALF_LIFE_H", "1.5"))   # نیمه‌عمرِ تخمین نرخ ورودی (ساعت)
NORM_W_NOV = float(_get("NORM_W_NOV", "0.8"))              # وزنِ «تازگی نسبت به ارسال‌شده‌ها» در امتیاز
NORM_W_SRC = float(_get("NORM_W_SRC", "0.25"))             # وزنِ جریمه‌ی منبعِ غالب (۰ = خاموش)
NORM_HOLD = _get("NORM_HOLD", "on").lower() not in ("0", "off", "false", "no", "خاموش")   # ردشده‌ها به «مرور فشرده» می‌روند، حذف نمی‌شوند
NORM_HOLD_EVERY_H = float(_get("NORM_HOLD_EVERY_H", "3"))  # فاصله‌ی مرورِ فشرده (ساعت)
NORM_HOLD_MIN = int(_get("NORM_HOLD_MIN", "3"))            # حداقل مورد برای ارسال مرور
NORM_HOLD_TOP = int(_get("NORM_HOLD_TOP", "8"))            # سقفِ موردها در مرور (خبرهای فوری همیشه کامل می‌آیند)
NORM_HOLD_URGENT_MIN = int(_get("NORM_HOLD_URGENT_MIN", "10"))   # اگر خبر فوری در صف باشد، حداقل فاصله‌ی مرور (دقیقه)
MIN_IMPORTANCE = int(_get("MIN_IMPORTANCE", "4"))   # ۱ تا ۵؛ پیام کم‌اهمیت‌تر از این ارسال نمی‌شود (۰ = خاموش)
DEDUPE_ENGINE = _get("DEDUPE_ENGINE", "v2").lower()   # v2 = وزن IDF + لنگر مکان/عدد؛ v1 = روش قبلی
DROP_NOT_NEWSWORTHY = _get("DROP_NOT_NEWSWORTHY", "on").lower() not in ("0", "off", "false", "no", "خاموش")   # پیامِ «غیرخبری/بی‌ربط» به نظر تحلیل‌گر ارسال نمی‌شود
DUP_SOLO_SIM = float(_get("DUP_SOLO_SIM", "0.80"))   # وقتی نظر دومِ AI نیست: «تکراری» فقط با تأییدِ شباهتِ معنایی ≥ این مقدار حذف می‌شود
CHANNEL_TOPIC = _get("CHANNEL_TOPIC", "") or "general news of every kind (politics, military and security, economy and markets, society, accidents and disasters, sports results, science and technology, health, culture); only junk is excluded"   # موضوع کانال؛ پیش‌فرض: هر خبرِ واقعی، فقط چرت‌وپرت حذف شود
NEWS_GATE = _get("NEWS_GATE", "ai").lower()   # ai: وقتی AI روشن است پیامِ بدون «کلمه‌ی خبری» رد نمی‌شود و AI قضاوت می‌کند؛ keywords: رفتار قبلی
ROUNDTABLE = _get("ROUNDTABLE", "on").lower() not in ("0", "off", "false", "no", "خاموش")   # میز گرد: چند مدل هم‌زمان نظر می‌دهند و اکثریت تصمیم می‌گیرد
_rt = _get("ROUNDTABLE_SIZE", "5").lower()
ROUNDTABLE_SIZE = 0 if _rt in ("all", "0", "همه") else max(2, int(_rt)) if _rt.isdigit() else 5     # 0 = همه‌ی مدل‌های در دسترس
ROUNDTABLE_MIN = max(2, int(_get("ROUNDTABLE_MIN", "2") or 2))      # کمتر از این پاسخ‌دهنده ⇒ مسیر قدیمی (تک‌مدل + نظر دوم)
ROUNDTABLE_GRACE = float(_get("ROUNDTABLE_GRACE", "5") or 5)   # بعد از رسیدن حدنصاب (۶۰٪ اعضا)، این‌قدر برای اعضای کند صبر می‌شود
ROUNDTABLE_TIMEOUT = float(_get("ROUNDTABLE_TIMEOUT", "40") or 40)
COUNCIL = _get("COUNCIL", "on").lower() not in ("0", "off", "false", "no", "خاموش")   # شورا: نظر بقیه‌ی لایه‌ها به تحلیل‌گر داده می‌شود و در تأیید حذف رأی مستقل است
AUDIT_PER_DAY = int(_get("AUDIT_PER_DAY", "40"))   # تعداد نمونه‌ی پیام‌های ردشده‌ی قوانین که هوش مصنوعی برای ممیزی می‌خواند
MAX_FILE_MB = 45
MAX_FAILS = 5
MAX_FAILS_SERVICE = 60      # خطای سراسری Bale (۴۰۴/۵xx/شبکه): پیام رد نمی‌شود مگر بعد از ~ساعت‌ها (سمّی بودن خودِ پیام)
MAX_AGE_HOURS = int(_get("MAX_AGE_HOURS", "6"))   # پیام قدیمی‌تر از این بعد از قطعی ارسال نمی‌شود

NEWS_KEYWORDS = [
    "خبر", "گزارش", "اعلام کرد", "اعلام شد", "فوری", "آخرین", "تحولات",
    "حادثه", "زلزله", "سیل", "آتش", "انفجار", "حمله", "درگیری", "ارتش",
    "دولت", "پارلمان", "انتخابات", "رئیس جمهور", "وزیر", "سازمان ملل",
    "خبرگزاری", "breaking", "news", "report", "announced", "update",
    "latest", "election", "government", "president", "minister",
    "parliament", "military", "attack", "conflict", "earthquake",
    "flood", "fire", "explosion", "israel", "iran", "ukraine",
    # گسترش فیلتر: اقتصاد، سیاست، امنیت، حوادث، هواشناسی، بین‌الملل
    "دلار", "قیمت", "سکه", "طلا", "نفت", "تورم", "بورس", "بانک مرکزی", "مذاکره", "مذاکرات",
    "توافق", "تحریم", "سپاه", "موشک", "پهپاد", "پدافند", "جنگ", "آتش‌بس", "آتش بس",
    "بازداشت", "دستگیر", "کشته", "زخمی", "شهید", "اعدام", "دادگاه", "قوه قضائیه", "مجلس",
    "رهبر", "فرمانده", "سخنگو", "بیانیه", "سفیر", "هشدار", "هواشناسی", "بارش", "طوفان",
    "تجمع", "اعتراض", "تظاهرات", "اعتصاب", "مرز", "نیروهای", "تصاویر", "ویدیو", "ویدئو",
    "تهران", "واشنگتن", "اسرائیل", "آمریکا", "روسیه", "چین", "لبنان", "غزه", "سوریه", "عراق",
    "strike", "killed", "sanctions", "talks", "protest", "missile", "drone", "ceasefire",
    "dollar", "police", "court", "washington", "tehran", "russia", "china", "gaza", "lebanon",
    "חדשות", "דיווח", "הודיע", "בחירות", "ממשלה",
]

AD_KEYWORDS = [
    "تبلیغات", "تبلیغ", "اسپانسر", "برای خرید", "کد تخفیف",
    "ثبت سفارش", "همکاری تبلیغاتی", "#ad", "sponsored", "promo code",
    "discount code", "buy now", "برای تبلیغ",
]

def _parse(raw):
    return [x.strip() for x in re.split(r"\\n|[\s,;]+", raw or "") if x.strip()]


def _norm_source(item):
    """لینک/@یوزرنیم/یوزرنیم را به یک شکل یکسان (حروف کوچک) تبدیل می‌کند تا تکراری‌ها و حذفی‌ها تشخیص داده شوند."""
    m = re.search(r"(?:t\.me|telegram\.me)/(?!\+|joinchat)([A-Za-z0-9_]{4,})", item, re.I)
    if m:
        return m.group(1).lower()
    return item.lstrip("@").lower()


def confuse(text):
    """نرمال‌سازی برای تطبیق حذف: حروف هم‌شکل (I بزرگ، l کوچک، 1، |) یکی حساب می‌شوند؛ ی/ک عربی و نیم‌فاصله یکسان می‌شوند."""
    t = (text or "").lower().replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    t = t.translate({ord("i"): "l", ord("1"): "l", ord("|"): "l", ord("0"): "o"})
    return re.sub(r"\s+", " ", t).strip()


def get_text_only():
    """منبع‌هایی که فقط متنشان ارسال می‌شود (بدون عکس/ویدیو/فایل): TEXT_ONLY_SOURCES، یکی در هر خط (یوزرنیم یا لینک)."""
    return {confuse(_norm_source(x)) for x in _parse(os.environ.get("TEXT_ONLY_SOURCES", ""))}


def get_remove_terms():
    """عبارت‌های SOURCES_REMOVE (نرمال‌شده)؛ برای حذف منبع بر اساس یوزرنیم یا عنوان بعد از resolve هم استفاده می‌شود."""
    return [x.strip().lstrip("@").lower() for x in os.environ.get("SOURCES_REMOVE", "").replace(",", "\n").splitlines() if x.strip()]


def get_add_terms():
    """منبع‌هایی که صریحاً با SOURCES_ADD اضافه شده‌اند (نرمال‌شده)؛ SOURCES_REMOVE روی آن‌ها اثر ندارد."""
    return {confuse(_norm_source(x)) for x in _parse(os.environ.get("SOURCES_ADD", ""))}


def get_sources():
    """SOURCES + SOURCES_EXTRA، منهای SOURCES_REMOVE، به‌علاوه‌ی SOURCES_ADD (همیشه اضافه می‌شود)؛ بدون تکرار."""
    removed = {confuse(_norm_source(x)) for x in get_remove_terms()}
    seen, out = set(), []
    for item in _parse(os.environ.get("SOURCES", "")) + _parse(os.environ.get("SOURCES_EXTRA", "")):
        key = _norm_source(item)
        if confuse(key) in removed or key in seen:
            continue
        seen.add(key)
        out.append(item)
    for item in _parse(os.environ.get("SOURCES_ADD", "")):
        key = _norm_source(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out

# ---- ظاهر پیام برای کاربر (presentation.py)؛ پیش‌فرض کد «خاموش» است تا رفتار قبلی و تست‌ها بدون تغییر بمانند؛ workflow آن‌ها را روشن می‌کند ----
def _flag(name, default="off"):
    return _get(name, default).lower() in ("1", "on", "true", "yes", "روشن")

BADGE = _flag("BADGE")                          # برچسب اهمیت در ابتدای پیام: 🔴 فوری (۵) / 🟠 مهم (۴) / ⚪️ (۳ و کمتر)
STORY_LABEL = _flag("STORY_LABEL")              # «🔄 تحول تازه» برای خبری که ادامه‌ی یک ماجرا است و واقعیت تازه دارد
TOPIC_TAGS = _flag("TOPIC_TAGS")                # هشتگ موضوعی (#اقتصاد…) از همان تماس تحلیل‌گر؛ فیلد topic به پرامپت اضافه می‌شود
TLDR_MIN_CHARS = max(0, int(_get("TLDR_MIN_CHARS", "0") or 0))   # پیام بلندتر از این: خط «📝 خلاصه» (خلاصه‌ی تحلیل‌گر) بالای متن؛ ۰ = خاموش
QUIET_HOURS = _get("QUIET_HOURS", "")           # مثلاً 23-7 (به وقت تهران): در این بازه پیام‌های کم‌اهمیت‌تر از QUIET_MAX_IMP بی‌صدا می‌روند
QUIET_MAX_IMP = int(_get("QUIET_MAX_IMP", "5") or 5)   # اهمیت ≥ این مقدار در ساعت سکوت هم با صدا می‌رود
DIGEST = _flag("DIGEST")                        # پیامِ «مرور خبرهای مهم» در ساعت‌های DIGEST_HOURS (وقت تهران)
DIGEST_HOURS = _get("DIGEST_HOURS", "9,15,21")
DIGEST_TOP = max(3, int(_get("DIGEST_TOP", "7") or 7))
DIGEST_MIN_ITEMS = max(2, int(_get("DIGEST_MIN_ITEMS", "4") or 4))
DIGEST_WINDOW_H = float(_get("DIGEST_WINDOW_H", "8") or 8)

# ---- سیستم طراحی بصری (visual.py): طیف رنگی موضوع + قاب هوشمند + برچسب پویا + پایان‌بندی؛ پیش‌فرض کد خاموش، workflow روشن می‌کند ----
# فقط وقتی RICH_MODE روشن است اثر دارد (روی همان Post/plain/html/md). خاموش = دقیقاً رفتار قبلی. جزئیات: VISUAL_STYLE.md
VISUAL_STYLE = _flag("VISUAL_STYLE")                  # روشن = سربرگ رنگی (🟧🟥🟩🟪🟦🔷⬜) + قاب بر اساس اهمیت + برچسب + پایان‌بندی «━━━ ◆ ━━━»
VISUAL_LABELS = "fa" if _get("VISUAL_LABELS", "en").lower() == "fa" else "en"   # زبان برچسب‌ها: en (BREAKING) | fa (فوری)
VISUAL_ENDING = _flag("VISUAL_ENDING", "on")          # off = بدون پایان‌بندی (سربرگ و قاب همچنان)
VISUAL_TECH = _flag("VISUAL_TECH", "on")              # تشخیص محافظه‌کارانه‌ی «فناوری» داخل موضوع علم_و_فناوری (حداقل دو واژه‌ی مشخص)
# visual-style:v1

# ---- دکمه‌های زیر پست در تلگرام (reactions.py)؛ پیش‌فرض کد خاموش، workflow روشن می‌کند ----
TG_BTN_BALE = _flag("TG_BTN_BALE")                    # دکمه‌ی لینک «کانال ما در بله» (لینک از BALE_DESTINATION=@name ساخته می‌شود)
TG_BTN_BALE_URL = _get("TG_BTN_BALE_URL", "")         # جایگزینِ لینکِ ساخته‌شده (لازم اگر BALE_DESTINATION شناسه‌ی عددی است)
TG_BTN_BALE_TEXT = _get("TG_BTN_BALE_TEXT", "📲 ما را در بله دنبال کنید")
TG_BTN_SHARE = _flag("TG_BTN_SHARE")                  # دکمه‌ی «اشتراک‌گذاری» (لینک کانال؛ فقط وقتی TG_DESTINATION=@name یا TG_SHARE_URL داده شده)
TG_SHARE_URL = _get("TG_SHARE_URL", "")
TG_SHARE_TEXT = _get("TG_SHARE_TEXT", "")
TG_BTN_SHARE_TEXT = _get("TG_BTN_SHARE_TEXT", "↗️ اشتراک‌گذاری")
TG_REACTIONS = _flag("TG_REACTIONS")                  # 👍 🔥 😢 با شمارنده؛ فقط وقتی پنل تلگرام در همین اجرا زنده است
TG_REACT_BY_TOPIC = _flag("TG_REACT_BY_TOPIC", "on")    # مجموعه‌ی ایموجی واکنش بر اساس موضوع پست (حوادث 🙏😢😡، اقتصاد 📈📉🤔 …)؛ off = همیشه 👍🔥😢
TG_BTN_STATS = _flag("TG_BTN_STATS")                    # 📊 پاپ‌آپ آمار واکنش‌ها
TG_BTN_SAVE = _flag("TG_BTN_SAVE")                      # 🔖 کپی پست در گفت‌وگوی خصوصی کاربر با ربات
TG_BTN_FLAG = _flag("TG_BTN_FLAG")                      # 🚩 گزارش خواننده؛ رسیدن به آستانه = هشدار به ادمین‌ها
TG_FLAG_THRESHOLD = max(1, int(_get("TG_FLAG_THRESHOLD", "3") or 3))


# ---- رندر غنی پیام (render.py / card.py)؛ پیش‌فرض کد «خاموش» است تا رفتار قبلی و تست‌ها بدون تغییر بمانند ----
RICH_MODE = True
RICH_TG = "html"
RICH_BALE = "fancy"
RICH_TITLE = "ai"
RICH_QUOTE_MIN = max(0, int(_get("RICH_QUOTE_MIN", "600") or 600))   # متن بلندتر از این در تلگرام «جمع‌شونده» می‌شود؛ ۰ = هرگز
RICH_STAMP = True
RICH_BALE_BTN = True
RICH_BALE_BTN_TEXT = _get("RICH_BALE_BTN_TEXT", "📲 ما را در تلگرام دنبال کنید")
_tg_dest = os.environ.get("TG_DESTINATION", "").strip()
RICH_BALE_BTN_URL = _get("RICH_BALE_BTN_URL", "") or (("https://t.me/" + _tg_dest[1:]) if _tg_dest.startswith("@") and len(_tg_dest) > 1 else "")
RICH_CARD = True
RICH_CARD_MIN_IMP = 1
RICH_CARD_BRAND = _get("RICH_CARD_BRAND", BALE_DESTINATION)
RICH_FONT = _get("RICH_FONT", "assets/fonts/Vazirmatn-Bold.ttf")   # فونت فارسی (اختیاری)؛ نبودن = DejaVu/Noto سیستم
# rich-render:v1


# ---- زنجیره‌ی ماجرا (STORY_REPLY)؛ پیش‌فرض خاموش ----
STORY_REPLY = _flag("STORY_REPLY")                                       # روشن = پیامِ ادامه به پستِ قبلیِ همان ماجرا ریپلای می‌شود (بله و تلگرام)
MEMORY_NOTE = _flag("MEMORY_NOTE")                                  # روشن (و MEMORY_MODE=on) = یادداشتِ کوتاهِ زمینه برای «تحولِ تازه»ی یک ماجرای جاری
STORY_REPLY_MAX_H = max(0.1, float(_get("STORY_REPLY_MAX_H", "12") or 12))   # پستِ قدیمی‌تر از این (ساعت) والد حساب نمی‌شود
# story-thread:v1


# ---- دکمه‌های رنگی تلگرام (reactions.py)؛ پیش‌فرض خاموش ----
TG_BTN_COLORS = _flag("TG_BTN_COLORS")     # روشن = دکمه‌های زیر پست سبز/قرمز/آبی (Bot API ≥ 9.4؛ کلاینت قدیمی بی‌رنگ می‌بیند)
# btn-colors:v1
