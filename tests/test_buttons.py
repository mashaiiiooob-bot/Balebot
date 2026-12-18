"""دکمه‌های زیر پست در تلگرام: لینک + واکنش شمارنده‌دار (reactions.py) و اتصال به TelegramLane / Panel / State."""
import asyncio, json, os, sys, tempfile, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import reactions as R, settings, tg_panel
from telegram_out import TelegramBot, TelegramLane, TgError, FanoutBale
from state import State

def mkstate(p=None): return State(p or os.path.join(tempfile.mkdtemp(), "state.json"))
run = asyncio.run

# ---- لینک‌ها ----
assert R.bale_link("@maklpo") == "https://ble.ir/maklpo" and R.bale_link("-100123") == "" and R.bale_link("@") == "" and R.bale_link("") == ""
assert R.share_link("@my_chan") == "https://t.me/share/url?url=https%3A%2F%2Ft.me%2Fmy_chan" and R.share_link("-1001") == ""
assert R.share_link("@c", "سلام").endswith("&text=%D8%B3%D9%84%D8%A7%D9%85")

# ---- صفحه‌کلید ----
st = mkstate()
b = R.Buttons(st, bale_url="https://ble.ir/x", share_url="https://t.me/share/url?url=u", react=False)
assert b.markup() == {"inline_keyboard": [[{"text": "📲 ما را در بله دنبال کنید", "url": "https://ble.ir/x"}, {"text": "↗️ اشتراک‌گذاری", "url": "https://t.me/share/url?url=u"}]]}
b.react = True
mk = b.markup(); assert len(mk["inline_keyboard"]) == 2 and [x["text"] for x in mk["inline_keyboard"][0]] == ["👍", "🔥", "😢"]
assert all(len(x["callback_data"].encode()) <= 64 for x in mk["inline_keyboard"][0])
assert [x["text"] for x in b.markup({"up": 12, "sad": 1})["inline_keyboard"][0]] == ["👍 12", "🔥", "😢 1"]
assert R.Buttons(st, react=False).markup() is None                     # هیچ دکمه‌ای = None

# ---- رأی: ثبت، برداشتن، تغییر، چندکاربر ----
b = R.Buttons(mkstate(), react=True, secret="s")
assert b.vote(-100, 7, 1, "up", 1000) == ({"up": 1}, "on")
assert b.vote(-100, 7, 1, "up", 1001) == ({}, "off")                       # ضربه‌ی دوباره = برداشتن
assert b.vote(-100, 7, 1, "up", 1002)[0] == {"up": 1}
assert b.vote(-100, 7, 1, "fire", 1003) == ({"fire": 1}, "on")             # تغییر: 👍 کم، 🔥 زیاد (نه هر دو)
assert b.vote(-100, 7, 2, "fire", 1004)[0] == {"fire": 2}
assert b.vote(-100, 8, 1, "fire", 1005)[0] == {"fire": 1}                  # پستِ دیگر جدا شمرده می‌شود
rec = b.store["-100:7"]; assert set(rec["v"].values()) == {"fire"} and all(len(h) == 8 for h in rec["v"]) and "1" not in rec["v"]   # شناسه‌ی کاربر ذخیره نمی‌شود
assert b._vh("k", 1) != b._vh("k", 2) and b._vh("k", 1) == b._vh("k", 1) and R.Buttons(mkstate(), secret="other")._vh("k", 1) != b._vh("k", 1)
# سقف تعداد پست: قدیمی‌ترین‌ها حذف
b = R.Buttons(mkstate(), react=True, cap=3)
for i in range(6): b.vote(-1, i, 9, "up", 100 + i)
assert sorted(b.store) == ["-1:3", "-1:4", "-1:5"]
# سقف رأی‌دهنده‌ی ردیابی‌شده: شمارش ادامه دارد ولی state بزرگ نمی‌شود
b = R.Buttons(mkstate(), react=True, max_voters=2)
for u in range(5): b.vote(-1, 1, u, "up", 1)
assert b.store["-1:1"]["c"] == {"up": 5} and len(b.store["-1:1"]["v"]) == 2

# ---- پایداری در state (فقط عدد/هش) و ورودی خراب نادیده گرفته می‌شود ----
path = os.path.join(tempfile.mkdtemp(), "state.json")
s1 = mkstate(path); b1 = R.Buttons(s1, react=True, secret="s"); b1.vote(-100, 7, 1, "up", 1000); s1.save()
s2 = mkstate(path); assert s2.data["reactions"]["-100:7"]["c"] == {"up": 1}
raw = json.loads(open(path, encoding="utf8").read()); raw["reactions"]["bad"] = "x"; raw["reactions"]["bad2"] = {"c": 5}
open(path, "w", encoding="utf8").write(json.dumps(raw)); s3 = mkstate(path); assert list(s3.data["reactions"]) == ["-100:7"]

