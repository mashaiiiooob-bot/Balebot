"""موتور هوشمند کوت (Smart Quote Engine) برای همه‌ی پیام‌های خروجی بله.

اصول:
- منطق خالص و بدون I/O (تست‌پذیر). فقط «شکل متن» را عوض می‌کند؛ محتوا، تقسیم‌بندی، مدیا، دکمه و AI دست‌نخورده می‌مانند.
- «ریپلای واقعی» با «کوت بصری» فرق دارد:
    ریپلای واقعی = پارامتر `reply_to_message_id` بله با شناسه‌ی واقعیِ پستِ قبلیِ همان ماجرا (poll._story_record از جواب خودِ بله می‌گیرد).
        حباب ریپلای خودش پیام قبلی را نقل می‌کند؛ پس متنِ جدید دوباره کوت نمی‌شود (جلوگیری از تو‌در‌تو).
    کوت بصری = فقط یک نوار یونیکد (پیش‌فرض «▎») ابتدای هر خطِ «بدنه». بدون parse_mode و بدون هیچ قابلیت اضافه از API بله؛
        هرجا ریپلای واقعی ممکن نباشد جایگزینِ امن است. حالت اختیاریِ md از «> » استفاده می‌کند و فقط پس از آزمون probe_bale.py روشن شود.
- هرگز شناسه‌ی پیام نمی‌سازد و هرگز به پستِ نامرتبط ریپلای نمی‌کند (اعتبارسنجی شناسه در bale_client).

الگوریتم تصمیم (classify → apply):
    ۱) RAW  : پیام‌هایی که قالب ثابت دارند (نبضِ سنجاق‌شده) = بدون تغییر.
    ۲) ANALYSIS: دایجست/مرور/گزارش‌های AI = خط اولِ عنوان بیرونِ کوت، بقیه داخل کوت (مارک‌داون و تأکیدِ AI دست‌نخورده).
    ۳) SYSTEM : کوتاه (≤ short_max و ≤ ۳ خط، بدون امضا) = فقط یک نوارِ سبک؛ بلند = مثل ANALYSIS.
    ۴) UPDATE: خبرِ ادامه‌ی ماجرا + شناسه‌ی معتبر ⇒ ریپلای واقعی؛ متن بدون کوتِ اضافه. (اگر ریپلای رد شود، همین پیام با کوت بصری می‌رود.)
    ۵) NEWS  : سربرگ (نشان/موضوع/خط‌جداکننده) و تیتر بیرون کوت می‌مانند تا برجستگی‌شان حفظ شود؛ خلاصه+متن داخل کوت؛
               پانویس (هشتگ/ساعت) و امضا دوباره بیرون کوت.
    کوتِ قبلی (نوار/«> »)، بلوک کد و خط‌های خالیِ لبه هرگز دوباره پیچیده نمی‌شوند ⇒ idempotent.

تلگرام (telegram_out.TelegramLane) دقیقاً همین classify/apply را به‌کار می‌برد؛ فقط «قالبِ خروجی» فرق می‌کند:
    fmt="text" : متن ساده (بدون parse_mode). bar = نوار یونیکد؛ (md در متنِ سادهٔ تلگرام معنا ندارد و همان bar می‌شود).
    fmt="html" : خروجیِ render.to_html / متنِ escape‌شده. bar = نوار یونیکد روی خط‌های بدنه؛ md = یک `<blockquote>` بومیِ تلگرام.
                 بلوک‌های `<blockquote>` موجود (خلاصه/متنِ بلندِ جمع‌شونده) دست‌نخورده می‌مانند؛ تو‌در‌تو ساخته نمی‌شود.
"""
import html as _html
import re
import copy

import render
import visual

