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
    def __init__(self): self.answers, self.edits, self.sent, self.copies, self.copy_err, self.me_val = [], [], [], [], None, {"username": "TestBot"}
    def answer(self, cid, text=None, alert=False, url=None): self.answers.append((cid, text, alert) if url is None else (cid, text, alert, url))
    def edit_markup(self, chat, mid, markup): self.edits.append((chat, mid, markup))
    def send(self, chat, text, markup=None): self.sent.append((chat, text))
    def copy(self, chat, from_chat, mid):
        if self.copy_err: raise self.copy_err
        self.copies.append((chat, from_chat, mid))
    def me(self):
        if isinstance(self.me_val, Exception): raise self.me_val
        return self.me_val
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
S = NS(TG_BTN_BALE=True, TG_BTN_SHARE=True, TG_REACTIONS=True, BALE_DESTINATION="@maklpo", TG_BTN_BALE_URL="", TG_BTN_BALE_TEXT="B", TG_SHARE_URL="", TG_SHARE_TEXT="", TG_BTN_SHARE_TEXT="S", TG_BTN_STATS=False, TG_BTN_SAVE=False, TG_BTN_FLAG=False, TG_REACT_BY_TOPIC=True, TG_FLAG_THRESHOLD=3)
b = R.from_env(mkstate(), S, "@tgchan"); assert b.bale_url == "https://ble.ir/maklpo" and b.share_url.startswith("https://t.me/share/url") and b.react is False
S2 = NS(**{**S.__dict__, "TG_BTN_BALE_URL": "https://ble.ir/other"}); assert R.from_env(mkstate(), S2, "@tgchan").bale_url == "https://ble.ir/other"
S3 = NS(**{**S.__dict__, "BALE_DESTINATION": "-1005"}); assert R.from_env(mkstate(), S3, "-100").bale_url == "" and R.from_env(mkstate(), S3, "-100").share_url == ""   # شناسه‌ی عددی: لینکی حدس نمی‌زنیم
assert R.from_env(mkstate(), NS(**{**S.__dict__, "TG_BTN_BALE": False, "TG_BTN_SHARE": False, "TG_REACTIONS": False}), "@c") is None

# =====================  نسخه‌ی ۲: موضوع‌محور، آمار، ذخیره، گزارش  =====================
import poll, presentation as P2, digest as _dg
# ---- مجموعه‌های موضوعی با کلیدهای معتبر؛ هر موضوعِ ماژول ظاهر یک مجموعه دارد ----
assert set(R.SETS) == set(P2.TOPICS) | {""} and all(len(v) == 3 and set(v) <= R.KIND_KEYS for v in R.SETS.values())
assert all(len((R.PREFIX + k).encode()) <= 64 for k in list(R.KIND_KEYS) + list(R.ACTIONS))
bt = R.Buttons(mkstate(), react=True, stats=True, save=True, flag=True, bale_url="https://ble.ir/x", share_url="https://t.me/share/url?url=u")
txt = lambda mk: [[b["text"] for b in row] for row in mk["inline_keyboard"]]
assert txt(bt.markup(topic="accident")) == [["🙏", "😢", "😡"], ["📊 آمار", "🔖 ذخیره", "🚩 گزارش"], ["📲 ما را در بله دنبال کنید", "↗️ اشتراک‌گذاری"]]
assert txt(bt.markup(topic="economy"))[0] == ["📈", "📉", "🤔"] and txt(bt.markup(topic="bogus"))[0] == ["👍", "🔥", "😢"] and txt(bt.markup())[0] == ["👍", "🔥", "😢"]
assert txt(bt.markup({"rise": 3, "fall": 1}, topic="economy"))[:2] == [["📈 3", "📉 1", "🤔"], ["📊 4", "🔖 ذخیره", "🚩 گزارش"]]       # دکمه‌ی آمار مجموع را نشان می‌دهد
bt.by_topic = False; assert txt(bt.markup(topic="accident"))[0] == ["👍", "🔥", "😢"]; bt.by_topic = True
bt.react = False; assert txt(bt.markup(topic="accident")) == [["📲 ما را در بله دنبال کنید", "↗️ اشتراک‌گذاری"]]                       # بدون پنل: فقط لینک؛ ابزارها (callback) نه
bt2 = R.Buttons(mkstate(), react=True, stats=False, save=True, flag=False); assert txt(bt2.markup()) == [["👍", "🔥", "😢"], ["🔖 ذخیره"]]

