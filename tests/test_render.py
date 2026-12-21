"""تست‌های رندر غنی: render.py + یکپارچگی با bale_client / telegram_out (پس از اعمال پچ)."""
import io
import json
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import render                                   # noqa: E402
import telegram_out as tg                        # noqa: E402
from bale_client import BaleClient, BaleError    # noqa: E402

SIG = "✍️  F16\n\n⚔️ @Bale_Dr"
NOW = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)       # ۱۴:۳۰ تهران
LONG = "جمله‌ی بلند خبر. " * 60


def cfg(**kw):
    base = dict(RICH_MODE=True, BADGE=True, STORY_LABEL=True, TOPIC_TAGS=True, TLDR_MIN_CHARS=50, RICH_TITLE="first_line",
                RICH_TG="html", RICH_BALE="fancy", RICH_QUOTE_MIN=600, RICH_STAMP=True, SIGNATURE=SIG,
                RICH_BALE_BTN=False, RICH_BALE_BTN_URL="", RICH_CARD=False)
    base.update(kw)
    return NS(**base)


DECO = {"imp": 5, "topic": "military", "sum": "خلاصه‌ی یک‌خطی", "fu": "development", "of": 1}
TEXT = "حمله به پایگاه نظامی گزارش شد\nبه گزارش منابع محلی دست‌کم ده نفر زخمی شده‌اند و تحقیقات ادامه دارد."


# ------------------------------------------------------------------ render.py
def test_off_returns_none():
    assert render.for_poll(TEXT, DECO, cfg(RICH_MODE=False)) is None
    assert render.for_poll(TEXT, DECO, NS()) is None


def test_split_title():
    assert render.split_title(TEXT)[0] == "حمله به پایگاه نظامی گزارش شد"
    assert render.split_title("یک خط تنها بدون ادامه")[0] == ""
    assert render.split_title("فوری:\nمتن خبر اینجاست و ادامه دارد")[0] == ""        # خط تمام‌شده با «:» تیتر نیست
    assert render.split_title("x" * 200 + "\nمتن")[0] == ""                          # خیلی بلند
    assert render.split_title("🔴 🔴\nمتن خبر")[0] == ""                              # فقط نماد


def test_plain_layout_and_signature_last():
    r = render.for_poll(TEXT, DECO, cfg(), NOW)
    p = r["plain"]
    assert p.endswith(SIG)                                          # FanoutBale._tg به همین وابسته است
    for part in ("🔴 فوری", "🔄 تحول تازه", "🪖 نظامی", "▌ حمله به پایگاه", "📝 خلاصه‌ی یک‌خطی", "#نظامی", "🕐 14:30"):          # ساعت با ارقام لاتین
        assert part in p, part
    assert p.index("🔴") < p.index("▌") < p.index("📝") < p.index("به گزارش") < p.index("#نظامی") < p.index("✍️")


def test_without_decorations_equals_old_caption():
    c = cfg(BADGE=False, STORY_LABEL=False, TOPIC_TAGS=False, TLDR_MIN_CHARS=0, RICH_TITLE="off", RICH_STAMP=False)
    assert render.for_poll(TEXT, {}, c)["plain"] == TEXT + "\n\n" + SIG       # همان build_caption قبلی


def test_html_escapes_and_quotes():
    evil = "<b>x</b> & y <script>"
    r = render.for_poll("تیتر کوتاه خبر مهم امروز\n" + evil, DECO, cfg(TLDR_MIN_CHARS=10), NOW)
    h = r["extra"]["tg_html"]
    assert "&lt;b&gt;x&lt;/b&gt; &amp; y &lt;script&gt;" in h and "<script>" not in h
    assert "<b>🔴 فوری · 🔄 تحول تازه</b>" in h and "<blockquote>📝 خلاصه‌ی یک‌خطی</blockquote>" in h
    long_h = render.for_poll("تیتر کوتاه خبر مهم امروز\n" + LONG, DECO, cfg(), NOW)["extra"]["tg_html"]
    assert "<blockquote expandable>" in long_h
    assert "<blockquote expandable>" not in render.for_poll(TEXT, DECO, cfg(), NOW)["extra"]["tg_html"]
    assert "<blockquote expandable>" not in render.for_poll("تیتر کوتاه خبر مهم امروز\n" + LONG, DECO, cfg(RICH_QUOTE_MIN=0), NOW)["extra"]["tg_html"]


