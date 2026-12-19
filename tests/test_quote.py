import io, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import requests
import quote, render, settings
from bale_client import BaleClient, BaleError, valid_message_id, TEXT_LIMIT, CAPTION_LIMIT

SIG = "✍️  F16\n\n⚔️ @Bale_Dr"
BAR, RLM = "▎", "\u200f"
_S = {k: getattr(settings, k, None) for k in ("SIGNATURE", "QUOTE_MODE", "QUOTE_BAR", "QUOTE_SHORT_MAX", "QUOTE_RTL", "QUOTE_KINDS")}


def cfg(**kw):
    settings.SIGNATURE, settings.QUOTE_MODE, settings.QUOTE_BAR, settings.QUOTE_SHORT_MAX, settings.QUOTE_RTL, settings.QUOTE_KINDS = SIG, "bar", "▎", 160, True, "news,update,analysis,system"
    for k, v in kw.items():
        setattr(settings, k, v)


NEWS = ("🔴 فوری · 🏛 سیاسی\n" + render.RULE + "\n▌ وزیر خارجه از توافق جدید خبر داد و جزئیات را اعلام کرد\n\n📝 خلاصه‌ی خبر در یک جمله\n\n"
        "متن خبر خط اول که کمی بلند است.\nخط دوم خبر.\n\nپاراگراف دوم.\n\n#سیاسی ┃ 🕐 ۱۴:۳۰\n\n" + SIG)
HEAD = NEWS.split("\n\n")[0]
FOOT = "#سیاسی ┃ 🕐 ۱۴:۳۰"


def q(**kw):
    cfg(**kw)
    return quote.from_settings(settings)


def bodylines(text):
    return [l for l in text.split("\n") if l.strip()]


# ---------------------------------------------------------------- ۱) اعتبارسنجی شناسه (هرگز ساخته/حدس زده نمی‌شود)
assert valid_message_id(12) == 12 and valid_message_id("345") == 345 and valid_message_id(" 7 ") == 7
for bad in (None, "", "abc", 0, -3, "-1", True, False, 1.5 and "1.5", [], {}):
    assert valid_message_id(bad) is None, bad

# ---------------------------------------------------------------- ۲) موتور خالص: خبر مستقل
e = q()
assert e.classify(NEWS) == "news" and e.classify(NEWS, native_reply=True) == "update"
out = e.apply(NEWS, "news")
assert out != NEWS and out.startswith(HEAD + "\n\n")                         # سربرگ+تیتر دست‌نخورده و بیرون از کوت
assert "▌ وزیر خارجه از توافق جدید" in out.split("\n")[2] and not out.split("\n")[2].startswith(RLM)
assert out.endswith(FOOT + "\n\n" + SIG)                                     # پانویس و امضا بیرون از کوت
quoted = [l for l in out.split("\n") if l.startswith(RLM + BAR)]
assert len(quoted) == 6 and all(l == RLM + BAR or l.startswith(RLM + BAR + " ") for l in quoted)   # خلاصه + ۲ خط + ۲ پاراگراف و نوارِ پیوسته میانی
assert BAR + " " + BAR not in out and out.count(RLM + BAR) == 6               # بدون تو‌در‌تو
assert e.apply(out, "news") == out                                           # idempotent: دوباره نمی‌پیچد
assert e.apply(out, e.classify(out)) == out

# تیترِ خودِ متن (RICH خاموش): خط اول بیرون از کوت می‌ماند
plain = "وزیر خارجه از توافق جدید میان دو کشور خبر داد\nمتن اول خبر.\nمتن دوم خبر.\n\n" + SIG
o2 = e.apply(plain, "news")
assert o2.split("\n")[0] == "وزیر خارجه از توافق جدید میان دو کشور خبر داد" and o2.split("\n")[2].startswith(RLM + BAR + " متن اول")

# ---------------------------------------------------------------- ۳) ریپلای واقعی: کوتِ اضافه نمی‌شود؛ فالبک = کوت بصری
assert e.apply(NEWS, "update", native_reply=True) == NEWS
assert e.apply(NEWS, "news", native_reply=True) == NEWS

