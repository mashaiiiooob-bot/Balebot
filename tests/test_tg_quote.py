"""Smart Quote برای تلگرام (TelegramLane/FanoutBale) — همان موتور quote.py که بله استفاده می‌کند.
بدون دسترسی به تلگرام واقعی: فقط «متن/پارامترِ ارسالی» سنجیده می‌شود، نه ظاهرِ رندرشده در اپ."""
import asyncio, collections, os, re, sys, tempfile
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import quote, render, settings
import telegram_out as tg
from bale_client import BaleClient, TEXT_LIMIT, valid_message_id

SIG, TGSIG = "✍️  F16\n\n⚔️ @Bale_Dr", "✍️  TG\n\n⚔️ @Tg_Dr"
BAR, RLM = "▎", "\u200f"
_S = {k: getattr(settings, k, None) for k in ("SIGNATURE", "QUOTE_MODE", "QUOTE_BAR", "QUOTE_SHORT_MAX", "QUOTE_RTL", "QUOTE_KINDS", "RICH_QUOTE_MIN")}


def cfg(**kw):
    for k, v in dict(SIGNATURE=SIG, QUOTE_MODE="bar", QUOTE_BAR="▎", QUOTE_SHORT_MAX=160, QUOTE_RTL=True, QUOTE_KINDS="news,update,analysis,system", RICH_QUOTE_MIN=600).items():
        setattr(settings, k, v)
    for k, v in kw.items():
        setattr(settings, k, v)


class St:
    def __init__(self): self.data, self.dirty = {}, False


class Bot:
    """مثل TelegramBot.send_text/send_media؛ هر فراخوانی را ثبت می‌کند."""
    def __init__(self, fail=None): self.calls, self.n, self.fail = [], 500, list(fail or [])
    def _rec(self, kind, body, markup, parse_mode, reply_to, path=None):
        self.calls.append(dict(kind=kind, body=body, markup=markup, parse_mode=parse_mode, reply_to=reply_to))
        if self.fail:
            raise self.fail.pop(0)
        self.n += 1
        return {"message_id": self.n}
    def send_text(self, chat, text, markup=None, parse_mode=None, reply_to=None): return self._rec("text", text, markup, parse_mode, reply_to)
    def send_media(self, chat, path, caption, kind, markup=None, parse_mode=None, reply_to=None): return self._rec("media:" + kind, caption, markup, parse_mode, reply_to)


def lane(bot=None, sigs=(SIG,)):
    l = tg.TelegramLane(bot or Bot(), "@c", St())
    l.quote_sigs = tuple(sigs)
    return l


def drain(l, n=None):
    """همه‌ی آیتم‌های صف را مثل _run می‌فرستد (بدون asyncio/خواب)."""
    out = []
    while l._head() is not None:
        item = l._head()
        err = l._send(item)
        assert err is None, err
        l._note_ref(item); l._finish(item); l._remember(item["key"], 1000); out.append(item)
    return out


def send_one(text, html=None, bot=None, **kw):
    l = lane(bot)
    l.submit_text(text, html, **kw)
    drain(l)
    return l.bot.calls[0]


def make_rich(text="خلاصه‌ی خبر", body=None, imp=5, **extra):
    c = NS(RICH_MODE=True, BADGE=True, STORY_LABEL=False, TOPIC_TAGS=True, TLDR_MIN_CHARS=10, RICH_TITLE="first_line", RICH_TG="html", RICH_BALE="fancy",
           RICH_QUOTE_MIN=600, RICH_STAMP=True, SIGNATURE=SIG, RICH_CARD=False, RICH_BALE_BTN=False)
    for k, v in extra.items():
        setattr(c, k, v)
    body = body or ("وزیر خارجه از توافق جدید میان دو کشور خبر داد و جزئیات را اعلام کرد\nمتن اول خبر که کمی بلندتر است.\nمتن دوم خبر.\n\nپاراگراف دوم خبر.")
    deco = {"imp": imp, "topic": "politics", "sum": text, "of": 0, "fu": ""}
    r = render.for_poll(body, deco, c)
    return r["plain"], r["extra"]["tg_html"]


def balanced(h):
    """تگ‌های blockquote متوازن و بدون تو‌در‌تو."""
    depth = 0
    for m in re.finditer(r"<(/?)blockquote\b[^>]*>", h):
        depth += -1 if m.group(1) else 1
        assert 0 <= depth <= 1, h
    assert depth == 0, h
    return True


