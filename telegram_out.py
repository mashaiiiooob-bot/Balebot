"""مسیر دوم تحویل: همان پیام‌های فیلترشده، با یک «ربات تلگرام» به کانال تلگرامی مقصد هم ارسال می‌شود.

اصول:
- مستقل از بله: پیام ابتدا وارد صف تلگرام می‌شود و بعد به بله می‌رود؛ قطعی بله تلگرام را نمی‌بندد و خرابی تلگرام
  (مثلاً ادمین‌نبودن ربات) هرگز ارسال بله را نمی‌بندد.
- ضدتکرار: کلید هش‌شده‌ی محتوا (بدون خود متن) در state ماندگار است؛ اگر بله شکست بخورد و پیام دوباره امتحان شود،
  دوباره به تلگرام نمی‌رود.
- رعایت سقف تلگرام برای کانال (~۲۰ پیام در دقیقه) و `retry_after`؛ backoff؛ حذف پیام‌های بسیار قدیمی؛ سقف صف.
- توکن و متن پیام هرگز در لاگ/خطا نمی‌آید.
"""
import asyncio
import collections
import hashlib
import html as html_lib
import json
import os
import shutil
import tempfile
import threading
import time

import requests

from bale_client import split_text, valid_message_id
import quote
import render
import reactions
import settings

TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024
_METHOD = {"photo": ("sendPhoto", "photo"), "video": ("sendVideo", "video"),
           "audio": ("sendAudio", "audio"), "document": ("sendDocument", "document")}


# دسته‌بندیِ علتِ خطا بدون نگه‌داشتن متنِ خامِ توضیحِ تلگرام (لاگ/وضعیت عمومی است)
def error_kind(status, desc):
    d = (desc or "").lower()
    if status == 413 or "too big" in d or "too large" in d or "entity too" in d:
        return "too_large"
    if any(w in d for w in ("chat not found", "bot was kicked", "bot is not a member", "not enough rights", "have no rights", "chat_write_forbidden")):
        return "chat"                       # خطای کلیِ مقصد/دسترسی: به یک پیامِ خاص مربوط نیست
    if "parse entities" in d:
        return "parse"
    if any(w in d for w in ("photo_invalid", "wrong file", "wrong type", "failed to get http url", "image_process", "file must be", "unsupported", "invalid file", "wrong remote file", "dimensions", "video_file")):
        return "media_invalid"
    return "other"


def is_item_error(err):
    """خطای دائمیِ «همین پیام» (تکرارش بی‌فایده است): ۴۰۰/۴۱۳ که کلیِ مقصد/دسترسی نباشد."""
    return getattr(err, "status", None) in (400, 413) and getattr(err, "kind", "") != "chat"


class TgError(RuntimeError):
    def __init__(self, message, status=None, retry_after=0, kind=""):
        super().__init__(message)
        self.status, self.retry_after, self.kind = status, retry_after, kind


