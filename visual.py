"""سیستم طراحی بصریِ یکپارچه برای پست‌های کانال (بله + تلگرام): طیف رنگی موضوع، قاب هوشمند، برچسب پویا و پایان‌بندی.

اصول (مثل presentation.py / render.py):
- فقط توابع خالص؛ بدون I/O، بدون وابستگی تازه، بدون تصویر. همان ورودی = همان خروجی (قطعی).
- فقط از «متای موجود» استفاده می‌کند: اهمیت (imp)، موضوع (topic)، قضاوت تحلیل‌گر (fu/of) و یادداشت ادامه‌ی ماجرا (reply_note).
  هیچ سطح اهمیت یا برچسبی ساخته نمی‌شود؛ متای نامشخص ⇒ قاب «عادی» و بدون برچسب.
- فقط «شکل» عوض می‌شود؛ متن، لینک‌ها، منبع و امضا (SIGNATURE) دست‌نخورده می‌مانند. امضا همچنان آخرین بخش پیام است.
- idempotent: متنی که قبلاً با همین سیستم قالب‌بندی شده (already_styled) دوباره قالب نمی‌گیرد.
- یکپارچه با لایه‌ی رندر: render.build_post/to_plain/to_html/to_md از این ماژول می‌خوانند؛ quote.py (Smart Quote) قاب‌ها را می‌شناسد.

تنظیمات (متغیر محیطی یا هم‌نام در settings): VISUAL_STYLE (پیش‌فرض off) | VISUAL_LABELS (en|fa) | VISUAL_ENDING (on) | VISUAL_TECH (on).

طیف رنگی (یونیکدِ مشترک بله/تلگرام؛ یک مربع رنگی در سربرگ، نه چند ایموجی):
    فوری 🟧 نارنجی زنده | سیاسی 🟥 قرمز تیره | اقتصاد 🟩 زمردی | علم 🟪 بنفش | فناوری 🟦 آبی الکتریکی
    بین‌الملل 🔷 فیروزه‌ای تیره (یونیکد مربعِ فیروزه‌ای ندارد؛ لوزیِ آبی نزدیک‌ترین است) | عمومی ⬜ نقره‌ای
    موضوع‌های دیگر (نظامی، اجتماعی، حوادث، ورزش، سلامت، فرهنگ) = «عمومی». «فناوری» موضوعِ جدایی در متای AI ندارد؛
    فقط وقتی موضوع «علم_و_فناوری» است و دست‌کم دو واژه‌ی فناوریِ مشخص در متن هست (tech=True) فناوری حساب می‌شود.

قاب‌ها (نوع خط جداکننده + پایان‌بندی هم‌خانواده):
    breaking  (اهمیت ۵)           ━━━━━━━━━━━━━━   پررنگ و پرتضاد
    important (اهمیت ۴)           ──────────────   هدرِ برجسته و برازنده
    analysis  (قضاوت «تفسیر»)     ┄┄┄┄┄┄┄┄┄┄┄┄┄┄   آرام و ساختاریافته
    normal    (بقیه/نامشخص)       ╌╌╌╌╌╌╌╌╌╌       مینیمال
    پایان‌بندی: «━━━ ◆ ━━━» با همان نویسه‌ی قاب، درست قبل از امضا.

برچسب‌ها (حداکثر دو تا، بدون تکرار؛ فقط با پشتوانه‌ی متا):
    BREAKING = اهمیت ۵ | IMPORTANT = اهمیت ۴ | DEVELOPING = fu=development | ANALYSIS = fu=commentary
    UPDATE = ادامه‌ی ماجرا بدون برچسب قوی‌تر و بدون یادداشت «↩️ ادامه‌ی خبر» | ECONOMY / TECHNOLOGY = فقط وقتی برچسب دیگری نیست و موضوع
    جای دیگری (هشتگ پانویس) نیامده (category=True)؛ وگرنه موضوع دو بار تکرار می‌شد.
    VERIFIED = فقط اگر متا صراحتاً verified=True داشته باشد (هیچ‌جای پروژه آن را نمی‌سازد؛ هرگز حدس زده نمی‌شود).
"""
import os
import re
from dataclasses import dataclass

ACCENTS = {
    "breaking": "🟧", "politics": "🟥", "technology": "🟦", "economy": "🟩",
    "science": "🟪", "world": "🔷", "general": "⬜",
}
ACCENT_GLYPHS = tuple(dict.fromkeys(ACCENTS.values()))

# موضوع (کلیدهای presentation.TOPICS) → هویت رنگی؛ هر چیز دیگر = general
_IDENTITY = {"politics": "politics", "economy": "economy", "science": "science", "world": "world"}

LABELS = {                      # کلید: (انگلیسی، فارسی)
    "breaking": ("BREAKING", "فوری"),
    "important": ("IMPORTANT", "مهم"),
    "developing": ("DEVELOPING", "تحول تازه"),
    "analysis": ("ANALYSIS", "تحلیلی"),
    "update": ("UPDATE", "ادامه"),
    "technology": ("TECHNOLOGY", "فناوری"),
    "economy": ("ECONOMY", "اقتصاد"),
    "verified": ("VERIFIED", "تأییدشده"),
}
MAX_LABELS = 2

FRAME_CHAR = {"breaking": "━", "important": "─", "analysis": "┄", "normal": "╌"}
FRAME_LEN = {"breaking": 14, "important": 14, "analysis": 14, "normal": 10}
_CHARS = "".join(FRAME_CHAR.values())
_RULE_RE = re.compile(r"^[%s]{6,}$" % _CHARS)
_END_RE = re.compile(r"^[%s]{3} ◆ [%s]{3}$" % (_CHARS, _CHARS))

