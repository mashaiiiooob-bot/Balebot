import os

import requests

import quote
import settings

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024
QUOTE_MARGIN = 16        # جا برای نوارهای کوت هنگام تقسیمِ متنِ بلند (فقط وقتی متن از سقف بیشتر باشد)


def split_text(text: str, limit: int = TEXT_LIMIT):
    """متن بلند را روی مرز خط/فاصله به بخش‌های مجاز تقسیم می‌کند."""
    text = text or ""
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


class BaleError(RuntimeError):
    """خطای بله. متن پیام دقیقاً مثل قبل است (SERVICE_ERR در poll.py به آن وابسته است)؛ فقط دو ویژگی اضافه شده:

    delivered=False → مطمئنیم پیام نرسیده (رد صریح ۴xx/۵۰۰/۵۰۲/۵۰۳، خطای اتصال پیش از ارسال درخواست) → تلاش مجدد امن است.
    delivered=None  → نامشخص (timeout خواندن، قطع ارتباط بعد از ارسال، ۴۰۸/۵۰۴): ممکن است بله پیام را گرفته باشد → ارسال مجدد کورکورانه = تکراری.
    partial=True    → بخشی از پیام (تکه‌ی اول متن / خودِ مدیا) قبلاً رفته؛ ارسال مجدد از اول قطعاً تکرار می‌سازد.
    """

    def __init__(self, message, delivered=False, partial=False):
        super().__init__(message)
        self.delivered = delivered
        self.partial = partial


# وضعیت‌هایی که سرور ممکن است درخواست را پردازش کرده باشد ولی پاسخ برنگشته باشد
_AMBIGUOUS_HTTP = {408, 504}
_AMBIGUOUS_NET = ("RemoteDisconnected", "Connection aborted", "Connection reset", "Read timed out", "IncompleteRead")


def _net_delivered(exc):
    """False = قطعاً پیش از رسیدن درخواست به بله خطا شد؛ None = ممکن است رسیده باشد."""
    if isinstance(exc, (requests.ConnectTimeout,)):
        return False
    if isinstance(exc, (requests.ReadTimeout, requests.exceptions.ChunkedEncodingError)):
        return None
    text = str(exc)
    if any(m in text for m in _AMBIGUOUS_NET):
        return None
    return False                         # DNS / ConnectionRefused / SSL handshake و مانند آن