def test_visible_len_and_limits():
    assert render.visible_len("<b>a&amp;b</b>") == 3
    huge = render.for_poll("t" * 5000, DECO, cfg(), NOW)
    assert "tg_html" not in huge["extra"]                           # از ۴۰۹۶ می‌گذرد: فقط plain (تقسیم مثل قبل)


def test_target_switches_and_md():
    assert "tg_html" not in render.for_poll(TEXT, DECO, cfg(RICH_TG="plain"))["extra"]
    assert "bale_md" not in render.for_poll(TEXT, DECO, cfg())["extra"]
    md = render.for_poll("تیتر کوتاه خبر مهم امروز\nمتن *با* `کد` و [لینک]", DECO, cfg(RICH_BALE="md"), NOW)["extra"]["bale_md"]
    assert md.startswith("*🔴 فوری · 🔄 تحول تازه*") and "*با*" not in md and "`" not in md and "[" not in md


def test_ai_title_mode():
    d = dict(DECO, title="  تیتر   هوشمند ")
    p = render.build_post(TEXT, d, cfg(RICH_TITLE="ai"), NOW)
    assert p.title == "تیتر هوشمند" and p.body == TEXT                # با تیتر AI متن دست‌نخورده می‌ماند
    p2 = render.build_post(TEXT, DECO, cfg(RICH_TITLE="ai"), NOW)      # AI تیتر نداد: خط اول
    assert p2.title.startswith("حمله به پایگاه")


def test_card_args_and_button():
    assert render.for_poll(TEXT, DECO, cfg())["card"] is None
    c = render.for_poll(TEXT, DECO, cfg(RICH_CARD=True, RICH_CARD_MIN_IMP=5, RICH_CARD_BRAND="@x", RICH_FONT=""), NOW)["card"]
    assert c["title"].startswith("حمله به پایگاه") and c["topic"] == "military" and c["brand"] == "@x"
    assert render.for_poll(TEXT, dict(DECO, imp=4), cfg(RICH_CARD=True))["card"] is None
    mk = render.for_poll(TEXT, DECO, cfg(RICH_BALE_BTN=True, RICH_BALE_BTN_URL="https://t.me/x", RICH_BALE_BTN_TEXT="TG"))["extra"]["bale_markup"]
    assert json.loads(mk)["inline_keyboard"][0][0] == {"text": "TG", "url": "https://t.me/x"}


# ------------------------------------------------------------------ bale_client
class Resp:
    def __init__(self, status=200, payload=None):
        self.status_code, self._p = status, payload if payload is not None else {"ok": True, "result": {"message_id": 7}}

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            e = requests.HTTPError("x")
            e.response = self
            raise e

    def json(self):
        return self._p


class Sess:
    def __init__(self, *statuses):
        self.calls, self.statuses = [], list(statuses)

    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append((url.rsplit("/", 1)[-1], dict(data or {})))
        return Resp(self.statuses.pop(0) if self.statuses else 200)


def bale(*st):
    c = BaleClient("TOKEN")
    c.session = Sess(*st)
    return c


RICH = {"bale_md": "*md*", "bale_markup": '{"inline_keyboard": []}'}


def test_bale_plain_path_unchanged():
    c = bale()
    c.send_text("@c", "hello")
    assert c.session.calls == [("sendMessage", {"chat_id": "@c", "text": "hello"})]
    c.send_text("@c", "hi", silent=True)
    assert c.session.calls[1][1] == {"chat_id": "@c", "text": "hi", "disable_notification": "true"}


def test_bale_rich_accepted_and_parse_mode_env(monkeypatch=None):
    c = bale()
    os.environ.pop("BALE_PARSE_MODE", None)
    c.send_text("@c", "plain", rich=RICH)
    d = c.session.calls[0][1]
    assert d["text"] == "*md*" and d["parse_mode"] == "Markdown" and d["reply_markup"] == RICH["bale_markup"]
    os.environ["BALE_PARSE_MODE"] = "none"
    try:
        c2 = bale()
        c2.send_text("@c", "plain", rich=RICH)
        assert "parse_mode" not in c2.session.calls[0][1] and c2.session.calls[0][1]["text"] == "*md*"
    finally:
        os.environ.pop("BALE_PARSE_MODE", None)