# واژه‌های مشخصِ فناوری؛ فقط داخل موضوع «علم_و_فناوری» و با حداقل دو واژه‌ی متفاوت (محافظه‌کارانه)
_TECH_FA = ("هوش مصنوعی", "تراشه", "پردازنده", "نرم افزار", "اپلیکیشن", "اینترنت", "گوشی", "سیستم عامل", "رایانه", "کامپیوتر",
            "آیفون", "اندروید", "اپل", "گوگل", "مایکروسافت", "انویدیا", "اینتل", "سامسونگ", "تسلا", "اوپن ای آی", "چت جی پی تی", "استارلینک", "سرور")
_TECH_EN = re.compile(r"\b(AI|ChatGPT|OpenAI|Apple|Google|Microsoft|Nvidia|Intel|Samsung|Tesla|iPhone|Android|chip|software|internet|robot)\b", re.I)


@dataclass
class Style:
    identity: str = "general"      # politics/economy/science/world/technology/general
    accent: str = ACCENTS["general"]
    labels: tuple = ()             # کلیدهای LABELS (حداکثر MAX_LABELS)
    frame: str = "normal"          # breaking/important/analysis/normal

    @property
    def rule(self):
        return FRAME_CHAR[self.frame] * FRAME_LEN[self.frame]

    @property
    def ending(self):
        c = FRAME_CHAR[self.frame] * 3
        return f"{c} ◆ {c}"


def _env_flag(name, default):
    v = os.environ.get(name, "").strip().lower()
    return default if not v else v in ("1", "on", "true", "yes", "روشن")


def flag(cfg, name, default):
    """تنظیم روشن/خاموش: اول cfg (settings، اگر همین نام را داشته باشد)، بعد متغیر محیطی، بعد پیش‌فرض."""
    v = getattr(cfg, name, None)
    return bool(v) if v is not None else _env_flag(name, default)


def labels_lang(cfg):
    """زبان برچسب‌ها: «fa» یا «en» (هر مقدار دیگر/خالی = en)."""
    v = getattr(cfg, "VISUAL_LABELS", None)
    if v is None:
        v = os.environ.get("VISUAL_LABELS", "")
    return "fa" if str(v or "").strip().lower() == "fa" else "en"


def enabled(cfg):
    """VISUAL_STYLE: پیش‌فرض خاموش (رفتار قبلی). workflow آن را روشن می‌کند؛ نیازی به تغییر settings.py نیست."""
    return flag(cfg, "VISUAL_STYLE", False)


def is_rule(line):
    return bool(_RULE_RE.match((line or "").strip()))


def is_ending(line):
    return bool(_END_RE.match((line or "").strip()))


def has_rule(text):
    return any(is_rule(l) for l in (text or "").split("\n"))


def already_styled(text):
    """متنی که قبلاً با همین سیستم قالب‌بندی شده (پایان‌بندی ◆ یا «مربع رنگی + خط جداکننده» در ابتدا) دوباره قالب نمی‌گیرد."""
    lines = [l for l in (text or "").split("\n") if l.strip()]
    if any(is_ending(l) for l in lines):
        return True
    return len(lines) >= 2 and lines[0].lstrip().startswith(ACCENT_GLYPHS) and is_rule(lines[1])


def _imp(deco):
    v = (deco or {}).get("imp")
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 5 else None


def tech_hits(text):
    t = " ".join((text or "")[:1200].replace("\u200c", " ").split())
    n = sum(1 for w in _TECH_FA if w in t)
    n += len({m.lower() for m in _TECH_EN.findall(t)})
    return n


def classify(text, deco, tech=True, category=True):
    """Style از روی متای موجود؛ هیچ ورودیِ نامعتبر/ناشناخته‌ای خطا نمی‌دهد (مسیر امن = قاب عادی + هویت عمومی).
    category=False: برچسب دسته (ECONOMY/TECHNOLOGY) ساخته نمی‌شود (چون موضوع قبلاً با هشتگ گفته شده)."""
    deco = deco or {}
    imp, topic = _imp(deco), str(deco.get("topic") or "")
    identity = _IDENTITY.get(topic, "general")
    if tech and topic == "science" and tech_hits(text) >= 2:
        identity = "technology"
    fu, of, note = str(deco.get("fu") or ""), bool(deco.get("of")), bool(str(deco.get("reply_note") or "").strip())
    labels = []
    if imp == 5:
        labels.append("breaking")
    elif imp == 4:
        labels.append("important")
    if fu == "development" and of:
        labels.append("developing")
    elif fu == "commentary" and of:
        labels.append("analysis")
    elif of and not note and fu not in ("development", "commentary"):
        labels.append("update")
    if deco.get("verified") is True:
        labels.append("verified")                    # فقط با متای صریح؛ هرگز حدس زده نمی‌شود
    if category and not labels and identity in ("economy", "technology"):
        labels.append(identity)
    labels = tuple(dict.fromkeys(labels))[:MAX_LABELS]
    if imp == 5:
        frame = "breaking"
    elif "analysis" in labels:
        frame = "analysis"
    elif imp == 4:
        frame = "important"
    else:
        frame = "normal"
    accent = ACCENTS["breaking"] if imp == 5 else ACCENTS[identity]
    return Style(identity, accent, labels, frame)


def label_text(style, lang="en"):
    i = 1 if str(lang or "en").lower() == "fa" else 0
    return " · ".join(LABELS[k][i] for k in style.labels)


def lead(style, lang="en"):
    """بخش پررنگِ سربرگ: «🟧 BREAKING · DEVELOPING» یا فقط مربع رنگی (وقتی برچسبی نیست)."""
    lbl = label_text(style, lang)
    return f"{style.accent} {lbl}" if lbl else style.accent
