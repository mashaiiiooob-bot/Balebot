"""کامنت داخل خود چنل (حالت channel): ریپلای روی همان پست در چنل، بدون نیاز به گروه گفتگو."""
import asyncio, collections, os, sys, tempfile, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
for k in ("DROP_WORDS", "DROP_WORDS_EXTRA", "CHANNEL_COMMENTS", "TG_COMMENT_CHANNELS", "TG_DESTINATION", "TG_SIGNATURE", "CHANNEL_COMMENT_MODE"): os.environ.pop(k, None)
os.environ["TG_COMMENT_CHANNELS"] = "@mychan"
import ai, channel_comments as cc, groups, tg_panel
import telegram_out as T
from state import State

cc.GAP = 0
NOW = [time.time()]
REPLY = ["نظر من این است که باید منتظر تأیید منابع رسمی ماند."]
prompts, posts, ops = [], [], []
def post(url, body, headers=None, timeout=20):
    prompts.append(body["messages"][0]["content"]); return 200, {"choices": [{"message": {"content": REPLY[0]}}]}
ai._post = post

class Mem:
    def __init__(s): s.m = []
    def __call__(s, op, **k):
        ops.append(op)
        if op == "groups": return []
        if op == "add_msg": s.m.append(k)
        if op == "context": return {"recent": s.m, "mine": [], "thread": [], "summaries": [], "found": []}

class TgErr(Exception):
    def __init__(s, status): super().__init__("x"); s.status, s.retry_after = status, 0

CH, GRP, OTHER = -1001, -1002, -1005
TAIL = " و بازار واکنش نشان داد و کارشناسان تحلیل کردند"
fail_send = [False]
def bot_post(method, payload):
    if method == "getChat":
        return {"id": CH, "username": "mychan", "linked_chat_id": GRP} if payload["chat_id"] == "@mychan" else (_ for _ in ()).throw(TgErr(400))
    if fail_send[0]: raise TgErr(403)
    posts.append(dict(payload)); return {"message_id": 5000 + len(posts)}

def res(mid, ch=CH, user=None): return {"message_id": mid, "chat": {"id": ch, "title": "چنل خبر", "type": "channel", **({"username": user} if user else {})}}

