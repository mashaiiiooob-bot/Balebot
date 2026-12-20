"""موتور حافظه‌ی زنده‌ی اخبار (Live News Memory): ربات فقط «پیام‌ها» را نمی‌بیند، «ماجرا»ها را به یاد می‌آورد.

کار: هر خبرِ تازه با ماجراهای قبلیِ منتشرشده سنجیده می‌شود و روشن می‌کند
  ۱) به کدام ماجرای جاری مربوط است (یا ماجرای تازه است)؛
  ۲) چه نوعی است: تحولِ تازه (development) | تأییدِ گزارش قبلی (confirmation) | زمینه/توضیح (context) |
     تکرارِ بی‌اطلاعات (repeat) | اصلاح/تناقض با گزارش قبلی (correction).

اصول:
- بدون I/O و بدون AI؛ فقط توابع و داده‌ی کوچک. هیچ تماس شبکه‌ای و هیچ وابستگی تازه‌ای (فقط ماژول‌های خودِ مخزن) ندارد.
- ذخیره‌سازی: داخل همان `state.data` (شاخه‌ی `state`)، بدون زیرساخت تازه. چون این شاخه عمومی است، مثل `dedupe.signature`
  فقط هشِ نمک‌دارِ واژه‌ها ذخیره می‌شود؛ متنِ خوانا (برای زمینه‌ی تحلیل‌گر) فقط رمزشده با `secret_box` و فقط اگر راز موجود باشد.
- حافظه «منبعِ حقیقت» نیست: متنِ ذخیره‌شده خودِ پیامِ ارسال‌شده است، نه خلاصه‌ی AI؛ هر تردید = «ماجرا نیست» و پیام عادی پردازش می‌شود.
- هر خطا/رکورد خراب نادیده گرفته می‌شود؛ حافظه هرگز ارسال را مختل نمی‌کند (فراخوان‌ها در poll.py داخل try هستند).
- رشد حافظه محدود است: نگهداری زمانی (retention)، سقف تعداد ماجرا و سقف اندازه‌ی هر ماجرا.
"""
import hashlib
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field

import dedupe
import secret_box

VERSION = 1

# ---------------------------------------------------------------- ثابت‌ها (آستانه‌ها با آزمون کالیبره شده‌اند: tests/test_story_memory.py)
MAX_TOK = 44            # واژه‌ی اختصاصیِ ذخیره‌شده برای هر ماجرا
MAX_ANCHOR = 24         # لنگر (مکان/نهاد/نام) برای هر ماجرا
MAX_PLACE = 10
MAX_FACTS = 16
MAX_SRC = 6
MAX_UP = 8
MAX_TXT = 360           # نویسه‌ی متنِ رمزشده‌ی آخرین پست
MAX_HEAD = 120          # نویسه‌ی تیترِ رمزشده‌ی اولین پست
MIN_SPEC = 3            # کمتر از این واژه‌ی اختصاصی = متنِ کوتاه/بی‌محتوا؛ ماجرا ساخته یا تطبیق داده نمی‌شود
MIN_SHARED_W = 2.0      # وزنِ مشترکِ لازم برای «هم‌ماجرا»
REL_SHARED_W = 1.2      # وزنِ مشترکِ لازم برای «مرتبط» (فقط پیوند؛ ادغام نمی‌شود)
MIN_COV = 0.30          # پوششِ وزن‌دارِ خبر تازه توسط ماجرا برای «هم‌ماجرا»
COV_NO_ANCHOR = 0.50    # بدون لنگرِ مشترک (مکان/نهاد/نام) فقط با پوششِ بالا هم‌ماجرا حساب می‌شود (جلوگیری از ادغامِ رویدادهای بی‌ربطِ هم‌قالب)
CONFLICT_COV = 0.65     # مکانِ متفاوت در دو طرف: فقط وقتی متن تقریباً یکسان است هم‌ماجرا حساب می‌شود
NOVELTY_DEV = 0.45      # این‌قدر محتوای تازه = تحولِ تازه
COV_REPEAT = 0.80       # پوشش بالاتر از این (بدون واقعیت/لنگر تازه) = تکرار
COV_DROP = 0.85         # شرطِ «قابل حذف» بودنِ تکرار (فقط وقتی لایه‌ی دیگری هم موافق باشد؛ poll.py)
STALE_H = 12.0          # تا این ساعت امتیازِ زمانی کامل است؛ تا پایان پنجره خطی کم می‌شود
ACTIVE_H, COOLING_H = 6.0, 24.0

SOURCE_KINDS = ("development", "confirmation", "context", "repeat", "correction")
KINDS = SOURCE_KINDS + ("new_story", "unknown")


