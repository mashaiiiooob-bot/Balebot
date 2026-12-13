import re
from settings import NEWS_KEYWORDS, AD_KEYWORDS

def normalize(text: str) -> str:
    text = (text or "").casefold()
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = re.sub(r"\s+", " ", text)
    return text.strip()

def is_news(text: str) -> bool:
    value = normalize(text)
    if not value:
        return False
    if any(normalize(word) in value for word in AD_KEYWORDS if word.strip()):
        return False
    return any(normalize(word) in value for word in NEWS_KEYWORDS if word.strip())


# ---------------- تبلیغ (سخت‌گیرانه) ----------------
_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
STRONG_AD = [
    "تبلیغ", "اسپانسر", "حمایت مالی", "کد تخفیف", "کد معرف", "ثبت سفارش", "سفارش دهید", "سفارش بدهید",
    "برای خرید", "همین حالا بخرید", "buy now", "sponsored", "promo code", "discount code", "#ad",
    "عضو شوید", "عضو شو", "عضو کانال", "عضویت در", "جوین شوید", "جوین شو", "لینک دعوت", "کانال ما",
    "ما را دنبال", "دنبال کنید", "فالو کنید", "فیلترشکن", "vpn", "کانفیگ", "کسب درآمد", "درآمد دلاری",
    "سیگنال رایگان", "فروش ویژه", "تخفیف ویژه", "حراج", "پیج اینستاگرام", "دایرکت", "تماس بگیرید",
    "شماره تماس", "واتساپ", "واتس اپ", "whatsapp", "پشتیبانی", "ادمین", "کپی رایت",
]
WEAK_AD = ["خرید", "فروش", "تخفیف", "ارزان", "قیمت مناسب", "سفارش", "مشاوره", "آموزش", "دوره"]
_PHONE = re.compile(r"(?<!\d)(?:\+?98|0)?9\d{9}(?!\d)|(?<!\d)0\d{2,3}[\s-]?\d{7,8}(?!\d)")
_INVITE = re.compile(r"t\.me/\+|t\.me/joinchat|telegram\.me/joinchat", re.I)
_HANDLE = re.compile(r"(?<![\w.])@[A-Za-z]\w{3,}")


_ZERO = dict.fromkeys(map(ord, "\u200b\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\ufeff\u00ad"), None)
_LET = str.maketrans({"ي": "ی", "ى": "ی", "ی": "ی", "ې": "ی", "ۍ": "ی", "ئ": "ی", "ك": "ک", "ڪ": "ک", "ة": "ه", "ۀ": "ه",
                      "ہ": "ه", "ھ": "ه", "ۃ": "ه", "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ؤ": "و", "\u200c": " "})
_MARKS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
SUFFIX = r"(?:ها|های|یی|ی|ان|ات|ای|ت|ش|شان|مان|تان|ه)?"


def canon(text, join=False):
    """نرمال‌سازی محکم: اشکال نمایشی/عربی حروف، حرکت‌ها، کشیده، حروف نامرئی، نیم‌فاصله، ارقام.
    join=True: نیم‌فاصله حذف می‌شود (برای گرفتن «ج‌مهوری» که عمداً وسط کلمه نیم‌فاصله دارد)."""
    import unicodedata
    t = unicodedata.normalize("NFKC", text or "").translate(_ZERO)
    if join:
        t = t.replace("\u200c", "")
    t = _MARKS.sub("", t).casefold().translate(_LET).translate(_DIG)
    return re.sub(r"\s+", " ", t).strip()


_an = canon


def is_ad(text):
    raw = (text or "").translate(_DIG)
    if _INVITE.search(raw):
        return True
    v = _an(text)
    if any(_an(w) in v for w in STRONG_AD):
        return True
    cta = bool(_PHONE.search(raw)) or bool(_HANDLE.search(raw))
    return cta and any(_an(w) in v for w in WEAK_AD)


def has_dropword(text, words):
    """واژه‌ی کامل، با تحمل پسوندهای رایج فارسی (ها، ی، ان، ...). «=واژه» یعنی فقط دقیقاً همان واژه."""
    values = (" " + canon(text) + " ", " " + canon(text, join=True) + " ")
    for w in words:
        exact = w.startswith("=")
        nw = canon(w.lstrip("="))
        if not nw:
            continue
        tail = "" if exact or len(nw) <= 2 else SUFFIX
        pat = r"(?<!\w)" + re.escape(nw) + tail + r"(?!\w)"
        if any(re.search(pat, v) for v in values):
            return True
    return False


