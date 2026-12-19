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
"""
import re

import render

NEWS, UPDATE, ANALYSIS, SYSTEM, RAW = "news", "update", "analysis", "system", "raw"
KINDS = (NEWS, UPDATE, ANALYSIS, SYSTEM)
RLM = "\u200f"
_RTL = re.compile(r"[\u0590-\u08FF]")
_FOOT = re.compile(r"^(#[^\s#┃]+(\s+#[^\s#┃]+)*)?(\s*┃\s*)?(🕐\s*[\d۰-۹]{1,2}:[\d۰-۹]{2})?$")
_QUOTED = ("▎", "▌", "┃", "❝", "> ", ">")
ANALYSIS_PREFIXES = ("🗞", "🗂", "📊", "🧠")
RAW_PREFIXES = ("🌍 نبض جهان",)
_HEAD_STARTS = ("🔴", "🟠", "⚪", "🔄")


class Quote:
    def __init__(self, mode="bar", bar="▎", short_max=160, rtl=True, signature="", kinds=KINDS, raw_prefixes=RAW_PREFIXES, analysis_prefixes=ANALYSIS_PREFIXES):
        self.mode = mode if mode in ("bar", "md") else "off"
        self.bar = (bar or "▎").strip() or "▎"
        self.short_max = int(short_max)
        self.rtl = bool(rtl)
        self.sig = (signature or "").strip()
        self.kinds = tuple(kinds)
        self.raw_prefixes, self.analysis_prefixes = tuple(raw_prefixes), tuple(analysis_prefixes)

    # ------------------------------------------------------------------ تصمیم
    def _has_sig(self, text):
        return bool(self.sig) and text.rstrip().endswith(self.sig)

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
        elif not self._has_sig(text) and render.RULE not in text and len(text) <= self.short_max and text.count("\n") <= 2:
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
        return s.startswith(_QUOTED)

    def _wrap(self, lines):
        """خط‌های بدنه را کوت می‌کند: بلوک کد و خط‌های از‌قبل‌کوت‌شده دست نمی‌خورند؛ خط خالیِ میانی = نوارِ تنها (کوتِ پیوسته)."""
        body = [l for l in lines if l.strip()]
        if not body:
            return list(lines)
        quoted = sum(1 for l in body if self._is_quoted(l))
        if quoted / len(body) >= 0.6:
            return list(lines)                                       # از قبل کوت است؛ دوباره نمی‌پیچیم
        pre, blank = self._prefix(self.rtl and any(_RTL.search(l) for l in body))
        out, fence = [], False
        for l in lines:
            if l.strip().startswith("```"):
                fence = not fence
                out.append(l)
            elif fence:
                out.append(l)
            elif not l.strip():
                out.append(blank)
            elif self._is_quoted(l):
                out.append(l)
            else:
                out.append(pre + l)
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

    def _split_sig(self, text):
        """(متن بدون امضا، امضا). امضا فقط وقتی جداست (ابتدای خط) شناخته می‌شود."""
        t = text.rstrip()
        if self.sig and t.endswith(self.sig):
            main = t[: -len(self.sig)]
            if not main or main.endswith("\n"):
                return main.rstrip("\n"), self.sig
        return text, ""

    # ------------------------------------------------------------------ اعمال
    def apply(self, text, kind, native_reply=False):
        """متنِ نهایی با کوت. هر خطا/ابهام ⇒ همان متن (کوت هرگز ارسال را خراب نمی‌کند)."""
        if self.mode == "off" or not text or kind not in self.kinds:
            return text
        try:
            return self._apply(text, kind, native_reply)
        except Exception:                                           # noqa: BLE001
            return text

    def _apply(self, text, kind, native_reply):
        if kind in (NEWS, UPDATE) and native_reply:
            return text                                              # ریپلای واقعی خودش نقل است؛ کوتِ تو‌در‌تو نمی‌سازیم
        if kind == SYSTEM and len(text) <= self.short_max and text.count("\n") <= 2 and not self._has_sig(text):
            return "\n".join(self._wrap(text.split("\n")))          # سبک: فقط یک نوار؛ بدون سربرگ/پانویس
        main, sig = self._split_sig(text)
        lines = main.split("\n")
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
            if any(render.RULE in l for l in block) or (len(block) <= 2 and block[0].lstrip(RLM + "* ").startswith(_HEAD_STARTS) and len(paras) > 1):
                head_end = first[1]                                  # سربرگ (نشان/موضوع/خط‌جداکننده/یادداشت/تیتر)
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
        has_title = any(l.lstrip(RLM + " ").startswith(("▌", "*")) for l in lines[: head_end or 0])
        if kind == NEWS and not has_title and not body[0].lstrip().startswith("📝"):
            title, rest = render.split_title("\n".join(body))        # تیترِ خودِ متن (RICH_TITLE خاموش) بیرون از کوت می‌ماند
            if title and rest:
                keep_title, body = [body[0], ""], rest.split("\n")
        res = "\n".join(lines[:b0] + keep_title + self._wrap(body) + lines[b1:])
        return res + "\n\n" + sig if sig else res


def from_settings(st):
    """نمونه‌ی موتور از تنظیمات جاری؛ QUOTE_MODE=off ⇒ None (هیچ اثری ندارد). هر بار خوانده می‌شود تا تست/اجرای زنده با تنظیم روز هماهنگ بماند."""
    mode = str(getattr(st, "QUOTE_MODE", "off") or "off").lower()
    if mode not in ("bar", "md"):
        return None
    kinds = tuple(k for k in (x.strip() for x in str(getattr(st, "QUOTE_KINDS", "") or "").split(",")) if k in KINDS) or KINDS
    return Quote(mode=mode, bar=getattr(st, "QUOTE_BAR", "▎"), short_max=getattr(st, "QUOTE_SHORT_MAX", 160), rtl=getattr(st, "QUOTE_RTL", True),
                 signature=getattr(st, "SIGNATURE", ""), kinds=kinds)