# ---------------------------------------------------------------- ۴) تحلیل/مرور: عنوان بیرون، بدنه داخل؛ مارک‌داون و تأکید حفظ
dg = "🗞 مرور خبرهای مهم (۶ ساعت اخیر)\n\n#سیاسی\n🔴 *مورد* یک با _تأکید_\n🟠 مورد دو\n\n" + SIG
assert e.classify(dg) == "analysis"
od = e.apply(dg, "analysis")
assert od.startswith("🗞 مرور خبرهای مهم (۶ ساعت اخیر)\n\n") and od.endswith("\n\n" + SIG)
assert "▎ 🔴 *مورد* یک با _تأکید_" in od and od.count(BAR) == 3 and e.apply(od, "analysis") == od
code = "🧠 گزارش ادمین\n\nتحلیل:\n```\nx = 1\ny = 2\n```\nپایان"
oc = e.apply(code, "analysis")
assert "\nx = 1\ny = 2\n" in oc and "```" in oc and BAR + " x" not in oc and BAR + " تحلیل:" in oc    # بلوک کد دست‌نخورده
pre = "🗞 مرور\n\n> از قبل نقل\n> قول است\n"
assert e.apply(pre, "analysis") == pre                                        # از قبل کوت‌شده = بدون پیچش مجدد

# ---------------------------------------------------------------- ۵) کوتاه/سیستمی: فقط یک نوارِ سبک
sysm = "⚠️ Balebot: Bale is unavailable (503)."
assert e.classify(sysm) == "system" and e.apply(sysm, "system") == BAR + " " + sysm
assert e.apply("✅ تست اتصال", "system") == RLM + BAR + " ✅ تست اتصال"
assert e.classify("🌍 نبض جهان\n\nنمودار") == "raw" and e.apply("🌍 نبض جهان\n\nنمودار", "raw") == "🌍 نبض جهان\n\nنمودار"   # نبضِ سنجاق‌شده بدون تغییر
assert q(QUOTE_MODE="off") is None and quote.from_settings(settings) is None
assert q(QUOTE_KINDS="news").apply(sysm, "system") == sysm                    # نوعِ خاموش = بدون تغییر
assert q(QUOTE_MODE="md").apply("a\n\nb", "system") == "> a\n>\n> b"           # حالت اختیاریِ md

# ---------------------------------------------------------------- ۶) BaleClient (لایه‌ی تحویل)
class Resp:
    def __init__(self, st=200): self.status_code, self._p = st, {"ok": True, "result": {"message_id": 9}}
    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError("x"); err.response = self; raise err
    def json(self): return self._p


class Sess:
    def __init__(self, *st): self.calls, self.st = [], list(st)
    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append((url.rsplit("/", 1)[-1], dict(data or {}), bool(files)))
        return Resp(self.st.pop(0) if self.st else 200)


def client(*st):
    c = BaleClient("T"); c.session = Sess(*st); return c


cfg(QUOTE_MODE="off")
c = client(); c.send_text("C", NEWS)
assert c.session.calls == [("sendMessage", {"chat_id": "C", "text": NEWS}, False)]      # خاموش: درخواست دقیقاً مثل قبل

cfg()
c = client(); c.send_text("C", NEWS)
m, d, _ = c.session.calls[0]
assert m == "sendMessage" and d["text"] == e.apply(NEWS, "news") and set(d) == {"chat_id", "text"}   # بدون parse_mode و پارامتر اضافه

# ریپلای واقعی با شناسه‌ی معتبر: متن بدون کوتِ اضافه
c = client(); c.send_text("C", NEWS, story={"bale": 123, "ref": "x"})
d = c.session.calls[0][1]
assert d["reply_to_message_id"] == 123 and d["text"] == NEWS
# ریپلای رد شد (پستِ قبلی پاک شده): همان پیام بدون ریپلای و با کوتِ بصری؛ ریپلای مقصرِ «غنی» حساب نمی‌شود
c = client(400, 200); c.send_text("C", NEWS, story={"bale": "123"})
assert [x[1].get("reply_to_message_id") for x in c.session.calls] == [123, None]
assert c.session.calls[1][1]["text"] == e.apply(NEWS, "news") and c._rich_bad == 0 and c._rich_ok
# شناسه‌ی نامعتبر = هرگز ریپلای نمی‌سازد
for bad in ("abc", 0, None, True, "-5", ""):
    c = client(); c.send_text("C", NEWS, story={"bale": bad, "ref": "x"})
    assert "reply_to_message_id" not in c.session.calls[0][1] and c.session.calls[0][1]["text"] == e.apply(NEWS, "news"), bad

