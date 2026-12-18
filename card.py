"""کارت تصویریِ برند‌شده برای خبرهای فوریِ بدون عکس/ویدیو (RICH_CARD=on).

- فقط Pillow؛ وابستگی اختیاری است: نبودن Pillow/فونت/شکل‌دهی فارسی = None و پیام به‌صورت متن می‌رود (هرگز ارسال را مختل نمی‌کند).
- شکل‌دهی فارسی: اگر Pillow با RAQM ساخته شده (کتابخانه‌ی libraqm) خودش راست‌به‌چپ و اتصال حروف را درست می‌کند؛
  وگرنه اگر arabic_reshaper و python-bidi نصب باشند از آن‌ها استفاده می‌شود؛ وگرنه None.
- فونت: RICH_FONT (مثلاً assets/fonts/Vazirmatn-Bold.ttf؛ وزیرمتن با مجوز OFL). نبود فونت = تلاش با DejaVu/Noto روی سیستم.
- ایموجی‌ها در کارت کشیده نمی‌شوند (فونت رنگی لازم است)؛ نشان‌ها با رنگ نشان داده می‌شوند.
"""
import os
import re

W, H = 1200, 675
COLORS = {
    "politics": (59, 91, 219), "military": (176, 40, 40), "economy": (30, 140, 90), "society": (140, 90, 200),
    "accident": (214, 90, 20), "sports": (20, 150, 160), "science": (40, 120, 200), "health": (30, 160, 140),
    "culture": (190, 80, 140), "world": (90, 100, 120),
}
DEFAULT = (200, 30, 45)
RED, ORANGE = (214, 40, 57), (240, 140, 30)
_EMOJI = re.compile("[\U0001F000-\U0001FFFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]")
_FALLBACK_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
)


def _clean(s):
    return " ".join(_EMOJI.sub("", s or "").replace("·", " ").replace("┃", " ").split())


def _font_path(preferred):
    for p in (preferred,) + _FALLBACK_FONTS:
        if p and os.path.isfile(p):
            return p
    return None


def _mix(c, k):
    """روشن/تیره کردن رنگ: k>1 روشن‌تر، k<1 تیره‌تر."""
    return tuple(max(0, min(255, int(v * k))) for v in c)


def make(tmpdir, title, head="", topic="", stamp="", brand="", font="", size=(W, H)):
    """مسیر PNG کارت یا None (هر خطایی = None)."""
    try:
        return _make(tmpdir, title, head, topic, stamp, brand, font, size)
    except Exception:                       # noqa: BLE001
        return None


def _make(tmpdir, title, head, topic, stamp, brand, font, size):
    from PIL import Image, ImageDraw, ImageFont, features

    path = _font_path(font)
    title = _clean(title)
    if not path or not title:
        return None
    raqm = features.check("raqm")
    shape = None
    if not raqm:
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
        except Exception:                   # noqa: BLE001
            return None
        reshaper = arabic_reshaper.ArabicReshaper()
        shape = lambda s: get_display(reshaper.reshape(s))      # noqa: E731

    def load(px):
        return ImageFont.truetype(path, px, layout_engine=ImageFont.Layout.RAQM) if raqm else ImageFont.truetype(path, px)

    kw = {"direction": "rtl", "language": "fa"} if raqm else {}
    prep = (lambda s: s) if raqm else shape

    W_, H_ = size
    accent = COLORS.get(topic, DEFAULT)
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    top, bot = _mix(accent, 0.28), (14, 16, 24)
    for y in range(H_):                                     # گرادیان عمودی
        t = y / (H_ - 1)
        d.line([(0, y), (W_, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    d.rectangle([W_ - 22, 0, W_, H_], fill=accent)           # نوار رنگی سمت راست (راست‌به‌چپ)
    right, left = W_ - 80, 70
    max_w = right - left

    # نشان اهمیت (pill)
    label = _clean(head)
    y = 64
    if label:
        f = load(36)
        tw = d.textlength(prep(label), font=f, **kw)
        pill = RED if "فوری" in label else ORANGE if "مهم" in label else accent
        d.rounded_rectangle([right - tw - 44, y, right, y + 62], radius=31, fill=pill)
        d.text((right - 22, y + 31), prep(label), font=f, fill="white", anchor="rm", **kw)
        y += 62 + 44

    # تیتر: بزرگ‌ترین اندازه‌ای که در ≤ ۵ خط جا شود
    for px in (76, 68, 60, 54, 48, 44):
        f = load(px)
        lines, cur = [], ""
        for word in title.split():
            cand = (cur + " " + word).strip()
            if d.textlength(prep(cand), font=f, **kw) <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
        if len(lines) <= 5 and len(lines) * px * 1.5 <= H_ - y - 150:
            break
    for ln in lines[:5]:
        d.text((right, y), prep(ln), font=f, fill="white", anchor="ra", **kw)
        y += int(px * 1.5)

    # پایین: خط جداکننده + برند و ساعت
    d.line([(left, H_ - 96), (right, H_ - 96)], fill=_mix(accent, 1.3), width=3)
    ff = load(32)
    if stamp := _clean(stamp):
        d.text((right, H_ - 52), prep(stamp), font=ff, fill=(200, 205, 215), anchor="rm", **kw)
    if brand := (brand or "").strip():
        d.text((left, H_ - 52), brand, font=ImageFont.truetype(path, 32), fill=(200, 205, 215), anchor="lm")

    out = os.path.join(tmpdir, "card.png")
    img.save(out, "PNG", optimize=True)
    return out