@dataclass
class MemConfig:
    window_h: float = 72.0          # پنجره‌ی تطبیق: ماجرایی که این‌قدر ساعت به‌روز نشده دیگر «جاری» نیست
    retention_h: float = 96.0       # نگهداری رکورد (≥ window)
    max_stories: int = 120
    repeat_h: float = 24.0          # «تکرار» فقط در این پنجره قابل‌حذف است
    text: bool = True               # ذخیره‌ی متن رمزشده (فقط اگر secret_box در دسترس باشد)

    @classmethod
    def from_settings(cls, st):
        def num(name, default, lo, hi=None):
            try:
                v = float(getattr(st, name, default))
            except (TypeError, ValueError):
                v = default
            return max(lo, v if hi is None else min(hi, v))
        w = num("MEMORY_WINDOW_H", 72.0, 1.0, 24 * 30)
        r = max(w, num("MEMORY_RETENTION_H", 96.0, 1.0, 24 * 60))
        return cls(window_h=w, retention_h=r, max_stories=int(num("MEMORY_MAX_STORIES", 120, 10, 2000)),
                   repeat_h=num("MEMORY_REPEAT_H", 24.0, 0.5, 24 * 7), text=bool(getattr(st, "MEMORY_TEXT", True)))


# ---------------------------------------------------------------- نرمال‌سازی فارسی/عربی
_DROP = {ord(c): None for c in "\u200b\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u061c\ufeff\u00ad\u0640ء"}
_SPACES = {0x200c: " ", 0x00a0: " ", 0x2009: " ", 0x202f: " ", 0x2007: " ", 0x2002: " ", 0x2003: " ", 0x3000: " "}
_LETTERS = str.maketrans({
    "ي": "ی", "ى": "ی", "ې": "ی", "ێ": "ی", "ئ": "ی", "ك": "ک", "ڪ": "ک", "ة": "ه", "ۀ": "ه", "ہ": "ه", "ھ": "ه",
    "أ": "ا", "إ": "ا", "ٱ": "ا", "آ": "ا", "ؤ": "و", "٪": "%", "٫": ".", "،": " ", "؛": " ", "؟": " ",
})
_DIAC = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_YY = re.compile("ی{2,}")
_THOUSANDS = re.compile(r"(?<=\d)[,٬](?=\d{3}(?!\d))")
_MI_PREFIX = re.compile(r"\b(ن?می)(?=(?:شود|شد|شوند|کند|کرد|کنند|گردد|رسد|رسید|آید|آمد|دهد|داد|دهند|گوید|گفت|باشد|دارد|خواهد|توان|رود|رفت|ماند|افتد|گیرد|گرفت)\b)")
_VARIANTS = (("مسوول", "مسیول"), ("مسیولین", "مسیول"), ("نخست وزیر", "نخستوزیر"), ("رییس جمهور", "رییسجمهور"))


def normalize(text):
    """یکدست‌سازی یونیکد/فارسی/عربی: NFKC، ZWNJ/ZWJ/RLM، همزه و ألف، ی/ک عربی، ارقام، جداکننده‌ی هزارگان، «می‌شود»/«میشود»."""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = t.translate(_DROP).translate(_SPACES)
    t = _DIAC.sub("", t).lower().translate(dedupe._DIGITS).translate(_LETTERS)
    t = _THOUSANDS.sub("", t)
    t = _YY.sub("ی", t)
    t = _MI_PREFIX.sub(r"\1 ", t)
    for a, b in _VARIANTS:
        t = t.replace(a, b)
    return t


def _N(s):
    return normalize(s)


def _set(words):
    return {w for x in words.split() for w in [normalize(x)] if w}


# ---------------------------------------------------------------- واژگان (همه از همان normalize می‌گذرند تا با متن یکدست باشند)
STOP = {normalize(w) for w in dedupe.STOP} | _set("شدند شدن کردند کردن هستند بودند داشت داشتند دارند کنند شوند گفتند ان این انها انچه بنابراین همچنین البته حتی تنها فقط بیش کمتر دیگر پیش پس هنوز اکنون همین همان")
GENERIC = _set("""حمله خبر گزارش اعلام رسانه منبع منابع مقام مقامات دولت کشور نیرو رسمی امروز دیروز فردا شب صبح ساعت روز گفت افزود جدید اخیر منطقه
شهر استان مردم وزارت سخنگو اظهار بیانیه خبرگزاری اخرین ادامه تحول اتفاق حادثه وضعیت رخ داد شد قیمت نرخ بازار افزایش کاهش رشد افت
نفر تن عضو مورد بخش برخی چند چندین تعدادی تعداد اعلام ارائه انجام اقدام اقدامات برنامه طرح جلسه نشست دیدار سفر گفتگو مصاحبه
ایرنا ایسنا تسنیم فارس مهر خبرگزاری فوری اختصاصی ویژه عکس فیلم ویدیو تصویر لحظه""")
GAZETTEER = _set("""سپاه ارتش ناتو حماس حزبالله حوثی انصارالله پنتاگون موساد کاخ سفید کنگره کرملین اوپک آژانس برجام شورای امنیت سازمان ملل
اتحادیه اروپا بانک مرکزی مجلس قوه قضاییه ترامپ بایدن نتانیاهو پوتین زلنسکی اردوغان خامنهای پزشکیان رئیسی هرمز تنگه باب المندب
خلیج فارس دریای عمان سرخ خزر فلسطین کرانه باختری نوار غزه جولان قفقاز بوشهر نطنز فردو اصفهان بندرعباس چابهار پارس جنوبی
دلار طلا سکه بورس بیتکوین نفت برنت""")
TITLES = _set("رییس رییسجمهور وزیر سخنگوی فرمانده نخستوزیر سفیر دبیرکل استاندار شهردار نماینده امام سردار ژنرال سرلشکر آقای خانم دکتر مهندس")
PLACES = {normalize(p) for p in dedupe.PLACES_RAW}
TICK_UNITS = _set("تومان ریال دلار یورو درصد % ریشتر واحد امتیاز نقطه دلاری یورویی")
TIME_UNITS = _set("روز ماه سال ساعت دقیقه ثانیه شنبه هفته صبح شب عصر بامداد نیمه")
MULTIPLIERS = {normalize("هزار"): 1e3, normalize("میلیون"): 1e6, normalize("میلیارد"): 1e9}
NUMWORDS = {normalize(k): v for k, v in {"دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "بیست": 20, "چهل": 40,
                                       "پنجاه": 50, "شصت": 60, "هفتاد": 70, "هشتاد": 80, "نود": 90, "صد": 100}.items()}