# ---- بازیابی چیدمان از کیبورد خودِ پست ----
mk = R.Buttons(mkstate(), react=True, stats=True).markup({"pray": 2}, topic="accident")
assert R.kinds_from(mk) == ("pray", "sad", "angry") and R.kinds_from(None) is None and R.kinds_from({"inline_keyboard": []}) is None
assert R.kinds_from({"inline_keyboard": [[{"text": "x", "url": "u"}]]}) is None and R.kinds_from({"inline_keyboard": [[{"callback_data": "rx:zzz"}, {"callback_data": "rx:up"}]]}) is None
assert R.post_link({"username": "chan"}, 5) == "https://t.me/chan/5" and R.post_link({"id": -1001234567890}, 5) == "https://t.me/c/1234567890/5" and R.post_link({"id": -55}, 5) == "" and R.post_link(None, 5) == ""

# ---- Panel با همه‌ی ابزارها ----
def cq2(uid, data, mid=9, markup=None, bot_=False, chat_extra=None):
    c = CQ(uid, data, mid, bot_); c["message"]["reply_markup"] = markup; c["message"]["chat"].update(chat_extra or {"username": "chan"}); return c
def mkp(**kw):
    p = mkpanel(); p.reactions = R.Buttons(p.state, react=True, stats=True, save=True, flag=True, edit_gap=0.01, **kw); return p
ACC = R.Buttons(mkstate(), react=True, stats=True).markup(topic="accident")          # پستی که با مجموعه‌ی حوادث رفته
p = mkp()
run(p.on_callback(cq2(1, "rx:pray", markup=ACC)))                                    # واکنش با چیدمان موضوعی
assert p.bot.answers[-1][1] == "🙏 ثبت شد" and p.reactions.pending[(-100, 9)] == ("pray", "sad", "angry")
run(p.on_callback(cq2(2, "rx:pray", markup=ACC))); run(p.on_callback(cq2(3, "rx:angry", markup=ACC)))
run(p.on_callback(cq2(4, "rx:stats", markup=ACC)))                                    # پاپ‌آپ آمار
a = p.bot.answers[-1]; assert a[2] is True and a[1] == "📊 واکنش‌ها · ۳ نفر\n🙏 ۲ (۶۷٪) · 😡 ۱ (۳۳٪)", a
assert len(a[1]) <= 190
run(p.on_callback(cq2(4, "rx:stats", mid=77, markup=ACC))); assert "هنوز کسی واکنش نشان نداده" in p.bot.answers[-1][1] and p.bot.answers[-1][2] is True
# ---- ذخیره: موفق ----
run(p.on_callback(cq2(5, "rx:save", markup=ACC))); assert p.bot.copies == [(5, -100, 9)] and p.bot.answers[-1] == ("q5", "🔖 در گفت‌وگوی شما با ربات ذخیره شد", False) and p.reactions.counters["saves"] == 1
# ---- ذخیره: کاربر ربات را Start نکرده ⇒ هدایت به Start ----
p.bot.copy_err = TgError("Forbidden", status=403)
run(p.on_callback(cq2(6, "rx:save", markup=ACC))); a = p.bot.answers[-1]
assert a[1].startswith("برای ذخیره") and a[3] == "https://t.me/TestBot?start=save" and p.reactions.counters["save_prompts"] == 1
p.bot.me_val = TgError("down", status=502); p.reactions._username = None             # getMe خراب: بدون لینک، ولی خطا نمی‌دهد و دوباره امتحان می‌کند
run(p.on_callback(cq2(7, "rx:save", markup=ACC))); assert len(p.bot.answers[-1]) == 3 and p.reactions._username is None
p.bot.copy_err = TgError("Too Many", status=429, retry_after=5)
run(p.on_callback(cq2(8, "rx:save", markup=ACC))); assert p.bot.answers[-1][1].startswith("ذخیره نشد") and p.reactions.counters["save_errors"] == 1
# ---- گزارش: آستانه‌ی ۳، هشدار فقط یک‌بار، بدون نمایش عمومی ----
p = mkp()
p.reactions.flag_threshold = 3; p.admins = {42, 43}
for u in (11, 12): run(p.on_callback(cq2(u, "rx:flag", markup=ACC))); assert p.bot.answers[-1][1] == "🚩 گزارش شما ثبت شد؛ ممنون" and p.bot.sent == []
run(p.on_callback(cq2(11, "rx:flag", markup=ACC))); assert p.bot.answers[-1][1].startswith("قبلاً گزارش") and p.reactions.counters["flags"] == 2   # تکراری شمرده نمی‌شود
run(p.on_callback(cq2(13, "rx:flag", markup=ACC)))
assert sorted(c for c, _ in p.bot.sent) == [42, 43] and all("https://t.me/chan/9" in t and "3 خواننده" in t for _, t in p.bot.sent) and p.reactions.counters["flag_alerts"] == 1
run(p.on_callback(cq2(14, "rx:flag", markup=ACC))); assert len(p.bot.sent) == 2                                                     # هشدار دوم نه
mk_now = str(p.reactions.markup({"up": 1}))
assert "🚩 گزارش" in mk_now and not any(f"🚩 {n}" in mk_now for n in range(1, 99))      # دکمه‌ی گزارش هرگز عدد نشان نمی‌دهد
assert all(len(h) == 8 for h in p.reactions.store["-100:9"]["f"]) and "11" not in p.reactions.store["-100:9"]["f"]                 # شناسه‌ی کاربر ذخیره نمی‌شود
# ابزار خاموش = نادیده؛ کاربر بات = نادیده
p = mkpanel(); p.reactions = R.Buttons(p.state, react=True)                                                                           # ابزارها خاموش
for d in ("rx:stats", "rx:save", "rx:flag"): run(p.on_callback(cq2(1, d, markup=ACC)))
assert p.reactions.counters["ignored"] == 3 and p.bot.copies == [] and p.bot.sent == []
p = mkp(); run(p.on_callback(cq2(9, "rx:flag", markup=ACC, bot_=True))); assert p.reactions.counters["ignored"] == 1 and p.bot.sent == []