def test_bale_rich_rejected_falls_back_and_keeps_silent():
    c = bale(400, 400)                       # rich+silent رد → (داخلی بدون silent) رد → ساده با silent
    c.send_text("@c", "plain", silent=True, rich=RICH)
    assert len(c.session.calls) == 3
    last = c.session.calls[-1][1]
    assert last == {"chat_id": "@c", "text": "plain", "disable_notification": "true"}
    assert c._silent_ok is True and c._rich_bad == 1


def test_bale_rich_disables_after_three_and_ambiguous_not_resent():
    c = bale(400, 200, 400, 200, 400, 200)
    for _ in range(3):
        c.send_text("@c", "p", rich=RICH)
    assert c._rich_ok is False
    c.send_text("@c", "p", rich=RICH)
    assert c.session.calls[-1][1] == {"chat_id": "@c", "text": "p"}
    c2 = bale(504)                                  # تحویل نامشخص: هرگز دوباره فرستاده نمی‌شود
    try:
        c2.send_text("@c", "p", rich=RICH)
        assert False
    except BaleError as exc:
        assert exc.delivered is None and len(c2.session.calls) == 1


def test_bale_media_caption(tmp_path=None):
    import tempfile
    f = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    f.write(b"x"); f.close()
    try:
        c = bale()
        c.send_media("@c", f.name, "cap", "photo", rich=RICH)
        d = c.session.calls[0][1]
        assert d["caption"] == "*md*" and d["parse_mode"] == "Markdown"
        c2 = bale()
        c2.send_media("@c", f.name, "x" * 1100, "photo", rich=RICH)       # کپشن بلند: مثل قبل (متن جدا)، بدون مارک‌داون
        assert "caption" not in c2.session.calls[0][1] and c2.session.calls[1][0] == "sendMessage"
    finally:
        os.unlink(f.name)


# ------------------------------------------------------------------ telegram_out
class St:
    def __init__(self):
        self.data, self.dirty = {}, False


class Bot:
    def __init__(self, fail_html=False):
        self.calls, self.fail_html = [], fail_html

    def send_text(self, chat, text, markup=None, parse_mode=None):
        self.calls.append(("text", text, parse_mode))
        if parse_mode and self.fail_html:
            raise tg.TgError("x", status=400, kind="parse")
        return {"message_id": 1}

    def send_media(self, chat, path, caption, kind, markup=None, parse_mode=None):
        self.calls.append(("media", caption, parse_mode))
        return {"message_id": 2}


class OldBot:                                       # امضای قدیمی (بدون parse_mode): مسیر بدون رندر غنی نباید آن را بشکند
    def __init__(self):
        self.calls = []

    def send_text(self, chat, text, markup=None):
        self.calls.append(text)
        return {}


def lane(bot):
    return tg.TelegramLane(bot, "@c", St())


def test_lane_old_path_unchanged():
    b = OldBot(); l = lane(b)
    assert l.submit_text("plain")
    assert l._send(l._head()) is None and b.calls == ["plain"]


def test_lane_html_and_fallback():
    b = Bot(); l = lane(b)
    l.submit_text("plain", "<b>h</b>")
    assert l._send(l._head()) is None and b.calls == [("text", "<b>h</b>", "HTML")]
    b2 = Bot(fail_html=True); l2 = lane(b2)
    l2.submit_text("plain2", "<b>h</b>")
    assert l2._send(l2._head()) is None
    assert b2.calls == [("text", "<b>h</b>", "HTML"), ("text", "plain2", None)] and l2.counters["html_rejected"] == 1


def test_lane_dedupe_key_uses_plain_text():
    l = lane(Bot())
    assert l.submit_text("same", "<b>a</b>") and not l.submit_text("same", "<i>b</i>")


def test_lane_media_html_caption_limit(tmp_path=None):
    import tempfile
    f = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False); f.write(b"1"); f.close()
    try:
        b = Bot(); l = lane(b)
        l.submit_media(f.name, "plain cap", "photo", "<b>cap</b>")
        l._send(l._head())
        assert b.calls[0] == ("media", "<b>cap</b>", "HTML")
        b2 = Bot(); l2 = lane(b2)
        big = "<b>" + "x" * 1100 + "</b>"
        l2.submit_media(f.name, "p" * 1100, "photo", big)
        l2._send(l2._head())
        assert b2.calls[0] == ("media", "p" * 1100, None)           # HTML از سقف کپشن می‌گذرد: ساده
    finally:
        os.unlink(f.name)


