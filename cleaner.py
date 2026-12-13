"""پاک‌سازی متن پیام: هر نشانه‌ای از منبع (نام، شعار، آیدی، لینک، خط‌های «منبع:») حذف می‌شود."""
import re

URL_RE = re.compile(r"tg://\S+|(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/\S*", re.I)
# هر لینکی (نه فقط تلگرام): لینکِ سایتِ خودِ منبع هویتِ منبع را لو می‌دهد. لینکِ بدون http هم با دامنه‌های رایج گرفته می‌شود (عدد اعشاری مثل 3.5 نه).
ANY_URL_RE = re.compile(r"(?:https?://|www\.)\S+|\b(?:[a-z0-9-]+\.)+(?:com|org|net|ir|io|co|me|info|app|ly|tv|news|xyz|site|online|link)\b(?:/\S*)?", re.I)
MENTION_RE = re.compile(r"(?<![\w.])@[A-Za-z]\w{3,}")
TG_URL_RE = re.compile(r"tg://|(?:^|//|\.)(?:t\.me|telegram\.me|telegram\.dog)/", re.I)

SEPARATORS = re.compile(r"[|•·—–\-:/،,؛;]+")
HANDLE_TOKEN = r"[A-Za-z][A-Za-z0-9_]{3,31}"
HANDLE_LINE = re.compile(rf"^[\W_]*{HANDLE_TOKEN}(?:[\W_]+{HANDLE_TOKEN})?[\W_]*$")
SAFE_WORDS = {"breaking", "news", "update", "urgent", "live", "alert", "video", "photo",
              "photos", "report", "exclusive", "warning", "latest", "today", "video"}
CREDIT_LABEL = r"(?:منبع|source|via|ref|credit)"
CREDIT_EMPTY = re.compile(rf"^[\W_]*{CREDIT_LABEL}\s*[:：\-–]?\s*[\W_]*$", re.I)
CREDIT_HANDLE = re.compile(rf"^[\W_]*{CREDIT_LABEL}\s*[:：\-–]\s*(?:{HANDLE_TOKEN}[\W_]*){{1,2}}$", re.I)
EDGE_SEP = re.compile(r"^[\s|•·—–\-:/،,؛;]+|[\s|•·—–\-:/،,؛;]+$")
SHORT_TAG = re.compile(r"^[A-Za-z0-9]{2,8}$")
PIPE_TAG_LINE = re.compile(r"^[\W_]*[|•·]\s*[A-Za-z0-9]{2,8}[\W_]*$")
PIPE_WORD_LINE = re.compile(r"^[^\w|]*\|\s*[\w\u200c]+(?:\s+[\w\u200c]+){0,2}\s*$")
CAPS_TAG_LINE = re.compile(r"^[\W_]*[A-Z0-9]{2,6}[\W_]*$")
RTL_RE = re.compile(r"[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]")

_LINK_TYPES = {"MessageEntityTextUrl", "MessageEntityUrl", "MessageEntityMention", "MessageEntityMentionName"}
_NORM = str.maketrans({"ي": "ی", "ك": "ک"})


def _norm(s):
    out = s.translate(_NORM).lower()
    return out if len(out) == len(s) else s.lower()


def build_terms(names=(), blocklist=()):
    """از نام‌ها و بلاک‌لیست، همه‌ی عبارت‌هایی که باید حذف شوند را می‌سازد (شعار پشت | یا - هم جدا حذف می‌شود)."""
    terms = set()
    for raw in list(names) + list(blocklist):
        raw = (raw or "").strip().lstrip("@")
        if len(raw) < 3:
            continue
        terms.add(raw)
        terms.add(raw.replace("_", " "))
        plain = re.sub(r"[^\w\s\u200c]", "", raw).strip()
        if len(plain) >= 3:
            terms.add(plain)
        parts = [p.strip() for p in SEPARATORS.split(raw)]
        if len(parts) > 1:
            for part in parts:
                # قطعه‌ی عمومی تک‌کلمه‌ای (مثل «اخبار») حذف نمی‌شود؛ فقط عبارت‌های ≥۲ کلمه یا بلند
                if len(part) >= 8 or (len(part) >= 5 and len(part.split()) >= 2):
                    terms.add(part)
    return sorted({_norm(t) for t in terms if len(t.strip()) >= 3}, key=len, reverse=True)