PLAIN, HTML = make_rich()
assert "<blockquote>📝" in HTML and render.RULE in PLAIN

# ---------------------------------------------------------------- ۱) خاموش = رفتار قبلی بایت‌به‌بایت
cfg(QUOTE_MODE="off")
c = send_one(PLAIN, HTML)
assert c["body"] == HTML and c["parse_mode"] == "HTML" and c["reply_to"] is None
c = send_one(PLAIN)
assert c["body"] == PLAIN and c["parse_mode"] is None

# ---------------------------------------------------------------- ۲) خبر مستقل بدون HTML: همان نتیجه‌ی بله (الگوریتم مشترک)
cfg()
eng = quote.from_settings(settings)
bale = BaleClient("T"); sent = []
bale.session = NS(post=lambda url, data=None, files=None, timeout=None: (sent.append(dict(data)), NS(status_code=200, raise_for_status=lambda: None, json=lambda: {"ok": True, "result": {"message_id": 1}}))[1])
bale.send_text("C", PLAIN)
c = send_one(PLAIN)
assert c["body"] == sent[0]["text"] == eng.apply(PLAIN, "news") != PLAIN          # تلگرامِ متنی ≡ بله
assert c["parse_mode"] is None and c["reply_to"] is None and "▎" in c["body"]
assert c["body"].startswith(PLAIN.split("\n\n")[0]) and c["body"].endswith(SIG)    # سربرگ و امضا بیرون از کوت

# ---------------------------------------------------------------- ۳) HTML + bar: سربرگ/تیتر/خلاصه/پانویس/امضا دست‌نخورده، بدنه نوار
c = send_one(PLAIN, HTML)
h = c["body"]
assert c["parse_mode"] == "HTML" and balanced(h)
assert h.startswith("\n\n".join(HTML.split("\n\n")[:2]) + "\n\n<blockquote>📝")    # سربرگ، یک خط خالی، تیتر، بعد خلاصه‌ی بومی
assert h.count("<blockquote") == 1                                                # بلوک بومیِ موجود تکرار نشد
assert RLM + BAR + " متن اول خبر" in h and RLM + BAR + " پاراگراف دوم" in h and RLM + BAR + "\n" in h
assert re.search(r"\n\n#\S+ ┃ 🕐 [۰-۹0-9:]+\n\n" + re.escape(SIG) + r"$", h)           # پانویس و امضا بیرون
assert not re.search(r"</blockquote>\n\n" + RLM + BAR + "\n", h)                    # کنار بلوک بومی نوارِ تنها نمی‌گذاریم
assert eng.apply(h, "news", False, fmt="html") == h                                # idempotent
assert quote.from_settings(settings).classify(PLAIN) == "news"

# ---------------------------------------------------------------- ۴) HTML + md: بدنه = یک <blockquote> بومی؛ نسخه‌ی متنی = bar
cfg(QUOTE_MODE="md")
c = send_one(PLAIN, HTML)
h = c["body"]
assert balanced(h) and h.count("<blockquote") == 2 and "<blockquote>📝" in h
assert h.split("</blockquote>")[1].lstrip().startswith("<blockquote>") and "متن اول خبر" in h.split("</blockquote>")[1]   # بعد از خلاصه، بدنه در بلوک بومیِ دوم
assert RLM + BAR not in h                                                             # md: نوار یونیکد نمی‌گیرد
assert h.endswith(SIG) and eng.with_mode("md").apply(h, "news", False, fmt="html") == h
# بدنه‌ی بلند: جمع‌شونده
LONGP, LONGH = make_rich(body="تیتر خبر برای آزمون سیستم بزرگ\n" + "جمله‌ی بلند آزمایشی. " * 60)
cfg(QUOTE_MODE="md", RICH_QUOTE_MIN=600)
assert "<blockquote expandable>" in LONGH and balanced(send_one(LONGP, LONGH)["body"])
# md بدون HTML: escape + بلوک بومی (بدون parse خطر)؛ رد HTML = همان پیام با نوار
tricky = "تیتر با نماد <b> & خطرناک\nمتن شامل a < b و x & y.\n\n" + SIG
b = Bot(fail=[tg.TgError("x", status=400, kind="parse")])
l = lane(b); l.submit_text(tricky); drain(l)
assert b.calls[0]["parse_mode"] == "HTML" and "&lt;b&gt;" in b.calls[0]["body"] and "<b>" not in b.calls[0]["body"] and balanced(b.calls[0]["body"])
assert b.calls[1]["parse_mode"] is None and RLM + BAR in b.calls[1]["body"] and l.counters["html_rejected"] == 1   # فالبک امن: متن + نوار
# رد HTMLِ غنی در md: فالبک متنیِ کوت‌شده (نه خام)
b = Bot(fail=[tg.TgError("x", status=400, kind="parse")])
l = lane(b); l.submit_text(PLAIN, HTML); drain(l)
assert b.calls[1]["parse_mode"] is None and b.calls[1]["body"] == eng.apply(PLAIN, "news")