NEWS, UPDATE, ANALYSIS, SYSTEM, RAW = "news", "update", "analysis", "system", "raw"
KINDS = (NEWS, UPDATE, ANALYSIS, SYSTEM)
RLM = "\u200f"
_RTL = re.compile(r"[\u0590-\u08FF]")
_FOOT = re.compile(r"^(?:(?:%s)\s+)?(#[^\s#┃]+(\s+#[^\s#┃]+)*)?(\s*┃\s*)?(🕐\s*[\d۰-۹]{1,2}:[\d۰-۹]{2})?$" % "|".join(visual.ACCENT_GLYPHS))   # مربع رنگیِ visual.py اختیاری، ابتدای هشتگ
_QUOTED = ("▎", "▌", "┃", "❝", "> ", ">")
ANALYSIS_PREFIXES = ("🗞", "🗂", "📊", "🧠")
RAW_PREFIXES = ("🌍 نبض جهان",)
_HEAD_STARTS = ("🔴", "🟠", "⚪", "🔄") + visual.ACCENT_GLYPHS     # مربع‌های رنگیِ visual.py هم آغازگر سربرگ‌اند
_TOK = "\x01"                                                        # جای‌نگهدارِ بلوک‌های <blockquote> موجود (فقط در fmt="html")
_TOK_RE = re.compile(_TOK + r"Q(\d+)" + _TOK)
_BQ = re.compile(r"<blockquote\b[^>]*>.*?</blockquote>", re.S)
_HTML_HEAD = re.compile(r"^\s*<[bi]>")                                # خط‌های سربرگِ render.to_html: بولد/ایتالیک
_TOPIC_STARTS = tuple(render.TOPIC_EMOJI.values()) + ("📰",) + visual.ACCENT_GLYPHS


def _has_rule(text):
    """خط جداکننده‌ی سربرگ: RULE قدیمی یا هر قابِ visual.py (━ ─ ┄ ╌)."""
    return render.RULE in text or visual.has_rule(text)


def fit(raw, quoted, limit, measure=len, split_ok=True):
    """کوت هرگز تعداد پیام/تکه را زیاد نمی‌کند: اگر متنِ خام در سقف جا شود ولی کوت‌شده نه، همان خام می‌رود.
    split_ok=False (HTML): متنِ چندبخشی هم کوت نمی‌شود، چون برش وسطِ تگ پیام را خراب می‌کند."""
    if split_ok:
        return quoted if (measure(quoted) <= limit or measure(raw) > limit) else raw
    return quoted if measure(quoted) <= limit else raw