def _strip_terms(line, terms):
    if not terms:
        return line
    low = _norm(line)
    spans = []
    for term in terms:
        pat = r"(?<![\w\u200c])" + re.escape(term) + r"(?![\w\u200c])"
        spans.extend(m.span() for m in re.finditer(pat, low))
    if not spans:
        return line
    spans.sort()
    out, last = [], 0
    for a, b in spans:
        if a < last:
            a = last
        if b > a:
            out.append(line[last:a])
            last = b
    out.append(line[last:])
    return "".join(out)


def _flags(text, entities):
    """بر اساس entityهای تلگرام (offset بر حسب UTF-16): کدام کاراکترها لینک/منشن‌اند و کدام باید حذف شوند."""
    n = len(text)
    remove, linked, tg = [False] * n, [False] * n, [False] * n
    if not entities:
        return remove, linked, tg
    starts, pos = [], 0
    for ch in text:
        starts.append(pos)
        pos += 2 if ord(ch) > 0xFFFF else 1
    for e in entities:
        kind = type(e).__name__
        if kind not in _LINK_TYPES:
            continue
        a, b = e.offset, e.offset + e.length
        idx = [i for i, u in enumerate(starts) if a <= u < b]
        if not idx:
            continue
        span_text = text[idx[0]:idx[-1] + 1]
        is_tg = kind in ("MessageEntityMention", "MessageEntityMentionName")
        if kind == "MessageEntityTextUrl":
            is_tg = bool(TG_URL_RE.search(getattr(e, "url", "") or ""))
        elif kind == "MessageEntityUrl":
            is_tg = bool(TG_URL_RE.search(span_text))
        for i in idx:
            linked[i] = True
            if is_tg:
                tg[i] = True
                remove[i] = True
    return remove, linked, tg


def clean_message(text, entities=None, names=(), blocklist=()):
    """متن + entityها → متن پاک‌شده. خطی که کاملاً لینک/منشن تلگرامی یا لینک کوتاه است (پایین‌نویس کانال) حذف می‌شود."""
    text = text or ""
    remove, linked, tg = _flags(text, entities)
    lines, pos = [], 0
    for raw in text.split("\n"):
        idx = range(pos, pos + len(raw))
        pos += len(raw) + 1
        if any(linked[i] for i in idx):
            residue = "".join(ch for i, ch in zip(idx, raw) if not linked[i])
            entirely_linked = not re.search(r"\w", residue)
            if entirely_linked and (any(tg[i] for i in idx) or len(raw.strip()) <= 40):
                continue
        lines.append("".join(ch for i, ch in zip(idx, raw) if not remove[i]))
    return clean_text("\n".join(lines), names, blocklist)