# ---------------------------------------------------------------- ۵) ریپلای واقعی: فقط با شناسه‌ی معتبر؛ متن بدون کوتِ اضافه
cfg()
b = Bot(); l = lane(b)
l.submit_text("خبر اول " * 5 + "\n\n" + SIG, ref="A")
l.submit_text(PLAIN, HTML, ref="B", reply_ref="A")
drain(l)
assert b.calls[1]["reply_to"] == 501 and b.calls[1]["body"] == HTML                # ریپلای واقعی؛ HTML بدون کوت اضافه
assert b.calls[1]["parse_mode"] == "HTML"
# شناسه‌ی نامعتبر یا ناشناخته: ریپلای ساخته نمی‌شود و کوت بصری می‌ماند
for bad in (0, -4, "abc", True, None, "", 1.5, [], {}):
    b = Bot(); l = lane(b); l.ref_ids["A"] = bad
    l.submit_text(PLAIN, ref="B", reply_ref="A"); drain(l)
    assert b.calls[0]["reply_to"] is None and b.calls[0]["body"] == eng.apply(PLAIN, "news"), bad
b = Bot(); l = lane(b); l.submit_text(PLAIN, ref="B", reply_ref="NOPE"); drain(l)
assert b.calls[0]["reply_to"] is None and b.calls[0]["body"] != PLAIN
b = Bot(); l = lane(b); l.ref_ids["A"] = "77"                                      # رشته‌ی رقمی = عدد معتبر
l.submit_text(PLAIN, ref="B", reply_ref="A"); drain(l)
assert b.calls[0]["reply_to"] == 77 and b.calls[0]["body"] == PLAIN
# شناسه‌ی نامعتبرِ جواب API هرگز ثبت نمی‌شود
l = lane(); l._note_ref({"ref": "X", "res": {"message_id": 0}}); l._note_ref({"ref": "Y", "res": {"message_id": True}}); l._note_ref({"ref": "Z", "res": {"message_id": "9"}})
assert list(l.ref_ids.items()) == [("Z", 9)]
# ریپلای + تحلیل/سیستمی: همچنان نوار می‌گیرد (نقلِ حباب برای خبر است)
b = Bot(); l = lane(b); l.ref_ids["A"] = 5
l.submit_text("🗞 مرور خبرهای مهم\n\n🔴 مورد یک\n\n" + SIG, ref="D", reply_ref="A"); drain(l)
assert b.calls[0]["reply_to"] == 5 and BAR in b.calls[0]["body"]

# ---------------------------------------------------------------- ۶) کوتاه/سیستمی هوشمند؛ نبض و ویرایش‌پذیرها دست‌نخورده؛ تحلیل: عنوان بیرون
sysm = "⚠️ Balebot: Bale is unavailable (503)."
assert send_one(sysm)["body"] == BAR + " " + sysm
pulse = "🌍 نبض جهان\n\n📈 شدت خبرها: ▁▂▃▅\n\n🔴 خبر فوری\n\n🔄 به‌روزرسانی: ۱۴:۳۰ (وقت تهران)\n\n" + SIG
assert send_one(pulse)["body"] == pulse and send_one(pulse, "<b>x</b>")["body"] == "<b>x</b>"
cfg(QUOTE_MODE="md"); assert send_one(pulse)["body"] == pulse; cfg()
dg = "🗞 مرور خبرهای مهم (۶ ساعت اخیر)\n\n#سیاسی\n🔴 *مورد* یک با _تأکید_\n🟠 مورد دو\n\n" + SIG
o = send_one(dg)["body"]
assert o.startswith("🗞 مرور خبرهای مهم (۶ ساعت اخیر)\n\n") and BAR + " 🔴 *مورد* یک با _تأکید_" in o and o.endswith(SIG)
assert send_one(dg, qkind="raw")["body"] == dg                                      # راهنمای kind مقدم است
cfg(QUOTE_KINDS="news"); assert send_one(sysm)["body"] == sysm; cfg()               # نوعِ خاموش = بدون تغییر

