"""رندر غنی پیام برای کانال (بله + تلگرام).

اصول (مثل presentation.py):
- فقط توابع خالص؛ هیچ I/O ندارد (تست‌پذیر).
- فقط روی «متنِ در حال ارسال» اعمال می‌شود (داخل forward)، نه متنی که به ضدتکرار/ledger/حافظه می‌رود؛
  پس کلید محتوا و آستانه‌ها دقیقاً مثل قبل می‌مانند.
- همیشه یک «نسخه‌ی ساده» (plain) هم ساخته می‌شود که فقط یونیکد است و همه‌جا کار می‌کند. نسخه‌های HTML (تلگرام) و
  مارک‌داون (بله) اختیاری‌اند و در صورت رد شدن توسط سرور خودکار به همین نسخه‌ی ساده برمی‌گردند.

خروجی for_poll:
    {"plain": متن نهایی با امضا،
     "extra": {"tg_html": ..., "bale_md": ..., "bale_markup": ...}   # فقط کلیدهای فعال
     "card":  آرگومان‌های card.make یا None}
"""
import html as _html
import json
import re
from dataclasses import dataclass

import presentation

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024

RULE = "━━━━━━━━━━━━━━"
SEP = " ┃ "

# فهرست موضوع‌ها همان presentation.TOPICS است؛ اینجا فقط ایموجی هر موضوع
TOPIC_EMOJI = {
    "politics": "🏛", "military": "🪖", "economy": "💹", "society": "👥", "accident": "🚨",
    "sports": "⚽", "science": "🔬", "health": "🩺", "culture": "🎭", "world": "🌍",
}

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_TAGS = re.compile(r"<[^>]+>")
_WORD = re.compile(r"\w")


def fa_digits(value):
    return str(value).translate(_FA)


def stamp(now_utc=None):
    """«🕐 ۱۴:۳۰» به وقت تهران."""
    return "🕐 " + fa_digits(presentation.tehran_now(now_utc).strftime("%H:%M"))


def topic_label(topic):
    if topic in presentation.TOPICS:
        return f"{TOPIC_EMOJI.get(topic, '📰')} {presentation.TOPICS[topic].replace('_', ' ')}"
    return ""


def visible_len(markup):
    """طول متنِ دیده‌شده‌ی یک رشته‌ی HTML (برای سقف ۴۰۹۶/۱۰۲۴ تلگرام؛ تگ‌ها شمرده نمی‌شوند)."""
    return len(_html.unescape(_TAGS.sub("", markup or "")))


def split_title(text, max_len=110):
    """خط اول متن را «تیتر» می‌گیرد، اگر کوتاه است و بعدش متن دیگری هست. وگرنه ("", text)."""
    t = (text or "").strip()
    if "\n" not in t:
        return "", t
    first, rest = (p.strip() for p in t.split("\n", 1))
    if not rest or not 6 <= len(first) <= max_len:
        return "", t
    if first.endswith((":", "؛", "،", ",", "…")) or len(_WORD.findall(first)) < 4:
        return "", t
    return first, rest


@dataclass
class Post:
    head: str = ""        # «🔴 فوری · 🔄 تحول تازه»
    topic: str = ""       # «🏛 سیاسی»
    title: str = ""
    summary: str = ""
    context: str = ""          # یادداشتِ زمینه‌ی حافظه‌ی اخبار (deco["ctx"]، فقط MEMORY_NOTE)؛ خالی = بدون اثر
    body: str = ""
    tag: str = ""         # «#سیاسی»
    stamp: str = ""       # «🕐 ۱۴:۳۰»
    signature: str = ""
    note: str = ""        # «↩️ ادامه‌ی خبر ساعت ۱۴:۱۰» (STORY_REPLY)