# ---------------------------------------------------------------- خطِ تبلیغاتیِ انتهایی
# منبع‌ها زیر پیام یک خطِ تبلیغ/طعمه‌ی تعامل می‌چسبانند («اولین چنلی که خبر ... رو میذاره❤️👇»، «عضو کانال ما شوید 👇»)، یا بعد از حذف نامِ کانال
# فقط برچسبِ یتیم می‌ماند («🚨کانال 🚨»). فقط «خط‌های آخر» بررسی می‌شوند و الگوها عمداً تنگ‌اند تا خبرِ واقعی (مثل «کانال سوئز بسته شد 👇») حذف نشود.
_POINTER = "👇👆⬇⬆⤵⤴☝"
_PROMO_TAIL = [
    re.compile(r"^[\W_]*(?:کانال|چنل|channel)[\W_]*$", re.I),                                   # فقط «کانال» + نماد (بقایای نامِ حذف‌شده)
    re.compile(r"اولین\s+(?:کانال|چنل|پیج|صفحه)ی?\s+که", re.I),                                # طعمه‌ی «اولین کانال/چنلی که ... بذاره»
    # فراخوانِ پیوستن با اشاره‌گر: فقط «عبارتِ دعوت» (فعل امری/دعوت)، نه خودِ واژه‌ی «عضو/دنبال» که در خبر واقعی هم هست
    re.compile(rf"(?=.*[{_POINTER}])(?=.*(?:"
               r"عضو\s+(?:شو|شوید|بشید|بشین|شید)|عضو\s+(?:کانال|چنل|صفحه|پیج|ما)\s*(?:ما|شو|شوید|بشید)?\b|عضویت\s+در\s+(?:کانال|چنل)|"
               r"(?:لایک|فالو|دنبال|شیر|فوروارد)\s*(?:و|،)\s*(?:لایک|فالو|دنبال|شیر|فوروارد|کامنت)|"
               r"(?:لایک|فالو|جوین|دنبال)\s+(?:کنید|کن|کنین|بزنید|بزن)|فالو\s+کردن\s+(?:کانال|پیج|صفحه)|"
               r"join\s+(?:us|now|our)|subscribe|follow\s+(?:us|for)"
               r"))", re.I),
]
_PROMO_TAIL += [
    re.compile(r"^\[[^\]]{0,100}(?:تأخیر|تاخیر|از طریق|via)[^\]]{0,100}\]$", re.I),                  # «[پست با تأخیر از طریق ... ]» (یادداشتِ سرویسِ بازنشر)
    re.compile(r"^.{0,60}خبردار\s*کن.{0,30}$"),                                                   # «💊دوستاتو خبردار کن» (طعمه‌ی اشتراک‌گذاری)
    re.compile(r"^[\W_]*کانال\s+(?:رسمی|اختصاصی|اصلی|ما)\b.{0,60}$"),                              # «🔗 کانال رسمی ...:👇»
    re.compile(r"(?:🤖|📥).{0,60}(?:downloader|دانلودر)|media\s*downloader", re.I),                  # تبلیغ رباتِ دانلودر
    re.compile(r"^.{1,60}[:：][\W_]*$"),                                                          # برچسبِ بی‌لینک («📌 کانال ...:» که لینکش حذف شد): خطِ آخرِ خبر هرگز با «:» تمام نمی‌شود
]
# خط‌هایی که «هر جای پیام» حذف می‌شوند (نه فقط انتها): قالبِ ثابتِ سرویسِ بازنشر که وسطِ پیام هم می‌آید (مثلاً «متنِ اصلی ← یادداشتِ بازنشر ← برچسبِ ترجمه ← ترجمه‌ی فارسی»).
# عمداً تنگ‌اند: خطی که «کاملاً» داخلِ [ ] است و «via/از طریق + یک نام» دارد؛ و برچسبِ ماشینیِ ترجمه. هیچ نامِ منبعی در الگو نیست.
_PROMO_ANYWHERE = [
    re.compile(r"^\s*\[[^\[\]]{0,160}(?:\bvia\b|از طریق)\s*[^\[\]]{0,160}\]\s*$", re.I),
    re.compile(r"^[\W_]*(?:ترجمه[ ‌]+(?:خودکار|ماشینی)(?:[ ‌]+(?:فارسی|به[ ‌]+فارسی))?|auto[ -]?translat(?:ed|ion)(?:[ ]+(?:to|into)[ ]+persian)?)[\W_]*$", re.I),
]
_TAIL_MAX_LINES = 4

# برچسبِ یتیمِ «کانال» که «چسبیده به انتهای همان خط» می‌آید («... در آن کشور/🚨کانال 🚨»): یا بعد از جداکننده‌ی / \\ |،
# یا با نماد/ایموجی در «هر دو طرفِ» واژه. «عبور از کانال» یا «کانال سوئز» (بدون این قالب‌ها) دست نمی‌خورد.
_SYM = r"[^\w\s.,،؛:;!?()\[\]{}«»\"'“”‘’\-–—/\\|<>=+*&%$#@~^]"
_LBL = r"(?:کانال|چنل|channel)"
_INLINE_LABEL = [
    re.compile(rf"\s*[/\\|]+\s*{_SYM}*\s*{_LBL}\s*{_SYM}*\s*$", re.I),
    re.compile(rf"(?:\s|^|[\"“”/\\|]){_SYM}+\s*{_LBL}\s*{_SYM}+\s*$", re.I),
]


def strip_inline_label(line):
    """برچسبِ «کانال» چسبیده به انتهای خط را حذف می‌کند؛ خطِ بدون چنین برچسبی همان‌طور برمی‌گردد."""
    out = line
    for p in _INLINE_LABEL:
        out = p.sub("", out).rstrip()
    return out