# ---------------------------------------------------------------- ۷) مدیا/کپشن
f = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False); f.write(b"\xff\xd8\xff"); f.close()
mk = {"inline_keyboard": [[{"text": "x", "url": "https://t.me"}]]}
class Btn:
    def markup(self, topic=""): return mk
b = Bot(); l = lane(b); l.buttons = Btn()
l.submit_media(f.name, PLAIN, "photo", HTML); drain(l)
c = b.calls[0]
assert c["kind"] == "media:photo" and c["markup"] == mk and c["parse_mode"] == "HTML" and balanced(c["body"]) and RLM + BAR in c["body"]
assert render.visible_len(c["body"]) <= tg.CAPTION_LIMIT
b = Bot(); l = lane(b); l.submit_media(f.name, PLAIN, "video"); drain(l)           # بدون HTML: کپشن متنی با نوار
assert b.calls[0]["body"] == eng.apply(PLAIN, "news") and b.calls[0]["parse_mode"] is None
cap = "عنوان کوتاه برای این خبر آزمایشی ما\n" + "\n".join("خط %d" % i for i in range(150))
assert len(cap) <= 1024 < len(eng.apply(cap, "news"))
b = Bot(); l = lane(b); l.submit_media(f.name, cap, "photo"); drain(l)
assert b.calls[0]["body"] == cap                                                    # هرگز از ۱۰۲۴ رد نمی‌شود
b = Bot(); l = lane(b); l.ref_ids["A"] = 8; l.submit_media(f.name, PLAIN, "photo", ref="M", reply_ref="A"); drain(l)
assert b.calls[0]["reply_to"] == 8 and b.calls[0]["body"] == PLAIN
b = Bot(); l = lane(b); l.submit_media(f.name, "", "document"); drain(l)           # بدون کپشن: دست‌نخورده
assert b.calls[0]["body"] == "" and b.calls[0]["parse_mode"] is None
# مدیای ردشده → تبدیل به متن؛ همان مسیر کوت
b = Bot(fail=[tg.TgError("x", status=400, kind="media_invalid")]); l = lane(b); l.submit_media(f.name, PLAIN, "photo")
item = l._head(); err = l._send(item); assert tg.is_item_error(err)
item.update(type="text", text=item["caption"], path=None); assert l._send(item) is None
assert b.calls[1]["kind"] == "text" and b.calls[1]["parse_mode"] is None and b.calls[1]["body"] == eng.apply(PLAIN, "news")
os.unlink(f.name)

# ---------------------------------------------------------------- ۸) چندبخشی با TelegramBot واقعی (بدون شبکه): تکه‌ها ≤ ۴۰۹۶، نوار همه‌جا، امضا فقط آخر
class Sess:
    def __init__(self): self.calls = []
    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append(dict(data)); return NS(status_code=200, json=lambda: {"ok": True, "result": {"message_id": len(self.calls)}})
paras = "\n\n".join(("متن خبر شماره %d با جمله‌ای نسبتاً بلند برای آزمون. " % i) * 8 for i in range(40))
HEAD = PLAIN.split("\n\n")[0]
LONG = HEAD + "\n\n" + paras + "\n\n#سیاسی ┃ 🕐 ۱۴:۳۰\n\n" + SIG
s = Sess(); l = tg.TelegramLane(tg.TelegramBot("T", session=s), "@c", St()); l.quote_sigs = (SIG,)
l.submit_text(LONG); drain(l)
texts = [c["text"] for c in s.calls]
assert len(texts) >= 3 and all(len(t) <= TEXT_LIMIT for t in texts) and all("parse_mode" not in c for c in s.calls)
assert sum(t.count(render.RULE) for t in texts) == 1 and sum(t.count("@Bale_Dr") for t in texts) == 1 and texts[-1].rstrip().endswith("@Bale_Dr")
for t in texts[1:-1]:
    assert all(x.startswith(RLM + BAR) for x in t.split("\n") if x.strip()), t[:60]
assert "".join(texts).count("متن خبر شماره 39") == 8
# نزدیک سقف: تعداد پیام زیاد نمی‌شود
NEAR = "عنوان کوتاه برای این خبر آزمایشی ما\n" + "\n".join("خط %d" % i for i in range(560))
assert len(NEAR) <= TEXT_LIMIT < len(eng.apply(NEAR, "news"))
s = Sess(); l = tg.TelegramLane(tg.TelegramBot("T", session=s), "@c", St()); l.submit_text(NEAR); drain(l)
assert len(s.calls) == 1 and s.calls[0]["text"] == NEAR
# HTML چندبخشی/نزدیک سقف کوت نمی‌شود (برش وسط تگ ممنوع)
bigh = "<b>عنوان</b>\n\n" + "متن " * 1000 + "\n\n" + SIG
assert tg.TelegramLane._fit_html(bigh, bigh.replace("متن", "▎ متن") , 4096, False) == bigh