def build_post(text, deco, cfg, now_utc=None):
    """بخش‌های پیام را از روی همان متغیرهای presentation.decorate می‌سازد (همان پرچم‌های BADGE/STORY_LABEL/TOPIC_TAGS/TLDR_MIN_CHARS)."""
    text = (text or "").strip()
    deco = deco or {}
    head = []
    if getattr(cfg, "BADGE", False):
        b = presentation.badge(deco.get("imp"))
        if b:
            head.append(b)
    if getattr(cfg, "STORY_LABEL", False) and deco.get("of") and deco.get("fu") == "development":
        head.append("🔄 تحول تازه")
    topic = deco.get("topic") or ""
    topic_on = bool(getattr(cfg, "TOPIC_TAGS", False))

    mode = str(getattr(cfg, "RICH_TITLE", "first_line") or "off").lower()
    title, body = "", text
    ai_title = " ".join(str(deco.get("title") or "").split())
    if mode == "ai" and ai_title:
        title = ai_title
    elif mode in ("first_line", "ai"):
        title, body = split_title(text)

    summ = str(deco.get("sum") or "")
    tldr = int(getattr(cfg, "TLDR_MIN_CHARS", 0) or 0)
    summary = summ if (tldr and len(text) >= tldr and summ and summ not in text) else ""
    if summary and title and (summary in title or title in summary):
        summary = ""

    tag = presentation.hashtag(topic) if topic_on else ""
    if tag and tag in text:
        tag = ""
    return Post(
        head=" · ".join(head),
        topic=topic_label(topic) if topic_on else "",
        title=title, summary=summary, context=" ".join(str((deco or {}).get("ctx") or "").split()), body=body, tag=tag,
        stamp=stamp(now_utc) if getattr(cfg, "RICH_STAMP", True) else "",
        signature=getattr(cfg, "SIGNATURE", "") or "",
        note=" ".join(str(deco.get("reply_note") or "").split()),
    )


def _join(blocks):
    """بلوک‌های غیرخالی را با دقیقاً یک خط خالی (\\n\\n) به هم می‌چسباند.

    HEADER_GAP: سربرگِ موضوع/دسته (مثل «🟠 مهم ┃ 🪖 نظامی») در هر سه خروجی (plain/html/md) همیشه بلوکِ اولِ جداگانه است؛
    پس بین آن و تیتر/متن دقیقاً یک خط خالی می‌افتد، هرگز بیشتر و هرگز کمتر. اگر سربرگی نباشد (نشان و موضوع خاموش) خط خالیِ اول ساخته نمی‌شود.
    """
    return "\n\n".join(b for b in blocks if b)


def to_plain(p):
    """فقط یونیکد؛ روی بله و تلگرام بدون هیچ پارامتر اضافه کار می‌کند."""
    hdr = SEP.join(x for x in (p.head, p.topic) if x)
    top = []
    if p.note:
        top.append(p.note)
    if p.title:
        top.append("▌ " + p.title)
    foot = SEP.join(x for x in (p.tag, p.stamp) if x)
    # سربرگ (خط موضوع + خط‌جداکننده‌اش) همیشه بلوکِ مستقل است؛ _join دقیقاً یک خط خالی پس از آن می‌گذارد (HEADER_GAP)
    return _join(["\n".join((hdr, RULE)) if hdr else "", "\n".join(top), "📝 " + p.summary if p.summary else "", "🧭 " + p.context if p.context else "", p.body, foot, p.signature])


def to_html(p, quote_min=600):
    """HTML تلگرام: هدر و تیتر بولد، خلاصه در کوت، متنِ بلند در کوتِ جمع‌شونده."""
    e = lambda s: _html.escape(s, quote=False)       # noqa: E731
    hdr = SEP.join(x for x in ("<b>%s</b>" % e(p.head) if p.head else "", e(p.topic)) if x)
    top = "\n".join(x for x in ("<i>%s</i>" % e(p.note) if p.note else "", "<b>%s</b>" % e(p.title) if p.title else "") if x)
    if p.body:
        body = "<blockquote expandable>%s</blockquote>" % e(p.body) if quote_min and len(p.body) >= quote_min else e(p.body)
    else:
        body = ""
    foot = SEP.join(x for x in (e(p.tag), e(p.stamp)) if x)
    return _join([hdr, top, "<blockquote>📝 %s</blockquote>" % e(p.summary) if p.summary else "", "<i>🧭 %s</i>" % e(p.context) if p.context else "", body, foot, e(p.signature)])