# ---- TelegramBot: reply_markup به‌صورت JSON؛ روی آخرین تکه؛ کپشن بلند ----
class Sess:
    def __init__(self): self.calls = []
    def post(self, url, data=None, files=None, timeout=0):
        self.calls.append((url.rsplit("/", 1)[1], dict(data or {})))
        return NS(json=lambda: {"ok": True, "result": {"message_id": 1}}, status_code=200)
MK = {"inline_keyboard": [[{"text": "a", "callback_data": "rx:up"}]]}
bot = TelegramBot("T", session=Sess()); bot.send_text("@c", "سلام", markup=MK)
assert json.loads(bot.session.calls[0][1]["reply_markup"]) == MK
bot = TelegramBot("T", session=Sess()); bot.send_text("@c", "سلام")
assert "reply_markup" not in bot.session.calls[0][1]                                    # بدون markup = مثل قبل
bot = TelegramBot("T", session=Sess()); bot.send_text("@c", ("خط\n" * 2500), markup=MK)
cs = bot.session.calls; assert len(cs) >= 2 and all("reply_markup" not in c[1] for c in cs[:-1]) and "reply_markup" in cs[-1][1]
f = os.path.join(tempfile.mkdtemp(), "p.jpg"); open(f, "wb").write(b"x")
bot = TelegramBot("T", session=Sess()); bot.send_media("@c", f, "کپشن", "photo", markup=MK); assert "reply_markup" in bot.session.calls[0][1]
bot = TelegramBot("T", session=Sess()); bot.send_media("@c", f, "ک" * 1100, "photo", markup=MK)
assert [c[0] for c in bot.session.calls] == ["sendPhoto", "sendMessage"] and "reply_markup" not in bot.session.calls[0][1] and "reply_markup" in bot.session.calls[1][1]
bot = TelegramBot("T", session=Sess()); bot.edit_markup("@c", 5, MK); assert bot.session.calls[0][0] == "editMessageReplyMarkup"

# ---- TelegramLane: دکمه‌ها فقط وقتی تنظیم شده؛ رد شدن دکمه = پست بدون دکمه می‌رود ----
class FakeBot:
    def __init__(self, reject=None): self.calls, self.reject = [], reject
    def send_text(self, chat, text, **kw):
        if kw.get("markup") and self.reject: raise self.reject
        self.calls.append(("t", text, kw)); return {"message_id": 1}
    def send_media(self, chat, path, caption, kind, **kw):
        if kw.get("markup") and self.reject: raise self.reject
        self.calls.append(("m", caption, kw)); return {"message_id": 1}
def lane(bot, buttons):
    l = TelegramLane(bot, "@c", mkstate()); l.buttons = buttons; return l
it = {"type": "text", "text": "x"}
l = lane(FakeBot(), None); assert l._send(dict(it)) is None and l.bot.calls[0][2] == {}                     # بدون دکمه: kwarg اضافه نمی‌رود
bt = R.Buttons(mkstate(), bale_url="https://ble.ir/x")
l = lane(FakeBot(), bt); assert l._send(dict(it)) is None and l.bot.calls[0][2]["markup"] == bt.markup()
l = lane(FakeBot(), R.Buttons(mkstate()))                                                                  # هیچ دکمه‌ای ساخته نمی‌شود
assert l._send(dict(it)) is None and l.bot.calls[0][2] == {}
bad = TgError("x", status=400, kind="other")
l = lane(FakeBot(reject=bad), bt); assert l._send(dict(it)) is None and l.bot.calls[0][2] == {} and l.counters["markup_rejected"] == 1   # پست بدون دکمه رفت
for _ in range(3): l._send(dict(it))
assert l._markup_bad == 3 and l._markup() is None                                                         # سه بار رد = دکمه‌ها خاموش (دیگر تلاش اضافه نمی‌شود)
n = l.counters["markup_rejected"]; l._send(dict(it)); assert l.counters["markup_rejected"] == n
chat_err = TgError("x", status=400, kind="chat"); l = lane(FakeBot(reject=chat_err), bt)
e = l._send(dict(it)); assert e is chat_err and l.counters["markup_rejected"] == 0                          # خطای مقصد ربطی به دکمه ندارد
net = TgError("x", status=None); l = lane(FakeBot(reject=net), bt); assert l._send(dict(it)) is net and l.bot.calls == []   # خطای شبکه: تلاش مجدد معمولِ صف، نه بدون دکمه
l = lane(FakeBot(), bt); assert l._send({"type": "media", "path": "p", "caption": "c", "kind": "photo"}) is None and l.bot.calls[0][2]["markup"] == bt.markup()
l = lane(FakeBot(), bt); fo = FanoutBale(NS(send_text=lambda c, t, **k: 1), l, "@main"); fo.send_text("@main", "پیام"); assert len(l._dq) == 1   # مسیر Fanout بدون تغییر

# ---- Panel: callback واکنش بدون بررسی ادمین؛ بقیه‌ی callbackها همچنان فقط ادمین ----
class PBot:
    def __init__(self): self.answers, self.edits = [], []
    def answer(self, cid, text=None, alert=False): self.answers.append((cid, text, alert))
    def edit_markup(self, chat, mid, markup): self.edits.append((chat, mid, markup))
    def edit(self, *a, **k): raise AssertionError("پنل نباید لمس شود")