# متن بلند چندبخشی: سربرگ فقط در تکه‌ی اول، نوار در همه‌ی تکه‌ها، پانویس/امضا فقط در آخر، هر تکه ≤ ۴۰۹۶
paras = "\n\n".join(("متن خبر شماره %d با جمله‌ای نسبتاً بلند برای آزمون. " % i) * 8 for i in range(40))
LONG = HEAD + "\n\n" + paras + "\n\n" + FOOT + "\n\n" + SIG
c = client(); c.send_text("C", LONG)
texts = [x[1]["text"] for x in c.session.calls]
assert len(texts) >= 3 and all(len(t) <= TEXT_LIMIT for t in texts)
assert sum(t.count(render.RULE) for t in texts) == 1 and render.RULE in texts[0]               # سربرگ تکرار نمی‌شود
assert sum(t.count("⚔️ @Bale_Dr") for t in texts) == 1 and texts[-1].rstrip().endswith("@Bale_Dr")
assert all("▎ ▎" not in t for t in texts)
for t in texts[1:-1]:
    assert all(l.startswith(RLM + BAR) for l in bodylines(t)), t[:80]                           # تکه‌های میانی: همه‌ی خط‌ها کوت (یکدست)
assert "".join(t for t in texts).count("متن خبر شماره 39") == 8                                  # هیچ متنی گم یا تکراری نشد

# نزدیک سقف: کوت هرگز تعداد پیام را زیاد نمی‌کند (خام جا می‌شود، کوت‌شده نه ⇒ همان خام)
lines = "\n".join("خط %d" % i for i in range(560))
NEAR = "عنوان کوتاه برای این خبر آزمایشی ما\n" + lines
assert len(NEAR) <= TEXT_LIMIT and len(e.apply(NEAR, "news")) > TEXT_LIMIT
c = client(); c.send_text("C", NEAR)
assert len(c.session.calls) == 1 and c.session.calls[0][1]["text"] == NEAR

# مارک‌داونِ غنی: bale_md هم کوت می‌شود، parse_mode و دکمه سالم
md = "*🔴 فوری* ┃ 🏛 سیاسی\n" + render.RULE + "\n*تیتر خبر برای آزمون سیستم*\n\nمتن *خبر* با تأکید\n\n#سیاسی ┃ 🕐 ۱۴:۳۰\n\n" + SIG
mk = '{"inline_keyboard": [[{"text": "x", "url": "https://ble.ir"}]]}'
c = client(); c.send_text("C", "plain " + NEWS, rich={"bale_md": md, "bale_markup": mk})
d = c.session.calls[0][1]
assert d["parse_mode"] == "Markdown" and d["reply_markup"] == mk and "▎ متن *خبر* با تأکید" in d["text"] and d["text"].startswith("*🔴 فوری*")

# ---------------------------------------------------------------- ۷) مدیا: فقط از راه کپشن/ریپلای واقعی؛ آپلود و دکمه سالم
f = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False); f.write(b"\xff\xd8\xff"); f.close()
c = client(); c.send_media("C", f.name, NEWS, "photo", rich={"bale_markup": mk})
m, d, has_file = c.session.calls[0]
assert m == "sendPhoto" and has_file and d["caption"] == e.apply(NEWS, "news") and d["reply_markup"] == mk and "text" not in d
c = client(); c.send_media("C", f.name, NEWS, "video", story={"bale": 77, "ref": "x"})
m, d, has_file = c.session.calls[0]
assert m == "sendVideo" and has_file and d["reply_to_message_id"] == 77 and d["caption"] == NEWS      # ریپلای واقعی؛ کپشن بدون کوتِ اضافه
c = client(400, 200); c.send_media("C", f.name, NEWS, "photo", story={"bale": 77})
assert c.session.calls[1][1]["caption"] == e.apply(NEWS, "news") and "reply_to_message_id" not in c.session.calls[1][1] and c.session.calls[1][2]
cap = "عنوان کوتاه برای این خبر آزمایشی ما\n" + "\n".join("خط %d" % i for i in range(150))
assert len(cap) <= CAPTION_LIMIT and len(e.apply(cap, "news")) > CAPTION_LIMIT
c = client(); c.send_media("C", f.name, cap, "photo")
assert len(c.session.calls) == 1 and c.session.calls[0][1]["caption"] == cap                   # سقف ۱۰۲۴ رد نمی‌شود؛ کپشن خام می‌رود
huge = "متن بلند " * 200
c = client(); c.send_media("C", f.name, huge + "\n\n" + SIG, "photo")
assert [x[0] for x in c.session.calls] == ["sendPhoto", "sendMessage"] and "caption" not in c.session.calls[0][1]   # منطق قبلی: مدیا بدون کپشن + متن جدا
assert c.session.calls[1][1]["text"].startswith(RLM + BAR + " متن بلند")
c = client(); c.send_media("C", f.name, "", "document")
assert c.session.calls == [("sendDocument", {"chat_id": "C"}, True)]                           # بدون کپشن: هیچ تغییری
os.unlink(f.name)

for k, v in _S.items():
    setattr(settings, k, v)
print("OK test_quote")