class TelegramBot:
    def __init__(self, token, session=None, timeout=60):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.session = session or requests.Session()
        self.timeout = timeout

    def _call(self, method, data=None, path=None, field=None):
        try:
            if path:
                with open(path, "rb") as fh:
                    r = self.session.post(self.base + method, data=data, files={field: fh}, timeout=self.timeout)
            else:
                r = self.session.post(self.base + method, data=data, timeout=self.timeout)
        except requests.RequestException as exc:     # پیام requests شامل URL (و توکن) است؛ چاپ نمی‌شود
            raise TgError(f"Telegram network error on {method}: {type(exc).__name__}") from None
        try:
            body = r.json()
        except ValueError:
            raise TgError(f"Telegram invalid response ({r.status_code}) on {method}", status=r.status_code) from None
        if isinstance(body, dict) and body.get("ok"):
            return body.get("result")
        params = (body.get("parameters") or {}) if isinstance(body, dict) else {}
        try:
            ra = max(0, int(params.get("retry_after", 0)))
        except (TypeError, ValueError):
            ra = 0
        kind = error_kind(r.status_code, body.get("description") if isinstance(body, dict) else "")
        raise TgError(f"Telegram HTTP {r.status_code} on {method}", status=r.status_code, retry_after=ra, kind=kind)

    def send_text(self, chat, text, markup=None, parse_mode=None, reply_to=None):
        res = None
        chunks = split_text(text)
        for i, chunk in enumerate(chunks):
            data = {"chat_id": chat, "text": chunk, "disable_web_page_preview": "true"}
            if parse_mode:
                data["parse_mode"] = parse_mode
            if reply_to and i == 0:                       # ریپلای به پستِ قبلیِ همان ماجرا؛ اگر آن پست پاک شده بود بدون ریپلای می‌رود
                data["reply_to_message_id"] = reply_to
                data["allow_sending_without_reply"] = "true"
            if markup and i == len(chunks) - 1:           # دکمه‌ها فقط روی آخرین تکه
                data["reply_markup"] = json.dumps(markup)
            res = self._call("sendMessage", data)
        return res

    def send_media(self, chat, path, caption, kind, markup=None, parse_mode=None, reply_to=None):
        method, field = _METHOD.get(kind, _METHOD["document"])
        caption = caption or ""
        too_long = (render.visible_len(caption) if parse_mode else len(caption)) > CAPTION_LIMIT     # با HTML تگ‌ها شمرده نمی‌شوند
        data = {"chat_id": chat}
        if reply_to:
            data["reply_to_message_id"] = reply_to
            data["allow_sending_without_reply"] = "true"
        if caption and not too_long:
            data["caption"] = caption
            if parse_mode:
                data["parse_mode"] = parse_mode
        if markup and not too_long:
            data["reply_markup"] = json.dumps(markup)
        res = self._call(method, data, path, field)
        if too_long:
            self.send_text(chat, caption, markup=markup, **({"parse_mode": parse_mode} if parse_mode else {}))  # کپشن بلند جدا می‌رود؛ دکمه‌ها زیر همان متن
        return res

    def edit_markup(self, chat, message_id, markup):
        return self._call("editMessageReplyMarkup", {"chat_id": chat, "message_id": message_id, "reply_markup": json.dumps(markup or {"inline_keyboard": []})})


def _esc(s):
    return html_lib.escape(s or "", quote=False)


def _key(*parts):
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:32]