def mkpanel():
    p = tg_panel.Panel.__new__(tg_panel.Panel)
    p.bot, p.admins, p.state, p.counters, p.groups, p.reactions = PBot(), {42}, mkstate(), __import__("collections").Counter(), None, None
    return p
CQ = lambda uid, data, mid=9, bot_=False: {"id": f"q{uid}", "from": {"id": uid, "is_bot": bot_}, "data": data, "message": {"message_id": mid, "chat": {"id": -100}}}
p = mkpanel(); p.reactions = R.Buttons(p.state, react=True, edit_gap=0.01)
run(p.on_callback(CQ(1000, "rx:up")))                                                                          # کاربر عادی (ادمین نیست)
assert p.bot.answers == [("q1000", "👍 ثبت شد", False)] and p.reactions.store["-100:9"]["c"] == {"up": 1} and list(p.reactions.pending) == [(-100, 9)]
run(p.on_callback(CQ(1000, "rx:up"))); assert p.bot.answers[-1][1] == "واکنش شما برداشته شد" and p.reactions.store["-100:9"]["c"] == {}
run(p.on_callback(CQ(1001, "rx:zzz"))); assert p.bot.answers[-1][1] is None and p.reactions.counters["ignored"] == 1   # نوع نامعتبر نادیده
run(p.on_callback(CQ(1002, "rx:up", bot_=True))); assert p.reactions.counters["ignored"] == 2                        # بات‌ها نادیده
p2 = mkpanel(); run(p2.on_callback(CQ(1000, "rx:up")))                                                         # واکنش خاموش: مسیر قدیمی = «دسترسی ندارید»
assert p2.bot.answers == [("q1000", "دسترسی ندارید.", True)] and p2.counters["unauthorized"] == 1

# ---- حلقه‌ی ویرایش: ادغام چند ضربه + خطاها ----
async def flow():
    p = mkpanel(); bt = p.reactions = R.Buttons(p.state, react=True, edit_gap=0.01)
    for u in range(5): await p.on_callback(CQ(2000 + u, "rx:fire"))
    await p.on_callback(CQ(3000, "rx:up", mid=10))
    assert len(bt.pending) == 2                                                                                # پنج ضربه روی یک پست = یک آیتم
    t = asyncio.create_task(bt.run(p)); await asyncio.sleep(0.2); bt.stop(); await asyncio.sleep(1.2); t.cancel()
    assert len(p.bot.edits) == 2 and bt.counters["edits"] == 2 and not bt.pending
    e = {(c, m): mk for c, m, mk in p.bot.edits}
    assert [x["text"] for x in e[(-100, 9)]["inline_keyboard"][0]] == ["👍", "🔥 5", "😢"] and e[(-100, 10)]["inline_keyboard"][0][0]["text"] == "👍 1"
    # خطای ویرایش (پیام پاک شده) حلقه را نمی‌شکند؛ 429 دوباره در صف می‌رود
    p = mkpanel(); bt = p.reactions = R.Buttons(p.state, react=True, edit_gap=0.01)
    calls = []
    def edit(chat, mid, mk):
        calls.append(mid)
        if mid == 1: raise TgError("gone", status=400)
        if mid == 2 and calls.count(2) == 1: raise TgError("flood", status=429, retry_after=1)
    p.bot.edit_markup = edit
    for m in (1, 2, 3): await p.on_callback(CQ(1, "rx:up", mid=m))
    t = asyncio.create_task(bt.run(p)); await asyncio.sleep(2.5); bt.stop(); t.cancel()
    assert 3 in calls and calls.count(2) == 2 and bt.counters["edit_errors"] == 1
run(flow())

# ---- from_env: تنظیمات → دکمه ----
S = NS(TG_BTN_BALE=True, TG_BTN_SHARE=True, TG_REACTIONS=True, BALE_DESTINATION="@maklpo", TG_BTN_BALE_URL="", TG_BTN_BALE_TEXT="B", TG_SHARE_URL="", TG_SHARE_TEXT="", TG_BTN_SHARE_TEXT="S")
b = R.from_env(mkstate(), S, "@tgchan"); assert b.bale_url == "https://ble.ir/maklpo" and b.share_url.startswith("https://t.me/share/url") and b.react is False
S2 = NS(**{**S.__dict__, "TG_BTN_BALE_URL": "https://ble.ir/other"}); assert R.from_env(mkstate(), S2, "@tgchan").bale_url == "https://ble.ir/other"
S3 = NS(**{**S.__dict__, "BALE_DESTINATION": "-1005"}); assert R.from_env(mkstate(), S3, "-100").bale_url == "" and R.from_env(mkstate(), S3, "-100").share_url == ""   # شناسه‌ی عددی: لینکی حدس نمی‌زنیم
assert R.from_env(mkstate(), NS(**{**S.__dict__, "TG_BTN_BALE": False, "TG_BTN_SHARE": False, "TG_REACTIONS": False}), "@c") is None
print("BUTTONS OK")