class Quote:
    def __init__(self, mode="bar", bar="▎", short_max=160, rtl=True, signature="", kinds=KINDS, raw_prefixes=RAW_PREFIXES, analysis_prefixes=ANALYSIS_PREFIXES,
                 extra_sigs=(), expand_min=0):
        self.mode = mode if mode in ("bar", "md") else "off"
        self.bar = (bar or "▎").strip() or "▎"
        self.short_max = int(short_max)
        self.rtl = bool(rtl)
        self.sig = (signature or "").strip()
        # امضاهای قابل‌شناسایی: امضای اصلی + امضای تلگرام (TG_SIGNATURE که FanoutBale جایگزین می‌کند)
        self.sigs = tuple(sorted({s.strip() for s in (self.sig, *extra_sigs) if s and s.strip()}, key=len, reverse=True))
        self.expand_min = max(0, int(expand_min or 0))           # فقط md/html: بدنه‌ی بلندتر از این در تلگرام «جمع‌شونده» می‌شود؛ ۰ = هرگز
        self.kinds = tuple(kinds)
        self.raw_prefixes, self.analysis_prefixes = tuple(raw_prefixes), tuple(analysis_prefixes)

    # ------------------------------------------------------------------ تصمیم
    def _has_sig(self, text, sigs=None):
        t = text.rstrip()
        return any(t.endswith(s) for s in (self.sigs if sigs is None else sigs))

    def with_mode(self, mode):
        """همین موتور با حالتِ دیگر (مثلاً md → bar برای نسخه‌ی متنِ سادهٔ تلگرام)."""
        q = copy.copy(self)
        q.mode = mode if mode in ("bar", "md") else "off"
        return q

    def classify(self, text, hint=None, native_reply=False):
        """نوعِ پیام. hint معتبر (kind=...) همیشه مقدم است؛ وگرنه از شکلِ متن حدس زده می‌شود."""
        text = text or ""
        t = text.lstrip(RLM + " \n")
        if hint in KINDS + (RAW,):
            kind = hint
        elif t.startswith(self.raw_prefixes):
            kind = RAW
        elif t.startswith(self.analysis_prefixes):
            kind = ANALYSIS
        elif not self._has_sig(text) and not _has_rule(text) and len(text) <= self.short_max and text.count("\n") <= 2:
            kind = SYSTEM
        else:
            kind = NEWS
        if kind == NEWS and native_reply:
            kind = UPDATE
        return kind

    # ------------------------------------------------------------------ ابزار
    def _prefix(self, rtl):
        if self.mode == "md":
            return "> ", ">"
        r = RLM if rtl else ""
        return r + self.bar + " ", r + self.bar

    @staticmethod
    def _is_quoted(line):
        s = line.lstrip(RLM + " ")
        return s.startswith(_QUOTED) or _TOK in line             # _TOK: بلوک <blockquote> بومی (فقط fmt="html")

    def _wrap(self, lines, html=False):
        """خط‌های بدنه را کوت می‌کند: بلوک کد و خط‌های از‌قبل‌کوت‌شده دست نمی‌خورند؛ خط خالیِ میانی = نوارِ تنها (کوتِ پیوسته)."""
        body = [l for l in lines if l.strip()]
        if not body:
            return list(lines)
        quoted = sum(1 for l in body if self._is_quoted(l))
        if quoted / len(body) >= 0.6:
            return list(lines)                                       # از قبل کوت است؛ دوباره نمی‌پیچیم
        if html and self.mode == "md":
            return self._wrap_native(lines)
        pre, blank = self._prefix(self.rtl and any(_RTL.search(l) for l in body))
        out, fence = [], False
        for i, l in enumerate(lines):
            if l.strip().startswith("```"):
                fence = not fence
                out.append(l)
            elif fence:
                out.append(l)
            elif not l.strip():
                out.append(blank if not html or self._blank_inside(lines, i) else l)
            elif self._is_quoted(l):
                out.append(l)
            else:
                out.append(pre + l)
        return out

    def _blank_inside(self, lines, i):
        """HTML: خط خالی فقط وقتی نوار می‌گیرد که دو سویش خطِ قابل‌کوت باشد (کنار بلوکِ <blockquote> بومی نوارِ تنها نمی‌گذاریم)."""
        prev = next((l for l in reversed(lines[:i]) if l.strip()), "")
        nxt = next((l for l in lines[i + 1:] if l.strip()), "")
        return bool(prev) and bool(nxt) and not self._is_quoted(prev) and not self._is_quoted(nxt)

    def _wrap_native(self, lines):
        """HTML + md: هر رشته‌ی پیوسته از خط‌های بدنه در یک `<blockquote>` بومیِ تلگرام؛ بلوک‌های موجود جدا می‌مانند (تو‌در‌تو ممنوع)."""
        out, run = [], []

        def flush():
            i, j = 0, len(run)
            while i < j and not run[i].strip():
                i += 1
            while j > i and not run[j - 1].strip():
                j -= 1
            out.extend(run[:i])
            if j > i:
                core = "\n".join(run[i:j])
                tag = "<blockquote expandable>" if self.expand_min and len(_html.unescape(core)) >= self.expand_min else "<blockquote>"
                out.append(tag + core + "</blockquote>")
            out.extend(run[j:])
            run.clear()

        for l in lines:
            if _TOK in l or self._is_quoted(l):
                flush()
                out.append(l)
            else:
                run.append(l)
        flush()
        return out

    @staticmethod
    def _paragraphs(lines):
        """[(شروع, پایانِ‌انحصاری)] برای هر بندِ غیرخالی."""
        out, start = [], None
        for i, l in enumerate(lines + [""]):
            if l.strip() and start is None:
                start = i
            elif not l.strip() and start is not None:
                out.append((start, i))
                start = None
        return out

    def _split_sig(self, text, sigs=None):
        """(متن بدون امضا، امضا). امضا فقط وقتی جداست (ابتدای خط) شناخته می‌شود."""
        t = text.rstrip()
        for sig in (self.sigs if sigs is None else sigs):
            if t.endswith(sig):
                main = t[: -len(sig)]
                if not main or main.endswith("\n"):
                    return main.rstrip("\n"), sig
        return text, ""

    # ------------------------------------------------------------------ اعمال
    def apply(self, text, kind, native_reply=False, fmt="text"):
        """متنِ نهایی با کوت. هر خطا/ابهام ⇒ همان متن (کوت هرگز ارسال را خراب نمی‌کند).
        fmt="html": ورودی خروجیِ render.to_html (یا متنِ escape‌شده) است؛ تگ‌ها سالم می‌مانند."""
        if self.mode == "off" or not text or kind not in self.kinds:
            return text
        try:
            return self._apply(text, kind, native_reply, fmt == "html")
        except Exception:                                           # noqa: BLE001
            return text

    def _apply(self, text, kind, native_reply, html=False):
        if kind in (NEWS, UPDATE) and native_reply:
            return text                                              # ریپلای واقعی خودش نقل است؛ کوتِ تو‌در‌تو نمی‌سازیم
        if not html:
            return self._apply_core(text, kind, False)
        if _TOK in text:
            return text
        held = []

        def hold(m):
            held.append(m.group(0))
            return "%sQ%d%s" % (_TOK, len(held) - 1, _TOK)

        marked = _BQ.sub(hold, text)                                 # بلوک‌های <blockquote> موجود = یک خطِ دست‌نخورده
        res = self._apply_core(marked, kind, True)
        return text if res == marked else _TOK_RE.sub(lambda m: held[int(m.group(1))], res)

    def _apply_core(self, text, kind, html):
        sigs = tuple(_html.escape(s, quote=False) for s in self.sigs) if html else None
        if kind == SYSTEM and len(text) <= self.short_max and text.count("\n") <= 2 and not self._has_sig(text, sigs):
            return "\n".join(self._wrap(text.split("\n"), html))   # سبک: فقط یک نوار؛ بدون سربرگ/پانویس
        main, sig = self._split_sig(text, sigs)
        lines = main.split("\n")
        e = len(lines)
        while e > 0 and (not lines[e - 1].strip() or visual.is_ending(lines[e - 1])):
            e -= 1
        trailer = lines[e:] if any(visual.is_ending(l) for l in lines[e:]) else []     # پایان‌بندی «━━━ ◆ ━━━» (visual.py) مثل امضا بیرون از کوت می‌ماند
        if trailer:
            lines = lines[:e]
        paras = self._paragraphs(lines)
        if not paras:
            return text
        head_end = foot_start = None
        first, last = paras[0], paras[-1]
        if kind in (ANALYSIS, SYSTEM):
            if len(paras) > 1 and first[1] - first[0] == 1 and len(lines[first[0]]) <= 90:
                head_end = first[1]                                  # خط عنوانِ مرور/گزارش بیرون می‌ماند
        else:
            block = lines[first[0]:first[1]]
            if html:
                is_head = len(paras) > 1 and len(block) <= 3 and all(self._html_head_line(l) for l in block)
            else:
                is_head = any(_has_rule(l) for l in block) or (len(block) <= 2 and block[0].lstrip(RLM + "* ").startswith(_HEAD_STARTS) and len(paras) > 1)
            if is_head:
                head_end = first[1]                                  # سربرگ (نشان/موضوع/خط‌جداکننده/یادداشت/تیتر)
                if len(paras) > 1 and self._note_title_block(lines[paras[1][0]:paras[1][1]], html, any(_has_rule(l) for l in block)):
                    head_end = paras[1][1]                           # HEADER_GAP: بعد از خطِ سربرگ یک خط خالی می‌آید؛ یادداشت/تیتر هنوز جزو سربرگ است
            foot = " ".join(lines[last[0]:last[1]]).strip()
            if len(paras) > (2 if head_end else 1) and last[1] - last[0] == 1 and ("#" in foot or "🕐" in foot) and _FOOT.match(foot):
                foot_start = last[0]                                 # پانویس: هشتگ/ساعت
        b0 = head_end if head_end is not None else 0
        b1 = foot_start if foot_start is not None else len(lines)
        while b0 < b1 and not lines[b0].strip():
            b0 += 1
        while b1 > b0 and not lines[b1 - 1].strip():
            b1 -= 1
        if b0 >= b1:
            return text
        body, keep_title = lines[b0:b1], []
        has_title = head_end is not None if html else any(l.lstrip(RLM + " ").startswith(("▌", "*")) for l in lines[: head_end or 0])   # HTML: تیتر را render.to_html همان‌جا ساخته
        if kind == NEWS and not has_title and not body[0].lstrip().startswith("📝"):
            title, rest = render.split_title("\n".join(body))        # تیترِ خودِ متن (RICH_TITLE خاموش) بیرون از کوت می‌ماند
            if title and rest:
                keep_title, body = [body[0], ""], rest.split("\n")
        res = "\n".join(lines[:b0] + keep_title + self._wrap(body, html) + lines[b1:])
        if trailer:
            res += "\n" + "\n".join(trailer)
        return res + ("\n" if trailer else "\n\n") + sig if sig else res

    @staticmethod
    def _note_title_block(block, html, rich):
        """بلوکِ دومِ رندر غنی (بعد از خط خالیِ سربرگ): فقط یادداشت «↩️ …» و/یا تیتر («▌ …»، «*…*» یا <b>/<i>)؛ هر خطِ دیگر = متن."""
        if html:
            return all(_HTML_HEAD.match(l) for l in block)
        return rich and all(l.lstrip(RLM + " ").startswith(("▌", "↩️", "*")) for l in block)

    @staticmethod
    def _html_head_line(line):
        """خطِ سربرگِ render.to_html: «<b>نشان</b> ┃ موضوع»، «<i>یادداشت</i>»، «<b>تیتر</b>» یا فقط «🏛 موضوع»."""
        return bool(_HTML_HEAD.match(line)) or visual.is_rule(line) or (len(line) <= 30 and line.lstrip(RLM + " ").startswith(_TOPIC_STARTS))


def from_settings(st, extra_sigs=()):
    """نمونه‌ی موتور از تنظیمات جاری؛ QUOTE_MODE=off ⇒ None (هیچ اثری ندارد). هر بار خوانده می‌شود تا تست/اجرای زنده با تنظیم روز هماهنگ بماند.
    QUOTE_MODE بین بله و تلگرام مشترک است. extra_sigs: امضاهای دیگری که متن ممکن است با آن‌ها تمام شود (مثلاً TG_SIGNATURE)."""
    mode = str(getattr(st, "QUOTE_MODE", "off") or "off").lower()
    if mode not in ("bar", "md"):
        return None
    kinds = tuple(k for k in (x.strip() for x in str(getattr(st, "QUOTE_KINDS", "") or "").split(",")) if k in KINDS) or KINDS
    return Quote(mode=mode, bar=getattr(st, "QUOTE_BAR", "▎"), short_max=getattr(st, "QUOTE_SHORT_MAX", 160), rtl=getattr(st, "QUOTE_RTL", True),
                 signature=getattr(st, "SIGNATURE", ""), kinds=kinds, extra_sigs=tuple(extra_sigs or ()), expand_min=getattr(st, "RICH_QUOTE_MIN", 0))