async def main():
    q = ai.Groq("k"); q.model = "m"
    panel = NS(ai=NS(providers=[q]), state=State(os.path.join(tempfile.mkdtemp(), "s.json")), ask_admins={1},
               counters=collections.Counter(), last_error=None, bot=NS(_post=bot_post))
    def mk():
        g = groups.Groups(panel, Mem(), clock=lambda: NOW[0]); g.me, g.username = 99, "mybot"; g.loaded = NOW[0]
        return g
    g = mk()
    async def settle(): await asyncio.gather(*g.tasks)
    async def forward(text, origin, chat=GRP, mid=None, channel=CH):
        mid = mid or (7000 + origin)
        await g.on_message({"chat": {"id": chat, "type": "supergroup"}, "from": {"id": 777000, "first_name": "Telegram"}, "is_automatic_forward": True,
                            "sender_chat": {"id": channel, "title": "چنل خبر"}, "forward_origin": {"type": "channel", "chat": {"id": channel}, "message_id": origin},
                            "text": text, "message_id": mid, "date": int(NOW[0])})
        await settle()

    # ---- مقدار پیش‌فرض و مقدار نامعتبر = thread؛ بقیه‌ی این تست حالت channel را می‌سنجد
    assert g.cc.mode == "thread"
    os.environ["CHANNEL_COMMENT_MODE"] = "nonsense"; assert g.cc.mode == "thread"
    os.environ["CHANNEL_COMMENT_MODE"] = "channel"; assert g.cc.mode == "channel"
    await g.cc.refresh(force=True)

    # ---- ۱) پستی که خودِ ربات همین حالا منتشر کرد: کامنت داخل چنل، ریپلای روی همان پست، بدون گروه و بدون حافظه‌ی Supabase
    NOW[0] += 20; ops.clear()
    assert g.cc.published(res(77), "قیمت دلار امروز تغییر کرد" + TAIL) is True; await settle()
    assert len(posts) == 1 and posts[0]["chat_id"] == CH and posts[0]["reply_parameters"]["message_id"] == 77, posts
    assert posts[0]["text"].startswith("🤖 نظر ربات:\n") and "منابع رسمی" in posts[0]["text"]
    assert "add_msg" not in ops and "context" not in ops and not g.cc.sent == 0
    assert "CHANNEL POST from چنل خبر: قیمت دلار امروز" in prompts[-1]
    # ---- همان پست بعداً در گروه گفتگو خودکار فوروارد می‌شود: نه کامنت تکراری، و هیچ‌چیز در گروه نوشته نمی‌شود
    await forward("قیمت دلار امروز تغییر کرد" + TAIL, origin=77); assert len(posts) == 1
    assert all(p["chat_id"] != GRP for p in posts)
    # ---- ضدحلقه: کامنت خودِ ربات (پیام ۵۰۰۱ در چنل) هم به گروه فوروارد می‌شود؛ نباید کامنت بگیرد
    await forward("متنی که تلگرام در فوروارد دستکاری کرده و پیشوند ندارد" + TAIL, origin=5001); assert len(posts) == 1   # اول این: فقط محافظ شناسه مانع است شناسه‌ی کامنت خودش کافی است
    await forward(posts[0]["text"], origin=5001); assert len(posts) == 1   # بعد: پیشوند هم کافی است
    await forward("🤖 نظر ربات:\nکامنتی که شناسه‌اش را نمی‌شناسیم" + TAIL, origin=6000); assert len(posts) == 1   # پیشوند هم کافی است
    assert g.cc.published(res(5001), posts[0]["text"]) is False                                                      # از قلاب هم نه

    # ---- ۲) پست دستی ادمین: آپدیت channel_post
    NOW[0] += 20
    msg = {"chat": {"id": CH, "title": "چنل خبر", "type": "channel"}, "message_id": 88, "date": int(NOW[0]), "text": "بانک مرکزی نرخ جدید را اعلام کرد" + TAIL}
    assert await g.cc.on_channel_post(msg) is True; await settle()
    assert len(posts) == 2 and posts[1]["chat_id"] == CH and posts[1]["reply_parameters"]["message_id"] == 88
    assert "- قیمت دلار امروز تغییر کرد" in prompts[-1]                                        # پست قبلی چنل به‌عنوان زمینه
    assert await g.cc.on_channel_post(msg) is False                                              # آپدیت تکراری
    assert await g.cc.on_channel_post({**msg, "chat": {"id": OTHER}, "message_id": 89}) is False  # چنل غریبه
    assert await g.cc.on_channel_post({**msg, "message_id": 90, "date": int(NOW[0]) - 7200}) is False   # قدیمی
    assert await g.cc.on_channel_post({**msg, "message_id": 91, "text": "سلام"}) is False               # کوتاه
    assert await g.cc.on_channel_post({**msg, "message_id": 92, "text": "", "caption": "کپشن عکس خبری که دربارهٔ رویداد مهم امروز است"}) is True; await settle()
    assert len(posts) == 3 and posts[2]["reply_parameters"]["message_id"] == 92                   # کپشن هم پست حساب می‌شود

    # ---- ۳) پشتیبان: اگر channel_post نرسید، نسخه‌ی فورواردشده در گروه باعث کامنتِ داخل چنل می‌شود (نه در گروه)
    NOW[0] += 20; await forward("خبر دستی که آپدیت channel_post آن نرسید" + TAIL, origin=120)
    assert len(posts) == 4 and posts[3]["chat_id"] == CH and posts[3]["reply_parameters"]["message_id"] == 120
    assert await g.cc.on_channel_post({**msg, "message_id": 120, "text": "خبر دستی که آپدیت channel_post آن نرسید" + TAIL}) is False   # دیرتر رسید: تکراری
    await forward("چنل غریبه در گروه", origin=130, channel=OTHER); assert len(posts) == 4

    # ---- فیلترها در مسیر انتشار: اسپم، تبلیغ، کوتاه، SKIP
    n = len(posts)
    assert g.cc.published(res(140), "بازی چالش دو گزینه ای هستی؟ ⚔️ @Bale_Dr" + TAIL) is False
    assert g.cc.published(res(141), "برای عضویت به t.me/+AbCdEfGh1234 بپیوندید و جایزه بگیرید") is False
    assert g.cc.published(res(142), "سلام") is False
    REPLY[0] = "SKIP"; assert g.cc.published(res(143), "خبری که مدل ارزشی برایش نمی‌بیند" + TAIL) is True; await settle(); assert len(posts) == n
    REPLY[0] = "نظر من این است که باید منتظر تأیید منابع رسمی ماند."
    assert g.cc.published(None, "x" * 50) is False and g.cc.published({"message_id": 1}, "x" * 50) is False   # نتیجه‌ی ناقص (FakeBot) بی‌خطر
    os.environ["CHANNEL_COMMENTS"] = "off"; assert g.cc.published(res(150), "وقتی خاموش است" + TAIL) is False; del os.environ["CHANNEL_COMMENTS"]

    # ---- خطای ارسال به چنل (ربات حق ارسال ندارد): بدون استثنا، شمارنده‌ی خطا، کامنتِ «ارسال‌شده» حساب نمی‌شود
    fail_send[0] = True; e, sent = panel.counters["errors"], g.cc.sent; NOW[0] += 20
    assert g.cc.published(res(160), "خبری که ارسال کامنتش ۴۰۳ می‌دهد" + TAIL) is True; await settle()
    assert panel.counters["errors"] > e and g.cc.sent == sent
    fail_send[0] = False

    # ---- حالت thread: مسیر چنل کاملاً غیرفعال؛ حالت both: هر دو
    os.environ["CHANNEL_COMMENT_MODE"] = "thread"; n = len(posts)
    assert g.cc.published(res(170), "در حالت گروه باید ساکت باشد" + TAIL) is False and await g.cc.on_channel_post({**msg, "message_id": 171}) is False
    await forward("در حالت thread فقط در گروه کامنت می‌گذارد" + TAIL, origin=172)
    assert len(posts) == n + 1 and posts[-1]["chat_id"] == GRP and posts[-1]["reply_parameters"]["message_id"] == 7172
    os.environ["CHANNEL_COMMENT_MODE"] = "both"; n = len(posts); NOW[0] += 20
    assert g.cc.published(res(180), "در حالت هر دو اول داخل چنل" + TAIL) is True; await settle()
    await forward("در حالت هر دو اول داخل چنل" + TAIL, origin=180)
    chats = [p["chat_id"] for p in posts[n:]]; assert sorted(chats) == sorted([CH, GRP]), chats          # یک‌بار در چنل، یک‌بار در گروه، بدون تکرار
    os.environ["CHANNEL_COMMENT_MODE"] = "channel"

    # ---- کانال پیش‌فرض و آدرس‌های t.me
    saved = os.environ.pop("TG_COMMENT_CHANNELS")
    assert cc.ChannelComments.refs() == ["@bale_dr"]                                          # پیش‌فرض = کانال bale_dr
    for given, want in (("https://t.me/bale_dr", ["@bale_dr"]), ("t.me/bale_dr/55", ["@bale_dr"]), ("@Bale_Dr, -1001234", ["@Bale_Dr", -1001234]),
                        ("https://t.me/+AbCd1234", []), ("t.me/joinchat/AAA", []), ("a b", [])):
        os.environ["TG_COMMENT_CHANNELS"] = given; assert cc.ChannelComments.refs() == want, (given, cc.ChannelComments.refs())
    os.environ["TG_COMMENT_CHANNELS"] = saved

    # ---- پست واقعیِ کانال: با امضای واقعیِ پروژه نباید «اسپم» حساب شود (bale_dr هم نام کانال است هم در فهرست ممنوعه‌ی بازی‌ها)
    import settings
    SIG = settings.SIGNATURE; assert "Bale_Dr" in SIG
    real = "بانک مرکزی نرخ جدید سود بانکی را برای سه‌ماهه‌ی آینده اعلام کرد و بازار واکنش نشان داد." + "\n\n" + SIG
    assert cc.spam(real) is True                                                              # فیلتر خام امضا را اسپم می‌بیند ...
    assert "bale_dr" not in g.cc.strip_own(real).lower() and "F16" not in g.cc.strip_own(real)  # ... پس باید قبل از فیلتر حذف شود
    NOW[0] += 20; n = len(posts)
    assert g.cc.published(res(400, user="mychan"), real) is True; await settle()
    assert len(posts) == n + 1 and posts[-1]["reply_parameters"]["message_id"] == 400
    assert "Bale_Dr" not in prompts[-1].split("CHANNEL POST from")[1] and "F16" not in prompts[-1].split("CHANNEL POST from")[1]   # مدل امضا را نمی‌بیند
    # امضای دلخواه تلگرام (TG_SIGNATURE) هم برداشته می‌شود
    os.environ["TG_SIGNATURE"] = "— تلگرام ما ✨"
    assert g.cc.published(res(401), "خبر مهم دیگر درباره‌ی بازار ارز و سکه که امروز منتشر شد." + "\n\n— تلگرام ما ✨") is True; await settle()
    assert "تلگرام ما" not in prompts[-1].split("CHANNEL POST from")[1]; del os.environ["TG_SIGNATURE"]
    # @نام خودِ چنل در متن (از getChat هم شناخته می‌شود) برداشته می‌شود؛ ولی پست بازیِ همان کانال همچنان رد می‌شود
    assert "mychan" in g.cc.usernames
    assert g.cc.published(res(402), "گزارش تازه‌ی کانال @mychan از بازار طلا و ارز در ساعات اخیر") is True; await settle()
    assert "@mychan" not in prompts[-1].split("CHANNEL POST from")[1]
    n = len(posts)
    game = "پایه بازی چالش دو گزینه ای هستی؟🤓\nکی پایست؟ (بروز رسانی هر۱۰ثانیه)\n\n" + SIG
    assert g.cc.published(res(403), game) is False and g.cc.published(res(404), SIG + "\n\nسلام") is False       # بازی؛ فقط امضا
    assert g.cc.published(res(405), "خبر یک تبلیغ‌دهنده‌ی دیگر @someoneelse را دنبال کنید و عضو شوید و جایزه ببرید") is False
    # ---- فقط چنل‌های تنظیم‌شده: چنل دیگرِ ربات (TG_DESTINATION متفاوت) نظر نمی‌گیرد
    assert g.cc.published(res(406, ch=OTHER, user="other"), "پست یک چنل دیگر که ربات در آن منتشر می‌کند" + TAIL) is False
    g_new = mk()                                                                              # هنوز getChat نشده (allowed نامعلوم)
    assert g_new.cc.allowed is None
    assert g_new.cc.trusted(CH, "mychan") and g_new.cc.trusted(555, "MyChan") and not g_new.cc.trusted(OTHER, "other") and not g_new.cc.trusted(OTHER, "")
    assert len(posts) == n

    # ---- قلاب واقعیِ TelegramLane: بعد از ارسال موفق نظر می‌گذارد؛ خطای قلاب صف انتشار را نمی‌شکند
    class Bot:
        def __init__(s): s.calls = []
        def send_text(s, chat, text): s.calls.append(text); return res(300 + len(s.calls), CH)
        def send_media(s, chat, path, caption, kind): s.calls.append(caption); return res(300 + len(s.calls), CH)
    async def drain(lane):
        async def fake_sleep(t): await asyncio.sleep(0)
        lane._sleep = fake_sleep; lane._stop = False
        task = asyncio.create_task(lane.run())
        for _ in range(200):
            await asyncio.sleep(0.005)
            if not lane._dq: break
        await asyncio.sleep(0.05); lane.stop(); await asyncio.wait_for(task, 5)
    st = State(os.path.join(tempfile.mkdtemp(), "t.json")); bot = Bot()
    lane = T.TelegramLane(bot, "@mychan", st, clock=lambda: 1_000_000.0, min_interval=0)
    lane.on_published = g.cc.published; n = len(posts)
    assert lane.submit_text("خبر جدید لاین: بانک مرکزی تصمیم تازه‌ای گرفت" + TAIL)
    await drain(lane); await settle()
    assert lane.counters["sent"] == 1 and len(posts) == n + 1 and posts[-1]["chat_id"] == CH and posts[-1]["reply_parameters"]["message_id"] == 301, posts[-1]
    def boom(res_, text): raise RuntimeError("hook")
    lane.on_published = boom; assert lane.submit_text("خبر دوم لاین که قلابش خطا می‌دهد" + TAIL)
    await drain(lane); assert lane.counters["sent"] == 2 and lane.counters["hook_errors"] == 1
    lane.on_published = None; assert lane.submit_text("خبر سوم لاین بدون قلاب" + TAIL); await drain(lane); assert lane.counters["sent"] == 3

    # ---- اتصال پنل: allowed_updates شامل channel_post است و آپدیت channel_post به cc می‌رسد
    seen = {}
    tg_panel.PanelBot.get_updates(NS(_post=lambda m, p, timeout=0: seen.update(p) or []), 0, 25)
    assert "channel_post" in seen["allowed_updates"] and "message" in seen["allowed_updates"]
    got = []
    async def fake(msg_): got.append(msg_)
    await tg_panel.Panel.handle(NS(counters=collections.Counter(), groups=NS(cc=NS(on_channel_post=fake))), {"update_id": 1, "channel_post": {"message_id": 5}})
    assert got == [{"message_id": 5}]
    await tg_panel.Panel.handle(NS(counters=collections.Counter(), groups=None), {"update_id": 2, "channel_post": {"message_id": 6}})   # بدون دستیار گروه: بی‌خطر
    # ---- /comments در چت خصوصی ربات: فقط ادمین، وضعیت می‌دهد
    out = []
    fake_panel = NS(counters=collections.Counter(), groups=g, groups_=None, is_admin=lambda u: int((u or {}).get("id", 0)) == 1, bot=NS(send=lambda *a: out.append(a)),
                    _send=None)
    async def _send(fn, *a): return fn(*a)
    fake_panel._send = _send
    await tg_panel.Panel.on_message(fake_panel, {"chat": {"id": 1, "type": "private"}, "from": {"id": 5}, "text": "/comments"}); assert not out and fake_panel.counters["unauthorized"] == 1
    await tg_panel.Panel.on_message(fake_panel, {"chat": {"id": 1, "type": "private"}, "from": {"id": 1}, "text": "/comments"})
    assert out and "محل کامنت: داخل خود چنل" in out[0][1] and "فعال" in out[0][1] and str(CH) in out[0][1], out
    # ---- اتصال در poll.py (بدون اجرای کل ربات): قلاب انتشار فقط وقتی دستیار گروه ساخته شده به cc وصل می‌شود
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "poll.py"), encoding="utf-8").read()
    i = src.index("panel.groups = groups.build(panel)")
    assert "tg_lane.on_published = panel.groups.cc.published" in src[i:i + 900] and "if tg_lane is not None:" in src[i:i + 900]
    print("ALL CHANNEL MODE OK")

asyncio.run(main())