# ---------------------------------------------------------------- ۹) ضدتکرار و قلاب نظر روی متن خام؛ امضای تلگرام؛ راهنمای kind؛ مسیرهای FanoutBale
cfg(QUOTE_MODE="off"); l0 = lane(); l0.submit_text(PLAIN, HTML); k_off = l0._head()["key"]
cfg(); l1 = lane(); l1.submit_text(PLAIN, HTML); it = l1._head()
assert it["key"] == k_off and it["text"] == PLAIN and it["html"] == HTML           # کلید/متنِ خام با کوت تغییر نمی‌کند
seen = []; l1.on_published = lambda res, text: seen.append(text)
drain(l1); assert l1.bot.calls[0]["body"] != HTML and it["text"] == PLAIN and it["html"] == HTML   # بعد از ارسال هم آیتم خام می‌ماند (ورودی قلاب نظر)
class Real:
    def __init__(self): self.calls = []
    def send_text(self, chat, text, **kw): self.calls.append(("t", kw)); return {"message_id": 1}
    def send_media(self, chat, path, cap, kind, **kw): self.calls.append(("m", kw)); return {"message_id": 1}
b = Bot(); l = tg.TelegramLane(b, "@c", St()); fb = tg.FanoutBale(Real(), l, "@main", signature=SIG, tg_signature=TGSIG)
assert l.quote_sigs == (SIG, TGSIG)
fb.send_text("@main", PLAIN, rich={"tg_html": HTML, "bale_md": "x"}); fb.send_text("@other", "مدیر")     # چت مدیر به تلگرام نمی‌رود
drain(l)
assert len(b.calls) == 1 and b.calls[0]["body"].endswith(TGSIG) and BAR in b.calls[0]["body"] and balanced(b.calls[0]["body"])
assert b.calls[0]["body"].count(TGSIG) == 1 and "@Bale_Dr" not in b.calls[0]["body"]
# ارسال زمان‌بندی‌شده (دایجست) + kind
fb.send_text("@main", dg, kind="analysis"); drain(l)
assert b.calls[1]["body"].startswith("🗞 مرور خبرهای مهم") and BAR in b.calls[1]["body"]
# FanoutBale بدون kind: submit_text دقیقاً مثل قبل صدا زده می‌شود (lane ساختگی قدیمی)
class OldLane:
    counters = collections.Counter()
    def __init__(self): self.calls = []
    def submit_text(self, *a, **kw): self.calls.append((a, kw))
    def submit_media(self, *a, **kw): self.calls.append((a, kw))
ol = OldLane(); fo = tg.FanoutBale(Real(), ol, "@main"); fo.send_text("@main", "t"); assert ol.calls == [(("t",), {})]
fo.send_text("@main", "t2", kind="system"); assert ol.calls[1] == (("t2",), {"qkind": "system"})

# ---------------------------------------------------------------- ۱۰) خطای موتور = ارسال عادی؛ QUOTE_MODE مشترک با بله
orig = quote.from_settings
quote.from_settings = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    b = Bot(); l = lane(b); l.submit_text(PLAIN, HTML); drain(l)
    assert b.calls[0]["body"] == HTML and l.counters["quote_errors"] >= 1
finally:
    quote.from_settings = orig
class Boom(quote.Quote):
    def apply(self, *a, **k): raise ValueError("x")
b = Bot(); l = lane(b); l._quote = lambda: Boom(); l.submit_text(PLAIN, HTML); drain(l)
assert b.calls[0]["body"] == HTML and l.counters["quote_errors"] == 1               # استثنا در classify/apply: پیام خام می‌رود
for mode in ("off", "bar", "md"):
    cfg(QUOTE_MODE=mode)
    assert (quote.from_settings(settings) is None) == (mode == "off")
    assert (BaleClient._quote() is None) == (mode == "off") and (lane()._quote() is None) == (mode == "off")
assert valid_message_id(tg.valid_message_id("12")) == 12

for k, v in _S.items():
    setattr(settings, k, v)
print("OK test_tg_quote")
