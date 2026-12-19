"""آزمون قابلیت‌های Bot API بله، قبل از روشن کردن رندر غنی روی کانال اصلی.

اجرا (به چت خصوصی خودت، نه کانال):
    BALE_BOT_TOKEN=... python probe_bale.py --chat 123456789
    (یا BALE_ADMIN_CHAT را بگذار و --chat را نده)

چه می‌کند: چند پیام «برچسب‌دار» می‌فرستد و برای هر قابلیت می‌نویسد که API آن را پذیرفت یا رد کرد.
نکته‌ی مهم: «پذیرفته شد» یعنی خطا نداد، نه اینکه درست نمایش داده شده! پیام‌های رسیده را در برنامه‌ی بله ببین:
  - پیام ۲ (parse_mode) و ۳ (بدون پارامتر): کدام‌یک متن را «بولد» نشان می‌دهد؟ اگر ستاره‌ها (*) عیناً دیده شدند یعنی آن حالت مارک‌داون نیست.
خروجی پایان: متغیرهای پیشنهادی (RICH_BALE / BALE_PARSE_MODE / RICH_BALE_BTN). توکن هرگز چاپ نمی‌شود.
"""
import argparse
import base64
import json
import os
import sys

from bale_client import BaleClient, BaleError

# PNG یک‌پیکسلی برای آزمون ارسال عکس
_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")
_MD = "*بولد* و _کج_ و `کد`"


def _try(results, name, fn):
    try:
        out = fn()
        results[name] = "ok"
        return out
    except BaleError as exc:
        results[name] = f"rejected ({exc})"
    except Exception as exc:                       # noqa: BLE001
        results[name] = f"error ({type(exc).__name__})"
    return None


def run(chat, client=None):
    c = client or BaleClient(os.environ["BALE_BOT_TOKEN"].strip())
    r = {}
    tag = lambda i, s: f"[probe {i}/14] {s}"     # noqa: E731
    first = _try(r, "plain", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(1, "متن ساده")}))
    _try(r, "parse_mode_Markdown", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(2, "parse_mode=Markdown → ") + _MD, "parse_mode": "Markdown"}))
    _try(r, "markdown_without_param", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(3, "بدون parse_mode → ") + _MD}))
    _try(r, "parse_mode_HTML", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(4, "parse_mode=HTML → ") + "<b>بولد</b>", "parse_mode": "HTML"}))
    kb = json.dumps({"inline_keyboard": [[{"text": "🔗 دکمه‌ی لینک", "url": "https://ble.ir"}]]}, ensure_ascii=False)
    _try(r, "inline_url_button", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(5, "دکمه‌ی اینلاین"), "reply_markup": kb}))
    _try(r, "disable_notification", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(6, "بی‌صدا"), "disable_notification": "true"}))

    def photo():
        import io
        return c._post("sendPhoto", {"chat_id": chat, "caption": tag(7, "عکس با کپشن") + " " + _MD, "parse_mode": "Markdown"}, files={"photo": ("p.png", io.BytesIO(_PNG))})
    _try(r, "photo_caption_markdown", photo)

    def group():
        import io
        media = json.dumps([{"type": "photo", "media": "attach://p1", "caption": tag(8, "آلبوم")}, {"type": "photo", "media": "attach://p2"}])
        return c._post("sendMediaGroup", {"chat_id": chat, "media": media}, files={"p1": ("a.png", io.BytesIO(_PNG)), "p2": ("b.png", io.BytesIO(_PNG))})
    _try(r, "send_media_group", group)

    _try(r, "quote_bar_unicode", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(10, "نوار کوت (QUOTE_MODE=bar)") + "\n\u200f▎ خط اولِ نقل\n\u200f▎\n\u200f▎ خط دوم"}))
    _try(r, "quote_md_param", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(11, "با parse_mode=Markdown") + "\n> خط نقل‌قول", "parse_mode": "Markdown"}))
    _try(r, "quote_md_noparam", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(12, "بدون parse_mode") + "\n> خط نقل‌قول"}))
    mid = (first or {}).get("message_id")
    if mid:
        _try(r, "native_reply", lambda: c._post("sendMessage", {"chat_id": chat, "text": tag(13, "ریپلای واقعی به پیام ۱"), "reply_to_message_id": mid}))
    else:
        r["native_reply"] = "skipped (no message_id)"
    if mid:
        _try(r, "edit_message_text", lambda: c._post("editMessageText", {"chat_id": chat, "message_id": mid, "text": tag(9, "ویرایش شد ✅")}))
        def pin():
            c._post("pinChatMessage", {"chat_id": chat, "message_id": mid})
            c._post("unpinChatMessage", {"chat_id": chat, "message_id": mid})
        _try(r, "pin_unpin", pin)
    else:
        r["edit_message_text"] = r["pin_unpin"] = "skipped (no message_id)"
    return r


def advise(r):
    ok = lambda k: r.get(k) == "ok"      # noqa: E731
    lines = []
    if ok("parse_mode_Markdown"):
        lines.append("RICH_BALE=md و BALE_PARSE_MODE=Markdown  (فقط اگر در پیام ۲ بولد واقعی دیدی)")
    elif ok("markdown_without_param"):
        lines.append("RICH_BALE=md و BALE_PARSE_MODE=none  (فقط اگر در پیام ۳ بولد واقعی دیدی؛ یعنی بله خودش مارک‌داون را می‌خواند)")
    else:
        lines.append("RICH_BALE=fancy  (مارک‌داون پذیرفته نشد؛ قالب یونیکدی بی‌خطر است)")
    lines.append("RICH_BALE_BTN=on  (دکمه‌ی لینک پذیرفته شد)" if ok("inline_url_button") else "RICH_BALE_BTN=off  (دکمه پذیرفته نشد)")
    lines.append("QUOTE_MODE=bar  (نوار یونیکد؛ همیشه امن. در پیام ۱۰ ببین نوار سمت راستِ متن است)" if ok("quote_bar_unicode") else "QUOTE_MODE=off  (حتی متن ساده رد شد؛ مشکل از اتصال است)")
    if ok("quote_md_param") or ok("quote_md_noparam"):
        lines.append("QUOTE_MODE=md  (فقط اگر در پیام ۱۱ یا ۱۲ خط «>» واقعاً به‌شکل نقل‌قول نمایش داده شد؛ «پذیرفته شد» کافی نیست)")
    lines.append("ریپلای واقعی کار می‌کند (STORY_REPLY)" if ok("native_reply") else "ریپلای واقعی پذیرفته نشد؛ فقط کوت بصری استفاده می‌شود")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--chat", default=os.environ.get("BALE_ADMIN_CHAT", ""))
    args = ap.parse_args(argv)
    if not os.environ.get("BALE_BOT_TOKEN") or not args.chat:
        print("BALE_BOT_TOKEN و --chat (یا BALE_ADMIN_CHAT) لازم است.", file=sys.stderr)
        return 2
    res = run(args.chat)
    for k, v in res.items():
        print(f"{'✅' if v == 'ok' else '❌'} {k}: {v}")
    print("\nپیشنهاد:")
    for ln in advise(res):
        print(" -", ln)
    print("\nپیام‌های رسیده را در بله ببین و فقط بعد از تأیید ظاهر، متغیرها را روشن کن.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