def valid_message_id(mid):
    """شناسه‌ی پیام معتبر = عدد صحیح مثبت (int یا رشته‌ی رقمی)، وگرنه None. برای ریپلای واقعی؛ هرگز حدس زده نمی‌شود."""
    if isinstance(mid, bool) or mid is None:
        return None
    try:
        n = int(str(mid).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


class BaleClient:
    def __init__(self, token: str):
        self.base = f"https://tapi.bale.ai/bot{token}/"
        self.session = requests.Session()
        self._silent_ok = True            # اگر بله disable_notification را رد کرد، دیگر امتحانش نمی‌کنیم
        self._rich_ok = True              # رندر غنی (مارک‌داون/دکمه): سه بار ۴۰۰ پشت‌سرهم = برای بقیه‌ی اجرا خاموش
        self._rich_bad = 0

    def _post_quiet(self, method, data, files=None, silent=False):
        """silent=True: disable_notification اضافه می‌شود. رد صریح (delivered=False) یعنی پیام نرفته؛ یک‌بار بدون پارامتر تلاش می‌شود
        و از آن به بعد در این اجرا دیگر ارسال بی‌صدا امتحان نمی‌شود (تحویل نامشخص هرگز دوباره فرستاده نمی‌شود)."""
        if not (silent and self._silent_ok):
            return self._post(method, data, files)
        try:
            return self._post(method, {**data, "disable_notification": "true"}, files)
        except BaleError as exc:
            if exc.delivered is not False:
                raise
            self._silent_ok = False
            if files:
                for fh in files.values():
                    try:
                        fh.seek(0)
                    except Exception:          # noqa: BLE001
                        pass
            return self._post(method, data, files)

    def _post(self, method, data=None, files=None):
        try:
            response = self.session.post(
                self.base + method, data=data, files=files, timeout=45
            )
            response.raise_for_status()
            payload = response.json()
        except requests.HTTPError as exc:
            # پیام خطای requests شامل URL (و توکن) است؛ آن را چاپ نمی‌کنیم.
            status = exc.response.status_code if exc.response is not None else "?"
            raise BaleError(f"Bale HTTP {status} on {method}", delivered=(None if status in _AMBIGUOUS_HTTP else False)) from None
        except requests.RequestException as exc:
            raise BaleError(f"Bale network error on {method}: {type(exc).__name__}", delivered=_net_delivered(exc)) from None
        except ValueError:
            # پاسخ ۲۰۰ ولی غیر JSON: بله احتمالاً پیام را پذیرفته است
            raise BaleError(f"Bale invalid JSON on {method}", delivered=None) from None
        if not payload.get("ok"):
            raise BaleError(f"Bale API rejected method: {method}", delivered=False)
        return payload.get("result")

    def _rich_data(self, rich, plain, limit, key):
        """نسخه‌ی غنی‌ی داده‌ی درخواست (مارک‌داون + دکمه) یا None. rich از render.for_poll می‌آید."""
        if not rich or not self._rich_ok:
            return None
        d, md, mk = dict(plain), rich.get("bale_md"), rich.get("bale_markup")
        if md and len(md) <= limit:
            d[key] = md
            mode = (os.environ.get("BALE_PARSE_MODE") or "Markdown").strip()
            if mode.lower() != "none":              # none = بله خودش مارک‌داون را می‌خواند؛ پارامتری نفرست
                d["parse_mode"] = mode
        if mk:
            d["reply_markup"] = mk
        return d if d != plain else None

    def _post_rich(self, method, plain, rich_data, files=None, silent=False, ref=None):
        """اول نسخه‌ی غنی؛ رد صریحِ ۴۰۰ (یعنی قطعاً نرفته) = همان پیام به‌صورت ساده. تحویل نامشخص هرگز دوباره فرستاده نمی‌شود."""
        if not rich_data:
            return self._post_quiet(method, plain, files, silent)
        prev_silent = self._silent_ok
        try:
            return self._post_quiet(method, rich_data, files, silent)
        except BaleError as exc:
            msg = str(exc)
            if exc.delivered is not False or not ("HTTP 400" in msg or "rejected method" in msg):
                raise
            if any(rich_data.get(k) != (ref or plain).get(k) for k in ("text", "caption", "parse_mode", "reply_markup")):
                self._rich_bad += 1                 # فقط وقتی خودِ بخش غنی (نه ریپلای) می‌تواند مقصر باشد
                if self._rich_bad >= 3:
                    self._rich_ok = False
            self._silent_ok = prev_silent           # _post_quiet ممکن است ۴۰۰ِ مارک‌داون را به‌اشتباه به «بی‌صدا» نسبت داده باشد
            if files:
                for fh in files.values():
                    try:
                        fh.seek(0)
                    except Exception:               # noqa: BLE001
                        pass
            return self._post_quiet(method, plain, files, silent)

    def _reply_extra(self, story):
        """ریپلای واقعی به پستِ قبلیِ همان ماجرا (story از poll.forward)؛ شناسه‌ی نامعتبر/خالی = {} (هرگز ساخته یا حدس زده نمی‌شود)."""
        mid = valid_message_id((story or {}).get("bale"))
        return {"reply_to_message_id": mid} if mid else {}

    @staticmethod
    def _quote():
        """موتور کوت از تنظیمات جاری؛ QUOTE_MODE=off یا هر خطا ⇒ None (رفتار قبلی بدون هیچ تغییر)."""
        try:
            return quote.from_settings(settings)
        except Exception:                                   # noqa: BLE001
            return None

    @staticmethod
    def _quote_rich(q, rich, kind, native):
        """نسخه‌ی مارک‌داونِ بله (bale_md) هم با همان تصمیم کوت می‌شود؛ بقیه‌ی rich (دکمه‌ها) دست‌نخورده."""
        if not q or not rich or not rich.get("bale_md"):
            return rich
        return {**rich, "bale_md": q.apply(rich["bale_md"], kind, native)}

    @staticmethod
    def _fit(raw, quoted, limit):
        """کوت هرگز تعداد پیام/تکه را زیاد نمی‌کند: اگر متنِ خام در سقف جا شود ولی کوت‌شده نه، همان خام می‌رود."""
        return quote.fit(raw, quoted, limit)                  # منطق مشترک با تلگرام (quote.fit)

    def pin_message(self, chat_id, message_id):
        return self._post("pinChatMessage", {"chat_id": chat_id, "message_id": message_id})

    def unpin_message(self, chat_id, message_id):
        return self._post("unpinChatMessage", {"chat_id": chat_id, "message_id": message_id})

    def send_text(self, chat_id, text, silent=False, rich=None, story=None, kind=None):
        reply = self._reply_extra(story)
        q, base, main = self._quote(), text, text
        if q:
            k = q.classify(text, kind, bool(reply))
            base = self._fit(text, q.apply(text, k, False), TEXT_LIMIT)       # بدون ریپلای: کوتِ بصری
            main = self._fit(text, q.apply(text, k, bool(reply)), TEXT_LIMIT)  # با ریپلای واقعی: متن بدون کوتِ اضافه
            rich = self._quote_rich(q, rich, k, bool(reply))
        lim = TEXT_LIMIT - (QUOTE_MARGIN if q else 0)
        base_chunks = split_text(base, lim)
        chunks = split_text(main, lim) if reply else base_chunks
        result = None
        for i, chunk in enumerate(chunks):
            prim = {"chat_id": chat_id, "text": chunk}
            fb = base_chunks[0] if (reply and len(chunks) == 1 and base_chunks) else chunk      # رد شدنِ ریپلای = همین پیام با کوتِ بصری
            plain = {"chat_id": chat_id, "text": fb}
            rd = self._rich_data(rich, prim, TEXT_LIMIT, "text") if len(chunks) == 1 else None
            if i == 0 and reply:                         # ریپلای فقط روی تکه‌ی اول؛ رد شدنش = همان پیام بدون ریپلای
                rd = {**(rd or prim), **reply}
            try:
                result = self._post_rich("sendMessage", plain, rd, silent=silent, ref=prim)
            except BaleError as exc:
                if i > 0:                # تکه‌های قبلی رفته‌اند؛ تلاش مجدد از تکه‌ی اول = متن تکراری
                    exc.partial = True
                raise
        return result

    def get_me(self):
        return self._post("getMe")

    def get_chat(self, chat_id):
        return self._post("getChat", {"chat_id": chat_id})

    def delete_message(self, chat_id, message_id):
        return self._post("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def send_media(self, chat_id, path, caption, media_type, silent=False, rich=None, story=None, kind=None):
        method = {
            "photo": "sendPhoto",
            "video": "sendVideo",
            "document": "sendDocument",
            "audio": "sendAudio",
        }.get(media_type, "sendDocument")
        field = {
            "photo": "photo",
            "video": "video",
            "audio": "audio",
        }.get(media_type, "document")

        caption = caption or ""
        too_long = len(caption) > CAPTION_LIMIT
        reply = self._reply_extra(story)
        data, prim = {"chat_id": chat_id}, {"chat_id": chat_id}
        if not too_long and caption:
            base = main = caption
            q = self._quote()
            if q:                                        # کوت فقط از راه کپشن؛ مدیا/دکمه دست‌نخورده، و هرگز از سقف ۱۰۲۴ رد نمی‌شود
                k = q.classify(caption, kind, bool(reply))
                base = self._fit(caption, q.apply(caption, k, False), CAPTION_LIMIT)
                main = self._fit(caption, q.apply(caption, k, bool(reply)), CAPTION_LIMIT)
                rich = self._quote_rich(q, rich, k, bool(reply))
            data["caption"], prim["caption"] = base, main
        rd = self._rich_data(rich, prim, CAPTION_LIMIT, "caption") if (caption and not too_long) else None
        if reply:
            rd = {**(rd or prim), **reply}
        with open(path, "rb") as handle:
            result = self._post_rich(method, data, rd, files={field: handle}, silent=silent, ref=prim)
        if too_long:
            # کپشن بیش از حد مجاز است؛ متن کامل جداگانه ارسال می‌شود (همان‌جا کوت می‌شود).
            try:
                self.send_text(chat_id, caption, silent=silent, kind=kind)
            except BaleError as exc:
                exc.partial = True       # خودِ مدیا قبلاً رفته؛ تلاش مجدد از اول مدیا را دوباره می‌فرستد
                raise
        return result
# rich-render:v1
# story-thread:v1