def _md(s):
    """نویسه‌های مارک‌داون داخل متن حذف/خنثی می‌شوند تا ساختار بولد به‌هم نخورد."""
    return s.replace("*", "").replace("`", "").replace("[", "(").replace("]", ")")


def to_md(p):
    """مارک‌داون ساده‌ی بله (فقط بولدِ هدر و تیتر). فقط پس از آزمون probe_bale.py روشن شود."""
    hdr = SEP.join(x for x in ("*%s*" % _md(p.head) if p.head else "", _md(p.topic)) if x)
    top = []
    if p.note:
        top.append(_md(p.note))
    if p.title:
        top.append("*%s*" % _md(p.title))
    foot = SEP.join(x for x in (_md(p.tag), _md(p.stamp)) if x)
    return _join(["\n".join((hdr, RULE)) if hdr else "", "\n".join(top), "📝 " + _md(p.summary) if p.summary else "", "🧭 " + _md(p.context) if p.context else "", _md(p.body), foot, p.signature])


def bale_markup(cfg):
    """دکمه‌ی لینک زیر پست بله (JSON برای reply_markup)؛ بدون آدرس = None."""
    url = getattr(cfg, "RICH_BALE_BTN_URL", "") or ""
    if not (getattr(cfg, "RICH_BALE_BTN", False) and url):
        return None
    text = getattr(cfg, "RICH_BALE_BTN_TEXT", "") or "🔗"
    return json.dumps({"inline_keyboard": [[{"text": text, "url": url}]]}, ensure_ascii=False)


def _first_words(text, limit=110):
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    cut = t.rfind(" ", 0, limit)
    return t[: cut if cut > limit // 2 else limit].rstrip() + "…"


def card_args(post, deco, cfg):
    """آرگومان‌های card.make برای خبرِ فوری؛ خاموش/اهمیت کم = None."""
    imp = (deco or {}).get("imp")
    if not getattr(cfg, "RICH_CARD", False) or isinstance(imp, bool) or not isinstance(imp, int):
        return None
    if imp < int(getattr(cfg, "RICH_CARD_MIN_IMP", 5) or 5):
        return None
    title = post.title or _first_words(post.body)
    if not title:
        return None
    return {"title": title, "head": post.head, "topic": (deco or {}).get("topic") or "", "stamp": post.stamp,
            "brand": getattr(cfg, "RICH_CARD_BRAND", "") or "", "font": getattr(cfg, "RICH_FONT", "") or ""}


def for_poll(text, deco, cfg, now_utc=None):
    """نقطه‌ی ورود poll.forward. RICH_MODE خاموش = None (رفتار قبلی بدون هیچ تغییری)."""
    if not getattr(cfg, "RICH_MODE", False):
        return None
    post = build_post(text, deco, cfg, now_utc)
    extra = {}
    if str(getattr(cfg, "RICH_TG", "html") or "html").lower() == "html":
        h = to_html(post, int(getattr(cfg, "RICH_QUOTE_MIN", 600) or 0))
        if visible_len(h) <= TEXT_LIMIT:
            extra["tg_html"] = h
    if str(getattr(cfg, "RICH_BALE", "fancy") or "fancy").lower() == "md":
        m = to_md(post)
        if len(m) <= TEXT_LIMIT:
            extra["bale_md"] = m
    mk = bale_markup(cfg)
    if mk:
        extra["bale_markup"] = mk
    return {"plain": to_plain(post), "extra": extra, "card": card_args(post, deco, cfg)}
# story-thread:v1