_extra_cache = {"src": None, "pats": []}


def _extra_tail_patterns():
    """الگوهای اضافه‌ی کاربر (Secret/Variable با نام TAIL_PATTERNS؛ هر خط یک regex). نامعتبر نادیده گرفته می‌شود."""
    try:
        import settings
        src = tuple(getattr(settings, "TAIL_PATTERNS", ()) or ())
    except Exception:                                   # noqa: BLE001
        src = ()
    if _extra_cache["src"] != src:
        pats = []
        for p in src:
            try:
                pats.append(re.compile(p, re.I))
            except re.error:
                pass
        _extra_cache.update(src=src, pats=pats)
    return _extra_cache["pats"]


def strip_promo_lines(text):
    """خط‌های قالبِ ثابتِ سرویسِ بازنشر را از «هر جای» پیام حذف می‌کند و فاصله‌های خالیِ اضافه را جمع می‌کند."""
    lines = [l for l in (text or "").split("\n") if not any(p.search(_norm(l.strip())) for p in _PROMO_ANYWHERE)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def strip_promo_tail(text):
    """خط‌های تبلیغاتیِ انتهایی را حذف می‌کند؛ اگر کل پیام همین باشد، رشته‌ی خالی برمی‌گردد (پیام «تهی‌شده» رد می‌شود)."""
    lines = (text or "").split("\n")
    pats = _PROMO_TAIL + _extra_tail_patterns()
    removed = 0
    while lines and removed < _TAIL_MAX_LINES:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        cut = strip_inline_label(last)
        if cut != last:                                   # «.../🚨کانال 🚨»: فقط برچسب بریده می‌شود، متن خبر می‌ماند
            lines[-1] = cut
            if not cut:
                removed += 1                              # خطِ کاملاً برچسب: زیر سقفِ _TAIL_MAX_LINES حساب می‌شود
            continue
        if not any(p.search(_norm(last)) for p in pats):
            break
        lines.pop()
        removed += 1
    return "\n".join(lines).strip()


def _strip_all_urls():
    """STRIP_URLS (پیش‌فرض روشن): حذفِ همه‌ی لینک‌ها. «0/off/false/no» خاموش می‌کند."""
    try:
        import settings
        return bool(getattr(settings, "STRIP_URLS", True))
    except Exception:                                   # noqa: BLE001
        return True


def clean_text(text, names=(), blocklist=()):
    terms = build_terms(names, blocklist)
    rtl_message = bool(RTL_RE.search(text or ""))
    lines = []
    for line in (text or "").splitlines():
        new = URL_RE.sub("", line)
        if _strip_all_urls():
            new = ANY_URL_RE.sub("", new)
        new = MENTION_RE.sub("", new)
        new = _strip_terms(new, terms)
        new = re.sub(r"[ \t]{2,}", " ", new).strip()
        if new != line.strip():
            new = EDGE_SEP.sub("", new)  # جداکننده‌ی یتیم (مثل «|») بعد از حذف نام
            if not re.search(r"\w", new):
                continue  # باقی‌مانده فقط نماد/ایموجی است
            if SHORT_TAG.match(new):
                continue  # فقط یک برچسب کوتاه لاتین (مثل TCH) مانده است
            if CREDIT_EMPTY.match(new):
                continue  # «منبع:» که نامش حذف شد
        if CREDIT_HANDLE.match(new):
            continue  # «منبع: someHandle»
        if PIPE_WORD_LINE.match(new):
            continue  # خطی مثل «🔴 | اخبار» (برچسب پایین‌نویس)
        if PIPE_TAG_LINE.match(new):
            continue  # خطی مثل «| TCH»
        if rtl_message and CAPS_TAG_LINE.match(new) and new.strip(" |•·-—–").lower() not in SAFE_WORDS:
            continue  # خطی که فقط یک مخفف بزرگ لاتین است
        if rtl_message and HANDLE_LINE.match(new):
            words = re.findall(HANDLE_TOKEN, new)
            if not any(w.lower() in SAFE_WORDS for w in words):
                continue  # خطی که فقط آیدی لاتین است (مثل RadioxlTV)
        lines.append(new)
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return strip_promo_tail(strip_promo_lines(out.strip()))