def _file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class TelegramLane:
    """صف ارسال به تلگرام؛ یک coroutine (run) آن را در حلقه‌ی asyncio اصلی تخلیه می‌کند."""

    def __init__(self, bot, chat, state, min_interval=3.5, max_age_s=3 * 3600, cap=300, seen_ttl_s=86400,
                 seen_cap=3000, clock=time.time, sleep=None):
        self.bot, self.chat, self.state = bot, chat, state
        self.seen = state.data.setdefault("tg_seen", {})
        self.min_interval, self.max_age_s, self.cap = min_interval, max_age_s, cap
        self.seen_ttl_s, self.seen_cap, self.clock = seen_ttl_s, seen_cap, clock
        self._sleep = sleep or asyncio.sleep
        self._dq = collections.deque()
        self._pending = set()
        self._lock = threading.Lock()
        self._loop = None
        self._event = None
        self._stop = False
        self._last_send = 0.0
        self._tmp = tempfile.mkdtemp(prefix="tglane_")
        self.counters = collections.Counter()
        self.last_error = None
        self.last_ok = None
        self.counters_by_error = {}
        self.last_failure = None
        self.buttons = None             # reactions.Buttons (اختیاری): دکمه‌های زیر پست؛ None = بدون دکمه (رفتار قبلی)
        self._markup_bad = 0
        self._style_bad = 0             # رد شدنِ «رنگ دکمه‌ها» توسط تلگرام؛ سه بار = دکمه‌ها بی‌رنگ می‌روند (نه حذف دکمه)
        self.ref_ids = collections.OrderedDict()   # شناسه‌ی داخلی پست -> message_id در تلگرام (برای ریپلای ماجرا)؛ فقط RAM
        self.on_published = None        # قلاب اختیاری: (نتیجه‌ی API تلگرام، متن/کپشن) بعد از هر ارسال موفق؛ خطایش ارسال را مختل نمی‌کند
        self.quote_sigs = ()            # امضاهای قابل‌شناسایی برای Smart Quote (بله/تلگرام)؛ FanoutBale پر می‌کند

    @classmethod
    def from_env(cls, state):
        token = os.environ.get("TG_BOT_TOKEN", "").strip()
        chat = os.environ.get("TG_DESTINATION", "").strip()
        if not token or not chat:
            return None
        age_h = float(os.environ.get("TG_MAX_AGE_HOURS", "3") or 3)
        return cls(TelegramBot(token), chat, state, max_age_s=age_h * 3600)

    # ---- ورود (از هر thread)
    def _submit(self, key, item):
        with self._lock:
            if key in self.seen or key in self._pending:
                self.counters["skipped_duplicate"] += 1
                return False
            self._pending.add(key)
            item.update({"key": key, "t": self.clock(), "next": 0.0, "attempts": 0})
            self._dq.append(item)
            while len(self._dq) > self.cap:
                old = self._dq.popleft()
                self._pending.discard(old["key"])
                self._cleanup(old)
                self.counters["dropped_overflow"] += 1
        try:
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._event.set)
        except RuntimeError:        # حلقه بسته است (خاموشی)؛ آیتم در صف می‌ماند و مشکلی نیست
            pass
        return True

    def submit_text(self, text, html=None, topic="", ref="", reply_ref="", qkind=""):
        return self._submit(_key("t", text), {"type": "text", "text": text, "html": html, "topic": topic or "", "ref": ref, "reply_ref": reply_ref, "qkind": qkind or ""})      # کلید همیشه از متن ساده است (ضدتکرار مثل قبل)

    def submit_media(self, path, caption, kind, html=None, topic="", ref="", reply_ref="", qkind=""):
        key = _key("m", _file_hash(path), caption or "", kind)
        with self._lock:
            if key in self.seen or key in self._pending:
                self.counters["skipped_duplicate"] += 1
                return False
        dst = os.path.join(self._tmp, key + os.path.splitext(path)[1][:8])
        shutil.copyfile(path, dst)             # فایل اصلی بلافاصله پس از ارسال بله پاک می‌شود؛ کپی خودمان را داریم
        ok = self._submit(key, {"type": "media", "path": dst, "caption": caption or "", "kind": kind, "html": html, "topic": topic or "", "ref": ref, "reply_ref": reply_ref, "qkind": qkind or ""})
        if not ok:
            self._cleanup({"path": dst})
        return ok

    # ---- تخلیه
    def _cleanup(self, item):
        p = item.get("path")
        if p:
            try:
                os.remove(p)
            except OSError:
                pass

    def _markup(self, item=None):
        if self.buttons is None or self._markup_bad >= 3:     # سه بار رد شدن = دکمه‌ها برای بقیه‌ی اجرا خاموش (پست‌ها مهم‌ترند)
            return None
        mk = self.buttons.markup(topic=(item or {}).get("topic", ""))
        return reactions.strip_style(mk) if (mk and self._style_bad >= 3) else mk

    def _quote(self):
        """موتور کوتِ مشترک با بله (quote.py، همان QUOTE_MODE)؛ QUOTE_MODE=off یا هر خطا ⇒ None (رفتار قبلی بدون هیچ تغییر)."""
        try:
            return quote.from_settings(settings, extra_sigs=self.quote_sigs)
        except Exception:           # noqa: BLE001
            self.counters["quote_errors"] += 1
            return None

    @staticmethod
    def _fit_html(raw, quoted, limit, media):
        """HTML هرگز تعداد پیام/تکه را زیاد نمی‌کند و چندبخشی کوت نمی‌شود (برشِ وسطِ تگ پیام را خراب می‌کند)."""
        return quote.fit(raw, quoted, limit, render.visible_len if media else len, split_ok=False)

    def _compose(self, item):
        """(متنِ ساده، HTML یا None، شناسه‌ی ریپلای واقعی یا None) برای ارسالِ همین آیتم؛ متن/HTML خامِ آیتم (کلید ضدتکرار، قلاب نظر) هرگز تغییر نمی‌کند.
        - ریپلای واقعی فقط با شناسه‌ی معتبرِ پیامِ قبلی (عدد صحیح مثبتِ ثبت‌شده از جواب خودِ تلگرام).
        - classify/apply همان موتورِ بله است. متنِ ساده همیشه «نوار» می‌گیرد؛ HTML: bar = نوار، md = <blockquote> بومی.
        - html_bad (ردِ HTML توسط تلگرام) = فقط نسخه‌ی متنیِ کوت‌شده می‌رود."""
        media = item.get("type") == "media"
        text = (item.get("caption") if media else item.get("text")) or ""
        html = None if item.get("html_bad") else item.get("html")
        rid = valid_message_id(self.ref_ids.get(item.get("reply_ref") or ""))
        q = self._quote()
        if q is None or not text.strip():
            return text, html, rid
        limit = CAPTION_LIMIT if media else TEXT_LIMIT
        try:
            native = rid is not None
            kind = q.classify(text, item.get("qkind") or None, native)
            qtext = quote.fit(text, q.with_mode("bar").apply(text, kind, native), limit)
            qhtml = None
            if html:
                qhtml = self._fit_html(html, q.apply(html, kind, native, fmt="html"), limit, media)
            elif q.mode == "md" and not item.get("html_bad"):     # RICH_MODE خاموش ولی md: متن escape می‌شود و بلوکِ بومی می‌گیرد
                esc = _esc(text)
                cand = self._fit_html(esc, q.apply(esc, kind, native, fmt="html"), limit, media)
                qhtml = cand if cand != esc else None
            return qtext, qhtml, rid
        except Exception:           # noqa: BLE001  کوت هرگز ارسال را خراب نمی‌کند
            self.counters["quote_errors"] += 1
            return text, html, rid

    def _send_once(self, item, mk):
        kw = {"markup": mk} if mk else {}                     # بدون دکمه: امضای قبلی بات (و بات‌های آزمایشی) دست‌نخورده
        text, html, rid = self._compose(item)                 # Smart Quote؛ QUOTE_MODE=off = همان متن/HTMLِ آیتم (رفتار قبلی)
        if html and item["type"] == "media" and render.visible_len(html) > CAPTION_LIMIT:
            html = None                                       # کپشن HTML از سقف می‌گذرد: همان نسخه‌ی ساده
        item["html_used"] = bool(html)                        # HTMLِ ساخته‌شده توسط کوت (md بدون RICH) هم باید فالبک متنی داشته باشد
        if html:
            kw["parse_mode"] = "HTML"
        if rid:
            kw["reply_to"] = rid
        try:
            if item["type"] == "text":
                item["res"] = self.bot.send_text(self.chat, html or text, **kw)
            else:
                item["res"] = self.bot.send_media(self.chat, item["path"], html or text, item["kind"], **kw)
            return None
        except TgError as exc:
            return exc
        except Exception as exc:               # noqa: BLE001
            return TgError("Telegram unexpected error: " + type(exc).__name__)

    def _send(self, item):
        mk = self._markup(item)
        err = self._send_once(item, mk)
        if err is not None and (item.get("html") or item.get("html_used")) and err.status == 400 and getattr(err, "kind", "") not in ("chat", "too_large"):
            # ۴۰۰ یعنی قطعاً نرفته؛ شاید HTML رد شده: همان پست به‌صورت متن ساده می‌رود تا خبر از دست نرود
            self.counters["html_rejected"] += 1
            item["html"] = None
            item["html_bad"] = True                           # Smart Quote هم دیگر HTML نمی‌سازد؛ نسخه‌ی متنیِ کوت‌شده می‌رود
            err = self._send_once(item, mk)
        if err is not None and mk and err.status == 400 and getattr(err, "kind", "") not in ("chat", "too_large") and reactions.has_style(mk):
            # ۴۰۰ یعنی قطعاً نرفته؛ شاید رنگ دکمه‌ها رد شده: اول همان دکمه‌ها بی‌رنگ، تا دکمه‌ها (و خبر) از دست نروند
            self.counters["style_rejected"] += 1
            self._style_bad += 1
            mk = reactions.strip_style(mk)
            err = self._send_once(item, mk)
        if err is not None and mk and err.status == 400 and getattr(err, "kind", "") != "chat":
            # ۴۰۰ یعنی قطعاً نرفته؛ شاید خودِ دکمه (مثلاً URL نامعتبر) رد شده: همان پست بدون دکمه می‌رود تا خبر از دست نرود
            self.counters["markup_rejected"] += 1
            self._markup_bad += 1
            err = self._send_once(item, None)
        return err

    def _note_ref(self, item):
        ref, res = item.get("ref"), item.get("res")
        mid = valid_message_id(res.get("message_id") if isinstance(res, dict) else None)     # ریپلای بعدی فقط به شناسه‌ی معتبر
        if ref and mid:
            self.ref_ids[ref] = mid
            while len(self.ref_ids) > 500:
                self.ref_ids.popitem(last=False)

    def _head(self):
        with self._lock:
            return self._dq[0] if self._dq else None

    def _finish(self, item):
        with self._lock:
            if self._dq and self._dq[0] is item:
                self._dq.popleft()
            self._pending.discard(item["key"])
        self._cleanup(item)

    def _remember(self, key, now):
        self.seen[key] = int(now)
        keep = sorted(((t, k) for k, t in self.seen.items() if now - t < self.seen_ttl_s), reverse=True)[: self.seen_cap]
        fresh = {k: t for t, k in keep}     # حذف منقضی‌ها و حفظ سقف؛ شیء dict همان می‌ماند (state به آن اشاره می‌کند)
        self.seen.clear()
        self.seen.update(fresh)
        self.state.dirty = True

    async def run(self):
        self._loop = asyncio.get_running_loop()
        self._event = asyncio.Event()
        try:
            await self._run()
        finally:
            self._loop = None

    async def _run(self):
        while not self._stop:
            item = self._head()
            if item is None:
                self._event.clear()
                try:
                    await asyncio.wait_for(self._event.wait(), 30)
                except asyncio.TimeoutError:
                    pass
                continue
            now = self.clock()
            if now - item["t"] > self.max_age_s:
                self._finish(item)
                self.counters["dropped_age"] += 1
                continue
            if item["next"] > now:
                await self._sleep(min(item["next"] - now, 30))
                continue
            gap = self._last_send + self.min_interval - now
            if gap > 0:
                await self._sleep(gap)
            err = await asyncio.to_thread(self._send, item)
            self._last_send = self.clock()
            if err is None:
                self._finish(item)
                self._remember(item["key"], self.clock())
                self.counters["sent"] += 1
                self._note_ref(item)
                self.last_ok, self.last_error = self.clock(), None
                if self.on_published is not None:
                    try:
                        self.on_published(item.get("res"), item.get("text") or item.get("caption") or "")
                    except Exception:           # noqa: BLE001  نظر ربات هرگز نباید صف انتشار را مختل کند
                        self.counters["hook_errors"] += 1
            else:
                item["attempts"] += 1
                self.counters["failed_attempts"] += 1
                self.last_error = f"http_{err.status}" if err.status else "network"
                self._note_failure(err)
                if is_item_error(err):
                    # خطای دائمیِ «همین پیام» (مثلاً رسانه‌ای که تلگرام نمی‌پذیرد): تکرارش بی‌فایده است و سرِ صف بقیه را ساعت‌ها نگه می‌داشت
                    if item["type"] == "media" and item.get("caption"):
                        self._cleanup(item)
                        item.update(type="text", text=item["caption"], path=None, attempts=0, next=0.0)     # خبر از دست نرود: کپشن به‌صورت متن
                        self.counters["media_to_text"] += 1
                    else:
                        self._finish(item)
                        self.counters["dropped_permanent"] += 1
                    continue
                delay = max(err.retry_after, min(300, 5 * 2 ** (item["attempts"] - 1)))
                item["next"] = self.clock() + delay

    def _note_failure(self, err):
        key = f"{err.status or 'net'}:{getattr(err, 'kind', '') or '-'}"
        errs = self.counters_by_error
        errs[key] = errs.get(key, 0) + 1
        self.last_failure = {"status": err.status, "kind": getattr(err, "kind", "") or None, "utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(self.clock()))}

    def stop(self):
        self._stop = True
        try:
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._event.set)
        except RuntimeError:
            pass

    def status(self):
        with self._lock:
            queued = len(self._dq)
        return {"enabled": True, "queued": queued, "sent": self.counters["sent"], "failed_attempts": self.counters["failed_attempts"],
                "dropped_age": self.counters["dropped_age"], "dropped_overflow": self.counters["dropped_overflow"],
                "skipped_duplicate": self.counters["skipped_duplicate"], "last_error": self.last_error,
                "dropped_permanent": self.counters["dropped_permanent"], "media_to_text": self.counters["media_to_text"], "markup_rejected": self.counters["markup_rejected"],
                "errors": dict(sorted(self.counters_by_error.items(), key=lambda kv: -kv[1])[:8]), "last_failure": self.last_failure,
                "last_ok_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(self.last_ok)) if self.last_ok else None}


class FanoutBale:
    """جایگزین کلاینت بله: برای مقصد اصلی، ابتدا پیام را در صف تلگرام می‌گذارد و بعد به بله می‌فرستد.
    پیام‌های مدیر (چت دیگر) به تلگرام نمی‌روند. بقیه‌ی متدها مستقیم به کلاینت واقعی می‌روند."""

    def __init__(self, real, lane, main_chat, signature="", tg_signature=""):
        self.real, self.lane, self.main = real, lane, str(main_chat)
        self.sig, self.tg_sig = signature, tg_signature
        try:                                                      # Smart Quote: امضا (بله یا تلگرام) از بدنه جدا شناخته شود
            self.lane.quote_sigs = tuple(x for x in (signature, tg_signature) if x)
        except Exception:           # noqa: BLE001
            pass

    def _tg(self, text):
        if self.tg_sig and self.sig and text.endswith(self.sig):
            return text[: -len(self.sig)] + self.tg_sig
        return text

    def _safe(self, fn, *a, **kw):
        """خطای هر نوع در مسیر تلگرام هرگز نباید ارسال بله را مختل کند."""
        try:
            fn(*a, **kw)
        except Exception:           # noqa: BLE001
            self.lane.counters["submit_errors"] += 1

    def _tg_html(self, html):
        """مثل _tg ولی برای HTML: امضا در متن escape شده است."""
        if self.tg_sig and self.sig:
            esc, new = _esc(self.sig), _esc(self.tg_sig)
            if html.endswith(esc):
                return html[: -len(esc)] + new
        return html

    @staticmethod
    def _split_rich(kw):
        """rich (از render.for_poll) را از kw جدا می‌کند: (tg_html، kw بدون rich + فقط بخش‌های مخصوص بله)."""
        rich = kw.pop("rich", None) or {}
        bale = {k: v for k, v in rich.items() if k != "tg_html"}
        if bale:
            kw["rich"] = bale
        return rich.get("tg_html"), kw

    @staticmethod
    def _split_story(kw):
        """story (از poll.forward): ref/tg_ref برای مسیر تلگرام؛ شناسه‌ی پیام بله برای ریپلای در بله (فقط وقتی هست به کلاینت واقعی می‌رسد)."""
        st = kw.pop("story", None) or {}
        lane = {k: v for k, v in (("ref", st.get("ref")), ("reply_ref", st.get("tg_ref"))) if v}
        if st.get("bale"):
            kw["story"] = {"bale": st["bale"]}
        return lane, kw

    def send_text(self, chat_id, text, **kw):
        html, kw = self._split_rich(kw)
        topic = kw.pop("tg_topic", "")
        lane_kw, kw = self._split_story(kw)                           # فقط برای مسیر تلگرام (انتخاب مجموعه‌ی واکنش)؛ به بله نمی‌رود
        qkind = kw.get("kind")                                        # راهنمای نوعِ Smart Quote (به بله هم می‌رسد)
        if str(chat_id) == self.main:
            self._safe(self.lane.submit_text, self._tg(text), *([self._tg_html(html)] if html else []), **({"topic": topic} if topic else {}), **({"qkind": qkind} if qkind else {}), **lane_kw)   # بدون موضوع: امضای قبلیِ lane دست‌نخورده
        return self.real.send_text(chat_id, text, **kw)          # kw (مثل silent=True) فقط وقتی داده شده به بله می‌رسد

    def send_media(self, chat_id, path, caption, media_type, **kw):
        html, kw = self._split_rich(kw)
        topic = kw.pop("tg_topic", "")
        lane_kw, kw = self._split_story(kw)
        qkind = kw.get("kind")
        if str(chat_id) == self.main:
            self._safe(self.lane.submit_media, path, self._tg(caption or ""), media_type, *([self._tg_html(html)] if html else []), **({"topic": topic} if topic else {}), **({"qkind": qkind} if qkind else {}), **lane_kw)
        return self.real.send_media(chat_id, path, caption, media_type, **kw)

    def __getattr__(self, name):
        return getattr(self.real, name)
# rich-render:v1
# story-thread:v1
# btn-colors:v1
# smart-quote-tg:v1