_PROTECT = _set("ساختمان سازمان پشتیبان نگهبان مهمان میهمان خیابان کاروان فرمان آسمان")

MARKERS = {
    "correction": [normalize(p) for p in (
        "اصلاحیه", "تصحیح", "اصلاح شد", "اصلاح می‌شود", "اشتباه بود", "اشتباهی", "خبر قبلی", "ویرایش", "تکذیب", "رد شد", "کذب", "شایعه",
        "بی‌اساس", "نادرست", "غلط", "correction", "retract", "denied", "denies")],
    "confirmation": [normalize(p) for p in (
        "تأیید شد", "تأیید کرد", "تأیید کردند", "تأیید می‌کند", "تأییدشد", "تصدیق", "رسما", "قطعی شد", "اعلام رسمی", "confirmed", "confirms")],
    "uncertain": [normalize(p) for p in (
        "ادعا", "مدعی", "احتمالا", "گزارش‌های اولیه", "گزارش های اولیه", "به گفته منابع", "منابع ناشناس", "غیررسمی", "غیر رسمی",
        "شنیده می‌شود", "تأیید نشده", "تأیید نشد", "تأیید نکرد", "تأیید نمی‌کند", "هنوز تأیید", "unconfirmed", "reportedly", "alleged")],
    "commentary": [normalize(p) for p in (
        "تحلیل", "تحلیلگر", "تحلیلگران", "کارشناس", "کارشناسان", "نظر", "معتقد", "ارزیابی", "یادداشت", "واکنش", "به نظر", "می‌گویند",
        "پیامی به", "چه معنایی", "analysis", "opinion")],
}
_NEG_CONFIRM = re.compile("|".join(re.escape(normalize(p)) for p in ("تأیید نشده", "تأیید نشد", "تأیید نکرد", "تأیید نمی‌کند", "هنوز تأیید")))


def _stem(w):
    for _ in range(2):
        n = len(w)
        if w in _PROTECT:
            break
        if n >= 5 and w.endswith("های"):
            w = w[:-3]
        elif n >= 5 and w.endswith("ها"):
            w = w[:-2]
        elif n >= 7 and w.endswith(("ات", "ین", "ان")):
            w = w[:-2]
        elif n >= 5 and w.endswith("ی"):
            w = w[:-1]
        else:
            break
    return w


_STEMMED = lambda s: {_stem(w) for w in s}     # noqa: E731
GENERIC_S, GAZ_S, TITLES_S, PLACES_S = _STEMMED(GENERIC), _STEMMED(GAZETTEER), _STEMMED(TITLES), _STEMMED(PLACES)
TICK_S, TIME_S = _STEMMED(TICK_UNITS), _STEMMED(TIME_UNITS)
# کشورهای «بازیگر» (در رویدادهای منطقه‌های دیگر هم می‌آیند): وجودشان نشانه‌ی هم‌مکانی نیست و در تضاد مکان شمرده نمی‌شوند
ACTORS = _STEMMED(_set("آمریکا اسرائیل روسیه چین انگلیس بریتانیا فرانسه آلمان ترکیه ژاپن هند ناتو"))
_LATIN_PROPER = re.compile(r"\b(?:[A-Z][A-Za-z]{2,}|[A-Z]{2,})\b")
_NUM = re.compile(r"(?<![\w.:/])(\d+(?:\.\d+)?)(?![\w:/]|\.\d)(?:\s*(هزار|میلیون|میلیارد|%))?(?:\s+([^\W\d_]{2,}))?")
_NUMW_RE = re.compile(r"\b(" + "|".join(map(re.escape, sorted(NUMWORDS, key=len, reverse=True))) + r")(?=\s+[^\W\d_])")
_SALT = [None]


