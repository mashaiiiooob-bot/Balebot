import requests

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024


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


class BaleClient:
    def __init__(self, token: str):
        self.base = f"https://tapi.bale.ai/bot{token}/"
        self.session = requests.Session()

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

    def send_text(self, chat_id, text):
        result = None
        for i, chunk in enumerate(split_text(text)):
            try:
                result = self._post("sendMessage", {"chat_id": chat_id, "text": chunk})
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

    def send_media(self, chat_id, path, caption, media_type):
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
        data = {"chat_id": chat_id}
        if not too_long and caption:
            data["caption"] = caption
        with open(path, "rb") as handle:
            result = self._post(method, data=data, files={field: handle})
        if too_long:
            # کپشن بیش از حد مجاز است؛ متن کامل جداگانه ارسال می‌شود.
            try:
                self.send_text(chat_id, caption)
            except BaleError as exc:
                exc.partial = True       # خودِ مدیا قبلاً رفته؛ تلاش مجدد از اول مدیا را دوباره می‌فرستد
                raise
        return result