# ---- ویرایش با چیدمان موضوعی و دکمه‌ی آمار ----
async def flow2():
    p = mkp()
    for u in range(3): await p.on_callback(cq2(30 + u, "rx:pray", markup=ACC))
    t = asyncio.create_task(p.reactions.run(p)); await asyncio.sleep(0.3); p.reactions.stop(); t.cancel()
    return p.bot.edits
ed = run(flow2()); assert len(ed) == 1 and txt(ed[0][2])[:2] == [["🙏 3", "😢", "😡"], ["📊 3", "🔖 ذخیره", "🚩 گزارش"]]

# ---- /start برای کاربر عادی؛ مدیر منوی پنل را می‌بیند؛ خاموش = مثل قبل ----
def msgp(p, uid, text="/start"): run(p.on_message({"chat": {"type": "private", "id": uid}, "from": {"id": uid}, "text": text}))
p = mkp(); msgp(p, 777); assert p.bot.sent and p.bot.sent[0][0] == 777 and "🔖" in p.bot.sent[0][1]
p2 = mkp(); p2.admins = {777}; p2.groups = None
try: msgp(p2, 777)
except Exception: pass
assert not any("🔖" in t for _, t in p2.bot.sent)                                                                                      # مدیر پیام کاربر عادی را نمی‌گیرد
p3 = mkpanel(); msgp(p3, 777); assert p3.bot.sent == [] and p3.counters["unauthorized"] == 1                                           # reactions خاموش: سکوت مثل قبل

# ---- عبور موضوع از poll تا صف تلگرام ----
saved = {k: getattr(settings, k) for k in ("TG_REACTIONS", "TG_REACT_BY_TOPIC", "SIGNATURE")}
class Real:
    def __init__(self): self.calls = []
    def send_text(self, c, t, **kw): self.calls.append(("t", kw)); return {}
    def send_media(self, c, p, cap, k, **kw): self.calls.append(("m", kw)); return {}