def _salt():
    if _SALT[0] is None:
        _SALT[0] = (os.environ.get("TG_API_HASH", "") + "|story-memory").encode()
    return _SALT[0]


def H(s):
    """هش نمک‌دارِ ۴بایتی (۸ هگز)؛ همان قرارداد حریم خصوصیِ dedupe.signature."""
    return hashlib.blake2b(_salt() + str(s).encode("utf-8"), digest_size=4).hexdigest()


_HEX8 = re.compile(r"^[0-9a-f]{8}$")


# ---------------------------------------------------------------- ویژگی‌های یک خبر
@dataclass
class Feat:
    toks: list = field(default_factory=list)        # واژه‌های اختصاصی (ریشه‌شده، بدون ایست‌واژه/عمومی/عدد)، بدون تکرار، به ترتیب
    anchors: set = field(default_factory=set)       # لنگرها: مکان/نهاد/نامِ اشخاص (ریشه)
    places: set = field(default_factory=set)
    facts: set = field(default_factory=set)         # {(واحد، مقدار)} فقط شمارشی (نه نرخ/ریشتر/ساعت)
    marks: set = field(default_factory=set)
    head: str = ""


def features(text):
    raw = str(text or "")
    norm = normalize(raw)
    f = Feat(head=" ".join(raw.split())[:MAX_HEAD])
    words = re.findall(r"\w+", norm)
    plain = " " + " ".join(words) + " "
    for kind, phrases in MARKERS.items():
        scan = _NEG_CONFIRM.sub(" ", plain) if kind == "confirmation" else plain
        if any((" " + " ".join(re.findall(r"\w+", p)) + " ") in scan for p in phrases):
            f.marks.add(kind)
    seen, out = set(), []
    prev_title = 0
    for w in words:
        if w.isdigit():
            prev_title = 0
            continue
        s = _stem(w)
        if prev_title > 0 and s not in STOP and len(s) >= 2:
            f.anchors.add(s)                         # «وزیر X»، «سخنگوی Y»: نامِ پس از عنوان
            prev_title -= 1
        else:
            prev_title = 0
        if s in TITLES_S:
            prev_title = 2
        if s in STOP or len(s) < 2 or s in seen or w in NUMWORDS:
            continue
        seen.add(s)
        if s in PLACES_S:
            f.places.add(s)
            f.anchors.add(s)
        elif s in GAZ_S:
            f.anchors.add(s)
        if s in GENERIC_S or s in TITLES_S:
            continue
        out.append(s)
    for m in _LATIN_PROPER.finditer(unicodedata.normalize("NFKC", raw)):
        s = m.group(0).lower()
        f.anchors.add(s)
        if s not in seen:
            seen.add(s)
            out.append(s)
    f.toks = out[:80]
    f.anchors = set(sorted(f.anchors)[:MAX_ANCHOR * 2])
    # واقعیت‌های عددی: «۲ نفتکش»، «۶۰ هزار نفر». واحد تکراریِ ساعت/نرخ حذف می‌شود (نوسان عدد = واقعیتِ تازه نیست)
    numnorm = _NUMW_RE.sub(lambda m: str(NUMWORDS[m.group(1)]), norm)
    for m in _NUM.finditer(numnorm):
        try:
            val = float(m.group(1)) * MULTIPLIERS.get(m.group(2) or "", 1.0)
        except ValueError:
            continue
        unit = _stem(m.group(3)) if m.group(3) else ("%" if m.group(2) == "%" else "")
        if not unit or unit in STOP or unit in TICK_S or unit in TIME_S or unit.isdigit():
            continue
        f.facts.add((unit, round(val, 3)))
    return f