def test_telegrambot_payloads():
    class S:
        def __init__(self): self.calls = []
        def post(self, url, data=None, files=None, timeout=None):
            self.calls.append(dict(data)); return Resp()
    s = S(); bot = tg.TelegramBot("T", session=s)
    bot.send_text("@c", "x")
    bot.send_text("@c", "<b>x</b>", parse_mode="HTML")
    assert "parse_mode" not in s.calls[0] and s.calls[1]["parse_mode"] == "HTML"


class RealBale:
    def __init__(self): self.calls = []
    def send_text(self, chat, text, **kw): self.calls.append((chat, text, kw)); return {"message_id": 1}
    def send_media(self, chat, path, caption, kind, **kw): self.calls.append((chat, caption, kind, kw)); return {}


class Lane:
    def __init__(self): self.calls, self.counters = [], __import__("collections").Counter()
    def submit_text(self, *a): self.calls.append(("text",) + a)
    def submit_media(self, *a): self.calls.append(("media",) + a)


def test_fanout_splits_rich():
    real, ln = RealBale(), Lane()
    fb = tg.FanoutBale(real, ln, "@main", signature="SIG", tg_signature="TGSIG")
    fb.send_text("@main", "plain\n\nSIG", silent=True, rich={"tg_html": "<b>x</b>\n\nSIG", "bale_md": "*md*"})
    assert ln.calls == [("text", "plain\n\nTGSIG", "<b>x</b>\n\nTGSIG")]
    assert real.calls == [("@main", "plain\n\nSIG", {"silent": True, "rich": {"bale_md": "*md*"}})]
    fb.send_text("@admin", "alert", rich={"tg_html": "h"})
    assert len(ln.calls) == 1 and real.calls[-1] == ("@admin", "alert", {})
    fb.send_text("@main", "old")                                       # بدون rich: دقیقاً رفتار قبلی
    assert ln.calls[-1] == ("text", "old") and real.calls[-1] == ("@main", "old", {})
    fb.send_media("@main", "/p", "cap\n\nSIG", "photo", rich={"tg_html": "<i>c</i>"})
    assert ln.calls[-1] == ("media", "/p", "cap\n\nTGSIG", "photo", "<i>c</i>") and real.calls[-1][3] == {}


if __name__ == "__main__":                                  # اجرای بدون pytest: python tests/test_render.py
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); n += 1
    print(f"{n} tests passed")


# ------------------------------------------------------------------ HEADER_GAP: بعد از سربرگ دقیقاً یک خط خالی
def _gap_variants():
    """(نام، متن، deco، cfg) برای ترکیب‌های مختلفِ سربرگ/یادداشت/تیتر/خلاصه/متن."""
    short = "یک خط خبر بدون تیتر جدا"
    return [
        ("full", TEXT, DECO, cfg()),
        ("badge_only", TEXT, {"imp": 4}, cfg(TOPIC_TAGS=False, STORY_LABEL=False, TLDR_MIN_CHARS=0)),
        ("topic_only", TEXT, {"topic": "military"}, cfg(BADGE=False, TLDR_MIN_CHARS=0)),
        ("no_title", short, DECO, cfg(RICH_TITLE="off")),
        ("ai_title", short, {**DECO, "title": "تشدید حملات ایران در پی ناکامی در رفع محاصره آمریکا"}, cfg(RICH_TITLE="ai")),
        ("long_body", LONG, DECO, cfg()),
        ("no_stamp_no_sig", TEXT, DECO, cfg(RICH_STAMP=False, SIGNATURE="")),
    ]


def _render_all(text, deco, c):
    post = render.build_post(text, {**deco, "reply_note": deco.get("reply_note", "")}, c, NOW)
    return {"plain": render.to_plain(post), "html": render.to_html(post, 0), "md": render.to_md(post)}, post