# ---------------- مسابقه/قرعه‌کشی/کوییز و تبلیغِ «واضح» ----------------
_CONTEST_QUIZ = re.compile(r"مساب(?:قه|قات)|سوال|پرسش|ازمون|کوییز|کویز|quiz|جایزه|کدام")
_CONTEST_STRONG = [re.compile(p) for p in (
    r"(?:سوال|پرسش|معما)(?: ی)? (?:امروز|روز|مسابقه|هفته)",
    r"(?:پاسخ|جواب) (?:صحیح|درست)(?: را| رو)?",
    r"گیو ?اوی|giveaway|ایردراپ|airdrop",
    r"(?:جایزه|جوایز|هدیه) (?:نقدی|ویژه|رایگان)",
    r"(?:برنده|برندگان) (?:مسابقه|قرعه|جایزه)",
    r"مساب(?:قه|قات) (?:ی )?(?:روزانه|هفتگی|ماهانه|پرسش|فرهنگی|دانستنی|اطلاعات|پیش بینی|کامنتی|کامنت)",
    r"(?:در|به) مساب(?:قه|قات) .{0,25}(?:شرکت|بپیوندید)",
)]
_CONTEST_DRAW = re.compile(r"قرعه ?کشی")
_CONTEST_DRAW_CO = re.compile(r"جایزه|جوایز|هدیه|اعضا|عضو|کانال|شرکت|برنده|ثبت نام")
_CONTEST_COMP = re.compile(r"جایزه|جوایز|هدیه|قرعه|شرکت کنید|شرکت کن|پاسخ دهید|جواب دهید|جواب بدهید|پاسخ بدهید|سوال|پرسش|امتیاز")
_MCQ = re.compile(r"(?:^|\s)\(?(الف|ب|ج|د)\s*[\)\-–:.]")
_MCQ_LAT = re.compile(r"(?:^|\s)\(?([a-d])\s*[\)\-:.]", re.I)


def is_contest(text):
    """مسابقه، کوییز و سوال اطلاعات عمومی، قرعه‌کشی/هدیه‌ی کانال، گیواوی. عبارت‌های عادیِ خبری («مسابقه‌ی فوتبال»، «قرعه‌کشی جام جهانی»،
    «در پاسخ به سوال خبرنگار») تنها به‌خودیِ خود شاخص نیستند؛ نیازمند همراهِ مسابقه‌ای‌اند."""
    v = canon(text)
    if not v:
        return False
    if any(p.search(v) for p in _CONTEST_STRONG):
        return True
    if "اطلاعات عمومی" in v and _CONTEST_QUIZ.search(v):
        return True
    if _CONTEST_DRAW.search(v) and _CONTEST_DRAW_CO.search(v):
        return True
    if re.search(r"مساب(?:قه|قات)", v) and _CONTEST_COMP.search(v) and re.search(r"شرکت|جایزه|جوایز|هدیه|قرعه|پاسخ دهید|جواب (?:دهید|بدهید)|کامنت", v):
        return True
    opts = {m.group(1) for m in _MCQ.finditer(v)}
    lat = {m.group(1).lower() for m in _MCQ_LAT.finditer(v)}
    return (len(opts) >= 3 or len(lat) >= 3) and ("؟" in v or "?" in v)       # سوالِ چندگزینه‌ای


_PR_CTA = re.compile(r"کلیک (?:کنید|نمایید)|از طریق لینک|لینک (?:زیر|پایین)|نصب کنید|دانلود کنید|همین (?:الان|امروز|حالا)|هم ?اکنون|عجله کنید|مراجعه کنید|"
                     r"تماس بگیرید|پیام (?:دهید|بدهید)|بخرید|سفارش (?:دهید|بدهید)|ثبت ?نام کنید|شرکت کنید|"
                     r"کامنت (?:بگذارید|کنید)|لایک کنید|ری ?اکشن بزنید|به اشتراک بگذارید|فوروارد کنید|برای دوستان خود|عضو (?:شوید|شو)")
_PR_OFFER = re.compile(r"فرصت محدود|ظرفیت محدود|تعداد محدود|پیشنهاد ویژه|تخفیف|رایگان|هدیه|جایزه|فقط تا|تا پایان امروز|اخرین فرصت|پرفروش|ارزان|اقساط|بدون پیش ?پرداخت|"
                       r"سود تضمینی|سیگنال|ترید|بونوس|bonus|شرط ?بندی|کازینو|پکیج|وبینار|کارگاه آموزشی")
_PR_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def looks_promotional(text):
    """تبلیغِ واضح از روی «چند نشانه‌ی تبلیغاتی»: دعوت به اقدام، پیشنهاد/کمیابی، راه تماس (شماره/آیدی)، یا ایموجیِ زیاد.
    هر نشانه به‌تنهایی کافی نیست؛ حداقل دو دسته‌ی مختلف لازم است تا خبرِ عادی («ثبت‌نام وام از فردا») علامت نخورد. فقط روی متنِ پاک‌سازی‌شده."""
    raw = (text or "").translate(_DIG)
    v = canon(text)
    if not v:
        return False
    score = 0
    score += bool(_PR_CTA.search(v))
    score += bool(_PR_OFFER.search(v))
    score += bool(_PHONE.search(raw) or _HANDLE.search(raw) or _INVITE.search(raw))
    score += len(_PR_EMOJI.findall(raw)) >= 4
    return score >= 2