# ---------------------------------------------------------------- نتیجه‌ی سنجش
@dataclass
class Assessment:
    relation: str = "none"          # none | related | same
    sid: str = ""
    kind: str = "new_story"         # KINDS
    score: float = 0.0
    cov: float = 0.0                # پوششِ وزن‌دارِ خبر تازه توسط ماجرا (۰..۱)
    conf: float = 0.0
    age_h: float = 0.0              # ساعت از آخرین به‌روزرسانیِ ماجرا
    span_h: float = 0.0             # ساعت از اولین پست ماجرا
    posts: int = 0
    srcs: int = 0
    new_anchors: int = 0
    new_facts: int = 0
    changed_facts: int = 0
    conflict: bool = False
    droppable: bool = False
    status: str = ""
    related_sid: str = ""
    reasons: list = field(default_factory=list)

    @property
    def matched(self):
        return self.relation == "same"

    def signal(self):
        """سیگنالِ «حافظه» برای شورا (council.py): فقط عدد و برچسب، هیچ متنی از پیام ندارد. None = چیزی برای گفتن نیست."""
        if self.relation != "same":
            return None
        if self.droppable:
            stance = "dup"
        elif self.kind in ("development", "correction"):
            stance = "new"
        else:
            stance = "unsure"
        note = (f"persisted story memory: matches an earlier post of ours ({self.age_h:.0f}h ago; {self.posts} post(s) over {self.span_h:.0f}h, "
                f"{self.srcs} source(s)); local check: {self.kind} (new-content {100 - round(self.cov * 100)}%"
                + (f", {self.new_facts + self.changed_facts} new/changed figure(s)" if self.new_facts or self.changed_facts else "")
                + (f", {self.new_anchors} new entity/place" if self.new_anchors else "")
                + (", conflicts with an earlier figure" if self.conflict else "") + ")")
        return {"layer": "memory", "stance": stance, "note": note}

    def brief(self):
        return {"relation": self.relation, "sid": self.sid, "kind": self.kind, "cov": round(self.cov, 2), "conf": round(self.conf, 2),
                "age_h": round(self.age_h, 1), "posts": self.posts, "droppable": self.droppable, "conflict": self.conflict}


# ---------------------------------------------------------------- پاک‌سازیِ رکوردها (بارگذاری امن)
def _ints(v, lo=0):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= lo else None


def _hexlist(s, cap):
    if not isinstance(s, str):
        return ""
    return " ".join([x for x in s.split() if _HEX8.match(x)][-cap:])


def _box(b):
    return b if isinstance(b, dict) and all(isinstance(b.get(k), str) for k in ("n", "c", "t")) and b.get("v") == secret_box.VERSION else None


def clean_story(raw):
    """رکورد خام → رکورد معتبر یا None (خراب = دور انداخته می‌شود؛ بقیه‌ی حافظه سالم می‌ماند)."""
    if not isinstance(raw, dict):
        return None
    t0, t1, n = _ints(raw.get("t0")), _ints(raw.get("t1")), _ints(raw.get("n"), 1)
    if t0 is None or t1 is None or n is None or t1 < t0:
        return None
    tk = _hexlist(raw.get("tk"), MAX_TOK)
    if len(tk.split()) < 1:
        return None
    facts = []
    for x in raw.get("fx") or []:
        if isinstance(x, list) and len(x) == 5 and isinstance(x[0], str) and _HEX8.match(x[0]) \
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in x[1:]):
            facts.append([x[0], float(x[1]), int(x[2]) & 0x3f, 1 if x[3] else 0, int(x[4])])
    ups = []
    for x in raw.get("up") or []:
        if isinstance(x, list) and len(x) == 3 and isinstance(x[0], (int, float)) and x[1] in KINDS and isinstance(x[2], str) and re.match(r"^[0-9a-f]{0,8}$", x[2]):
            ups.append([int(x[0]), x[1], x[2]])
    st = {"t0": t0, "t1": t1, "n": min(n, 10 ** 6), "tp": raw.get("tp") if isinstance(raw.get("tp"), str) and len(raw.get("tp")) <= 16 else "",
          "tk": tk, "an": _hexlist(raw.get("an"), MAX_ANCHOR), "pl": _hexlist(raw.get("pl"), MAX_PLACE),
          "fx": facts[-MAX_FACTS:], "sr": [s for s in (raw.get("sr") or []) if isinstance(s, str) and re.match(r"^[0-9a-zA-Z]{1,12}$", s)][:MAX_SRC],
          "up": ups[-MAX_UP:], "lk": raw.get("lk") if isinstance(raw.get("lk"), str) and re.match(r"^[0-9a-f]{8}$", raw.get("lk")) else "",
          "co": _ints(raw.get("co")) or 0}
    for slot in ("tx", "hd"):
        b = _box(raw.get(slot))
        st[slot] = b
    return st


def load_into(data, loaded):
    """مثل dup_manager.load_into: از state خوانده‌شده (loaded) به state.data می‌ریزد؛ ساختارِ خراب = حافظه‌ی خالی، نه خطا."""
    store = {"v": VERSION, "seq": 0, "stories": {}, "bad": 0}
    if isinstance(loaded, dict) and "story_mem" not in loaded and loaded:
        return                                          # state بدون این بخش (حافظه همیشه خاموش بوده): چیزی ساخته/نوشته نمی‌شود؛ from_state تنبل می‌سازد
    try:
        raw = loaded.get("story_mem") if isinstance(loaded, dict) else None
        if isinstance(raw, dict) and raw.get("v") == VERSION and isinstance(raw.get("stories"), dict):
            store["seq"] = _ints(raw.get("seq")) or 0
            for sid, s in raw["stories"].items():
                cs = clean_story(s) if isinstance(sid, str) and _HEX8.match(sid) else None
                if cs is None:
                    store["bad"] += 1
                else:
                    store["stories"][sid] = cs
            store["bad"] += _ints(raw.get("bad")) or 0
            store["bad"] = min(store["bad"], 10 ** 6)
    except Exception:                                   # noqa: BLE001  هر ساختار عجیب = حافظه‌ی خالی
        store = {"v": VERSION, "seq": 0, "stories": {}, "bad": 0}
    data["story_mem"] = store