def test_header_gap_exactly_one_blank_line_everywhere():
    for name, text, deco, c in _gap_variants():
        outs, post = _render_all(text, deco, c)
        for fmt, msg in outs.items():
            assert "\n\n\n" not in msg, (name, fmt)                     # هیچ‌جا خط خالیِ اضافه نیست
            assert msg == msg.strip(), (name, fmt)                      # خط خالیِ ابتدا/انتها ندارد
            if not (post.head or post.topic):
                assert not msg.startswith("\n"), (name, fmt)
                continue
            lines = msg.split("\n")
            hdr_end = 2 if fmt != "html" else 1                         # plain/md: خط سربرگ + خط‌جداکننده؛ html: فقط خط سربرگ
            if fmt != "html":
                assert render.RULE in lines[1], (name, fmt)
            assert len(lines) > hdr_end and lines[hdr_end] == "", (name, fmt, lines[:4])    # دقیقاً یک خط خالی بعد از سربرگ
            assert len(lines) > hdr_end + 1 and lines[hdr_end + 1].strip() != "", (name, fmt)   # و بعدش محتواست، نه خط خالیِ دوم


def test_header_gap_matches_requested_example_html():
    deco = {"imp": 4, "topic": "military", "title": "🌐 تشدید حملات ایران در پی ناکامی در رفع محاصره آمریکا"}
    c = cfg(STORY_LABEL=False, TLDR_MIN_CHARS=0, RICH_TITLE="ai", RICH_STAMP=False, TOPIC_TAGS=True, SIGNATURE="")
    r = render.for_poll("متن کامل خبر اینجا قرار می‌گیرد", deco, c, NOW)
    html = r["extra"]["tg_html"]
    assert html.startswith("<b>🟠 مهم</b> ┃ 🪖 نظامی\n\n<b>🌐 تشدید حملات ایران در پی ناکامی در رفع محاصره آمریکا</b>\n\n")
    assert r["plain"].startswith("🟠 مهم ┃ 🪖 نظامی\n" + render.RULE + "\n\n▌ 🌐 تشدید حملات")


def test_header_gap_story_note_stays_with_title():
    c = cfg()
    post = render.build_post(TEXT, {**DECO, "reply_note": "↩️ ادامه‌ی خبر ساعت ۱۴:۱۰"}, c, NOW)
    for msg in (render.to_plain(post), render.to_html(post, 0), render.to_md(post)):
        assert "\n\n\n" not in msg
        head, rest = msg.split("\n\n", 1)
        assert "↩️" not in head and rest.startswith(("↩️", "<i>↩️"))        # یادداشت و تیتر بعد از خط خالی، با هم


def test_header_gap_legacy_decorate_and_no_header():
    import presentation
    t = presentation.decorate("متن " * 30, {"imp": 5, "sum": "خلاصه", "fu": "", "of": 0}, badge_on=True, tldr_min=10)
    assert t.startswith("🔴 فوری\n\n📝 خلاصه\n\n") and "\n\n\n" not in t
    # بدون سربرگ، هیچ خط خالیِ ابتدایی ساخته نمی‌شود
    r = render.for_poll(TEXT, {}, cfg(BADGE=False, TOPIC_TAGS=False, STORY_LABEL=False, TLDR_MIN_CHARS=0, RICH_STAMP=False, SIGNATURE=""), NOW)
    assert not r["plain"].startswith("\n") and r["plain"].startswith("▌ ")


def test_header_gap_survives_smart_quote_and_keeps_title_outside():
    import quote
    st = NS(QUOTE_MODE="bar", QUOTE_KINDS="news", QUOTE_BAR="▎", QUOTE_SHORT_MAX=160, QUOTE_RTL=True, SIGNATURE=SIG, RICH_QUOTE_MIN=0)
    eng = quote.from_settings(st)
    long_text = TEXT + "\nجمله‌ی دیگری از متن خبر.\n\nپاراگراف دوم خبر که ادامه می‌دهد."
    r = render.for_poll(long_text, DECO, cfg(), NOW)
    out = eng.apply(r["plain"], "news")
    head, rest = out.split("\n\n", 1)
    assert head == "🔴 فوری · 🔄 تحول تازه ┃ 🪖 نظامی\n" + render.RULE and "▎" not in head
    assert rest.startswith("▌ حمله به پایگاه نظامی گزارش شد\n\n"), rest[:80]            # تیتر بیرون از کوت می‌ماند
    assert "\n\n\n" not in out
    h = eng.apply(r["extra"]["tg_html"], "news", fmt="html")
    assert h.startswith("<b>🔴 فوری · 🔄 تحول تازه</b> ┃ 🪖 نظامی\n\n<b>حمله به پایگاه نظامی گزارش شد</b>\n\n")
    assert "▎" not in h.split("\n\n")[1]