l = TelegramLane(FakeBot(), "@c", mkstate()); fb = FanoutBale(Real(), l, "@main")
fb.send_text("@main", "پیام", tg_topic="sports"); assert fb.real.calls == [("t", {})] and l._dq[-1]["topic"] == "sports"          # tg_topic به بله نمی‌رسد
fb.send_text("@main", "پیام دو"); assert l._dq[-1]["topic"] == ""
fb.send_text("@other", "ادمین", tg_topic="sports"); assert len(l._dq) == 2                                                          # مقصد غیر اصلی وارد صف نمی‌شود
bt3 = R.Buttons(mkstate(), react=True); l.buttons = bt3; l._dq.clear()
fb.send_text("@main", "ورزش", tg_topic="sports"); item = l._dq[-1]; l._send(item)
assert l.bot.calls[-1][2]["markup"]["inline_keyboard"][0][0]["callback_data"] == "rx:clap"                                          # 👏 برای ورزش
fb.send_text("@main", "حادثه", tg_topic="accident"); l._send(l._dq[-1]); assert l.bot.calls[-1][2]["markup"]["inline_keyboard"][0][0]["callback_data"] == "rx:pray"
settings.TG_REACTIONS = True; settings.TG_REACT_BY_TOPIC = True
D = {"imp": 4, "fu": "", "of": 0, "topic": "economy", "sum": ""}
assert poll._tg_kw(fb, D) == {"tg_topic": "economy"} and poll._tg_kw(fb, {**D, "topic": ""}) == {} and poll._tg_kw(fb, None) == {}
assert poll._tg_kw(Real(), D) == {}                                                                                                  # کلاینت ساده‌ی بله: kwarg ناشناخته نمی‌رود
settings.TG_REACT_BY_TOPIC = False; assert poll._tg_kw(fb, D) == {}
settings.TG_REACT_BY_TOPIC = True; settings.TG_REACTIONS = False; assert poll._tg_kw(fb, D) == {}
settings.SIGNATURE = ""
settings.TG_REACTIONS = True
async def fwd(deco):
    rb = Real(); lane2 = TelegramLane(FakeBot(), "@c", mkstate()); f2 = FanoutBale(rb, lane2, str(settings.BALE_DESTINATION))
    await poll.forward(f2, type("M", (), {"media": None, "file": None})(), "متن", tempfile.mkdtemp(), text_only=True, deco=deco)
    return rb.calls, list(lane2._dq)
calls, dq = run(fwd(D)); assert len(calls) == 1 and "tg_topic" not in calls[0][1] and dq[0]["topic"] == "economy"                # endtoend: forward → Fanout → صف؛ tg_topic هرگز به بله نمی‌رسد (RICH_MODE روشن هم باشد، kwarg «rich» اجازه دارد)
for k, v in saved.items(): setattr(settings, k, v)

# ---- from_env: پرچم‌های جدید ----
S = NS(TG_BTN_BALE=False, TG_BTN_SHARE=False, TG_REACTIONS=True, BALE_DESTINATION="@m", TG_BTN_BALE_URL="", TG_BTN_BALE_TEXT="B", TG_SHARE_URL="", TG_SHARE_TEXT="", TG_BTN_SHARE_TEXT="S",
       TG_BTN_STATS=True, TG_BTN_SAVE=False, TG_BTN_FLAG=True, TG_REACT_BY_TOPIC=False, TG_FLAG_THRESHOLD=5)
b = R.from_env(mkstate(), S, "@c"); assert (b.stats, b.save, b.flag, b.by_topic, b.flag_threshold, b.react) == (True, False, True, False, 5, False)
assert b.status()["tools"] == ["stats", "flag"] and b.status()["by_topic"] is False
print("BUTTONS OK")

# ---- هم‌زیستی با Rich Render: HTML + دکمه هم‌زمان؛ رد شدن هر کدام = پست گم نمی‌شود ----
class HtmlBot:
    def __init__(self, reject_html=False, reject_markup=False): self.calls, self.rh, self.rm = [], reject_html, reject_markup
    def send_text(self, chat, text, **kw):
        if (self.rh and kw.get("parse_mode")) or (self.rm and kw.get("markup")): raise TgError("x", status=400, kind="other")
        self.calls.append((text, kw)); return {"message_id": 1}
bt4 = R.Buttons(mkstate(), bale_url="https://ble.ir/x")
hit = lambda: {"type": "text", "text": "ساده", "html": "<b>غنی</b>", "topic": "sports"}
l = lane(HtmlBot(), bt4); assert l._send(hit()) is None and l.bot.calls[0][0] == "<b>غنی</b>" and l.bot.calls[0][1]["parse_mode"] == "HTML" and l.bot.calls[0][1]["markup"]   # هر دو با هم
l = lane(HtmlBot(reject_html=True), bt4); assert l._send(hit()) is None and l.bot.calls[0][0] == "ساده" and l.bot.calls[0][1].get("markup") and l.counters["html_rejected"] == 1   # HTML افتاد، دکمه ماند
l = lane(HtmlBot(reject_markup=True), bt4); assert l._send(hit()) is None and l.counters["markup_rejected"] == 1 and l.bot.calls[0][0] == "ساده" and "markup" not in l.bot.calls[0][1]   # دکمه رد شد: متن ساده بدون دکمه می‌رود
l = lane(HtmlBot(reject_html=True, reject_markup=True), bt4); assert l._send(hit()) is None and l.bot.calls == [("ساده", {})]                                           # هر دو رد شد: باز هم می‌رسد
print("BUTTONS+RICH OK")