# ---------------------------------------------------------------- موتور
class StoryMemory:
    def __init__(self, store=None, cfg=None, on_change=None):
        self.cfg = cfg or MemConfig()
        self.store = store if isinstance(store, dict) and isinstance(store.get("stories"), dict) else {"v": VERSION, "seq": 0, "stories": {}, "bad": 0}
        self._on_change = on_change or (lambda: None)
        self._idx = None
        self._plain = {}
        self.last_error = ""

    # ---- ساخت از state/settings
    @classmethod
    def from_state(cls, state, st):
        mode = str(getattr(st, "MEMORY_MODE", "off") or "off").lower()
        if mode not in ("shadow", "on"):
            return None
        if not isinstance(state.data.get("story_mem"), dict):
            load_into(state.data, {})
        mem = cls(state.data["story_mem"], MemConfig.from_settings(st), lambda: setattr(state, "dirty", True))
        mem.mode = mode
        mem.prune(time.time())
        return mem

    mode = "on"

    @property
    def stories(self):
        return self.store["stories"]

    # ---- نمایه‌ی وارونه: واژه → ماجراها (ارزان؛ فقط وقتی حافظه عوض شده بازسازی می‌شود)
    def _index(self):
        if self._idx is None:
            idx, df = {}, {}
            for sid, s in self.stories.items():
                for h in set(s["tk"].split()):
                    idx.setdefault(h, set()).add(sid)
                    df[h] = df.get(h, 0) + 1
            self._idx = (idx, df)
        return self._idx

    def _touch(self):
        self._idx = None
        self._on_change()

    # ---- متنِ رمزشده
    def _seal(self, sid, slot, plain):
        if not (self.cfg.text and plain and secret_box.available()):
            return None
        try:
            return secret_box.seal(plain, f"smem|{sid}|{slot}")
        except Exception:                               # noqa: BLE001
            return None

    def text_of(self, sid, slot="tx"):
        """متنِ خوانای آخرین پستِ ماجرا (همان پیامِ ارسال‌شده، نه خلاصه‌ی AI) یا ''؛ خرابی/راز عوض‌شده = ''."""
        if (sid, slot) in self._plain:
            return self._plain[(sid, slot)]
        s = self.stories.get(sid)
        box = s.get(slot) if s else None
        if not box:
            return ""
        try:
            return secret_box.open_(box, f"smem|{sid}|{slot}")
        except Exception:                               # noqa: BLE001
            return ""

    # ---- سنجش (فقط‌خواندنی)
    def assess(self, text, now=None):
        now = time.time() if now is None else now
        a = Assessment()
        f = features(text)
        if len(f.toks) < MIN_SPEC or not self.stories:
            a.kind = "new_story" if len(f.toks) >= MIN_SPEC else "unknown"
            return a
        idx, df = self._index()
        n_st = len(self.stories)
        actor_h = {H("t|" + x) for x in ACTORS}
        th = {t: H("t|" + t) for t in f.toks}
        ah = {a_: H("t|" + a_) for a_ in f.anchors}
        w = {}
        for t, h in th.items():
            wt = 1.5 if t in f.anchors else 1.0
            if n_st >= 12:
                wt *= max(0.4, 1.0 - df.get(h, 0) / n_st)
            w[h] = wt
        total = sum(w.values()) or 1.0
        votes = {}
        for h in w:
            for sid in idx.get(h, ()):
                votes[sid] = votes.get(sid, 0) + 1
        best, best_rel = None, None
        for sid, _ in sorted(votes.items(), key=lambda kv: -kv[1])[:10]:
            s = self.stories[sid]
            age = (now - s["t1"]) / 3600.0
            if age > self.cfg.window_h or age < -1:     # ساعتِ نادرست/آینده یا ماجرای کهنه: وارد تطبیق نمی‌شود
                continue
            known = set(s["tk"].split())
            shared = [h for h in w if h in known]
            wt = sum(w[h] for h in shared)
            sh_anchor = [h for t, h in th.items() if t in f.anchors and h in known]
            cov = wt / total
            places_s = set(s["pl"].split()) - actor_h
            places_p = {H("t|" + p) for p in f.places - ACTORS}
            conflict = bool(places_s and places_p and not (places_s & places_p))
            rare = sum(1 for h in shared if df.get(h, 0) <= max(2, 0.25 * n_st))
            recency = 1.0 if age <= STALE_H else max(0.6, 1.0 - 0.4 * (age - STALE_H) / max(1.0, self.cfg.window_h - STALE_H))
            same = (wt >= MIN_SHARED_W and cov >= MIN_COV and (bool(sh_anchor) or (rare >= 3 and cov >= COV_NO_ANCHOR))
                    and (not conflict or cov >= CONFLICT_COV))
            rel = wt >= REL_SHARED_W and bool(sh_anchor)
            rec = (cov * recency, sid, s, age, cov, wt, conflict)
            if same and (best is None or rec[0] > best[0]):
                best = rec
            elif rel and not same and (best_rel is None or rec[0] > best_rel[0]):
                best_rel = rec
        if best is None:
            a.kind = "new_story"
            if best_rel:
                a.relation, a.related_sid, a.cov, a.age_h = "related", best_rel[1], best_rel[4], best_rel[3]
            return a
        score, sid, s, age, cov, wt, conflict = best
        a.relation, a.sid, a.score, a.cov, a.age_h = "same", sid, score, cov, age
        a.posts, a.span_h, a.srcs = s["n"], (s["t1"] - s["t0"]) / 3600.0, len(s["sr"])
        a.status = self.status_of(s, now)
        known_a = set(s["an"].split())
        a.new_anchors = sum(1 for h in ah.values() if h not in known_a)
        known_facts = {(x[0], x[1]) for x in s["fx"]}
        known_units = {x[0] for x in s["fx"]}
        new_f = changed = dec = 0
        for unit, val in f.facts:
            uh = H("u|" + unit)
            if (uh, val) in known_facts:
                continue
            if uh in known_units:
                changed += 1
                old = [x[1] for x in s["fx"] if x[0] == uh]
                if old and val < max(old):
                    dec += 1
            else:
                new_f += 1
        a.new_facts, a.changed_facts = new_f, changed
        a.conflict = bool(dec or conflict)
        a.kind, a.conf = self._classify(a, f, s, dec, conflict, cov, wt)
        a.droppable = (a.kind == "repeat" and cov >= COV_DROP and a.age_h <= self.cfg.repeat_h and not (new_f or changed or a.new_anchors)
                       and not f.marks & {"correction"} and not conflict)
        return a

    @staticmethod
    def status_of(s, now):
        age = (now - s["t1"]) / 3600.0
        if s.get("co") and now - s["co"] < 24 * 3600 and s["co"] >= s["t1"] - 1:
            return "corrected"
        return "active" if age <= ACTIVE_H else ("cooling" if age <= COOLING_H else "dormant")

    @staticmethod
    def _classify(a, f, s, dec, conflict, cov, wt):
        novelty = 1.0 - cov
        marks = f.marks
        if "correction" in marks:
            return "correction", 0.9
        if dec and cov >= 0.45:
            return "correction", 0.7                      # عدد شمارشیِ کمتر از گزارش قبلی با متنِ هم‌پوشان = تناقض
        if a.new_facts or a.changed_facts:
            return "development", min(0.95, 0.65 + 0.1 * (a.new_facts + a.changed_facts))
        if a.new_anchors and novelty >= 0.2:
            return "development", 0.7
        if novelty >= NOVELTY_DEV:
            if "commentary" in marks:
                return "context", 0.65
            return "development", min(0.9, 0.5 + novelty / 2)
        if "confirmation" in marks and cov >= 0.45:
            return "confirmation", 0.8
        if "commentary" in marks:
            return "context", 0.7
        if cov >= COV_REPEAT:
            return "repeat", min(0.98, 0.5 + cov / 2)
        return "context", 0.5

    def related_text(self, a):
        """متنِ آخرین پستِ ماجرای هم‌ماجرا برای زمینه‌ی تحلیل‌گر (یا '')؛ فقط وقتی تطبیق قطعی است."""
        return self.text_of(a.sid) if a is not None and a.relation == "same" and a.sid else ""

    # ---- ثبت (پس از ارسال موفق). هم‌توان (idempotent): ثبتِ دوباره‌ی همان خبر چیزی نمی‌افزاید
    def record(self, text, now=None, src="", topic="", assessment=None):
        now = time.time() if now is None else now
        f = features(text)
        if len(f.toks) < MIN_SPEC:
            return None
        a = assessment if (assessment is not None and (assessment.relation != "same" or assessment.sid in self.stories)) else self.assess(text, now)
        ck = H("c|" + " ".join(sorted(f.toks)[:14]))[:6]
        src = re.sub(r"[^0-9a-zA-Z]", "", str(src or ""))[:8]
        plain = " ".join(str(text).split())
        th = [H("t|" + t) for t in f.toks]
        s = self.stories.get(a.sid) if a.relation == "same" else None
        if s is not None and any(u[2] == ck for u in s["up"]):
            if src and src not in s["sr"] and len(s["sr"]) < MAX_SRC:
                s["sr"].append(src)                       # همان خبر از منبعی دیگر: فقط «منبع مستقل» به شمار می‌آید
                self._touch()
            self._bump_facts(s, f, src, now, touch_only=True)
            return a.sid
        if s is None:
            self.store["seq"] = (self.store.get("seq") or 0) + 1
            sid = H(f"S|{self.store['seq']}|{' '.join(f.toks[:6])}|{int(now)}")
            while sid in self.stories:
                sid = H(sid + "x")
            s = {"t0": int(now), "t1": int(now), "n": 0, "tp": "", "tk": "", "an": "", "pl": "", "fx": [], "sr": [], "up": [],
                 "lk": a.related_sid if a.relation == "related" else "", "co": 0, "tx": None, "hd": self._seal(sid, "hd", f.head)}
            self.stories[sid] = s
            self._plain[(sid, "hd")] = f.head
            kind = "new_story"
        else:
            sid, kind = a.sid, a.kind
        s["t1"] = max(s["t1"], int(now))
        s["n"] += 1
        s["tk"] = " ".join((s["tk"].split() + [h for h in th if h not in set(s["tk"].split())])[-MAX_TOK:])
        s["an"] = " ".join((s["an"].split() + [h for h in (H("t|" + x) for x in sorted(f.anchors)) if h not in set(s["an"].split())])[-MAX_ANCHOR:])
        s["pl"] = " ".join((s["pl"].split() + [h for h in (H("t|" + x) for x in sorted(f.places)) if h not in set(s["pl"].split())])[-MAX_PLACE:])
        if topic and isinstance(topic, str) and len(topic) <= 16:
            s["tp"] = topic
        if src and src not in s["sr"]:
            s["sr"] = (s["sr"] + [src])[-MAX_SRC:]
        self._bump_facts(s, f, src, now)
        s["up"] = (s["up"] + [[int(now), kind if kind in KINDS else "unknown", ck]])[-MAX_UP:]
        if kind == "correction":
            s["co"] = int(now)
        s["tx"] = self._seal(sid, "tx", plain[:MAX_TXT])
        self._plain[(sid, "tx")] = plain[:MAX_TXT]
        self.prune(now)
        self._touch()
        return sid

    def _bump_facts(self, s, f, src, now, touch_only=False):
        bit = 0
        if src and src in s["sr"]:
            bit = 1 << s["sr"].index(src)
        unc = 1 if ("uncertain" in f.marks and "confirmation" not in f.marks) else 0
        changed = False
        for unit, val in sorted(f.facts):
            uh = H("u|" + unit)
            hit = next((x for x in s["fx"] if x[0] == uh and x[1] == val), None)
            if hit:
                if bit and not hit[2] & bit:
                    hit[2] |= bit
                    changed = True
                if not unc and hit[3]:
                    hit[3] = 0
                    changed = True
            elif not touch_only:
                s["fx"] = (s["fx"] + [[uh, val, bit, unc, int(now)]])[-MAX_FACTS:]
                changed = True
        if changed and touch_only:
            self._touch()

    # ---- مدیریت حافظه
    def prune(self, now=None):
        now = time.time() if now is None else now
        st = self.stories
        n0 = len(st)
        for sid in [k for k, v in st.items() if now - v["t1"] > self.cfg.retention_h * 3600 or v["t1"] - now > 3600]:
            del st[sid]
        if len(st) > self.cfg.max_stories:
            for sid in sorted(st, key=lambda k: st[k]["t1"])[: len(st) - self.cfg.max_stories]:
                del st[sid]
        for key in [k for k in self._plain if k[0] not in st]:
            del self._plain[key]
        removed = n0 - len(st)
        if removed:
            self._touch()
        return removed

    def stats(self):
        return {"stories": len(self.stories), "bad": int(self.store.get("bad") or 0), "mode": self.mode,
                "facts": sum(len(s["fx"]) for s in self.stories.values()), "text": bool(self.cfg.text and secret_box.available())}

    # ---- یادداشتِ زمینه‌ی AI (اختیاری): اعتبارسنجی سخت‌گیرانه؛ هر تردید = بدون یادداشت
    def validate_note(self, note, text, a, old_text=""):
        n = " ".join(str(note or "").split())
        if not (12 <= len(n) <= 180) or a is None or a.relation != "same" or a.kind not in ("development", "correction"):
            return ""
        if re.search(r"https?://|www\.|@\w|#\w|t\.me", n, re.I):
            return ""
        nn, base = normalize(n), normalize(f"{text} {old_text}")
        digits = set(re.findall(r"\d+(?:\.\d+)?", nn))
        if not digits <= set(re.findall(r"\d+(?:\.\d+)?", base)):
            return ""                                     # عددِ تازه = ادعای ساختگی؛ رد
        a_toks, b_toks = set(features(n).toks), set(features(text).toks)
        if not a_toks:
            return ""
        if len(a_toks & b_toks) / len(a_toks) > 0.7 or nn in normalize(text):
            return ""                                     # تکرارِ تیتر/متن
        return n


def from_env_settings(state, settings):
    """نقطه‌ی ورود poll.py؛ MEMORY_MODE=off ⇒ None (هیچ اثری ندارد)."""
    return StoryMemory.from_state(state, settings)
