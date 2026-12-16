import asyncio, collections, json, os, sys, tempfile, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
for k in ("DROP_WORDS", "DROP_WORDS_EXTRA", "CHANNEL_COMMENTS", "TG_COMMENT_CHANNELS", "TG_DESTINATION", "TG_SIGNATURE"): os.environ.pop(k, None)
os.environ["TG_COMMENT_CHANNELS"] = "@mychan"
os.environ["CHANNEL_COMMENT_MODE"] = "thread"          # این تست‌ها کامنت در گروه گفتگو را می‌سنجند (حالت channel در test_channel_mode)
import ai, channel_comments as cc, groups
from state import State

cc.GAP = 0
NOW = [time.time()]
REPLY = ["نظر من درباره‌ی این خبر این است که باید منتظر منابع رسمی ماند."]
prompts, posts, ops = [], [], []
def post(url, body, headers=None, timeout=20):
    prompts.append(body["messages"][0]["content"])
    return 200, {"choices": [{"message": {"content": REPLY[0]}}]}
ai._post = post

class Mem:
    def __init__(s): s.g, s.m = set(), []
    def __call__(s, op, **k):
        ops.append(op)
        if op == "groups": return [{"chat_id": c} for c in s.g]
        if op == "add_msg": s.m.append(k)
        if op == "context": return {"recent": s.m, "mine": [], "thread": [], "summaries": [], "found": []}

class TgErr(Exception):
    def __init__(s, status): super().__init__("x"); s.status, s.retry_after = status, 0

CH, GRP, OTHER, ENAB = -1001, -1002, -1005, -1003
TAIL = " و بازار واکنش نشان داد و کارشناسان تحلیل کردند"
chat_info = {"@mychan": {"id": CH, "linked_chat_id": GRP}}
getchat_fail, fail_refs = [False], set()
def bot_post(method, payload):
    if method == "getChat":
        if getchat_fail[0] or payload["chat_id"] in fail_refs: raise TgErr(403)
        info = chat_info.get(payload["chat_id"])
        if info is None: raise TgErr(400)
        return info
    posts.append(dict(payload)); return {"message_id": 5000 + len(posts)}

async def main():
    q = ai.Groq("k"); q.model = "m"
    panel = NS(ai=NS(providers=[q]), state=State(os.path.join(tempfile.mkdtemp(), "s.json")), ask_admins={1},
               counters=collections.Counter(), last_error=None, bot=NS(_post=bot_post))
    store = Mem()
    g = groups.Groups(panel, store, clock=lambda: NOW[0]); g.me, g.username = 99, "mybot"
    n = [100]
    async def feed(text, chat=GRP, channel=CH, age=0, mid=None, via="sender_chat", uid=777000, auto=True):
        n[0] += 1; mid = mid or n[0]
        m = {"chat": {"id": chat, "type": "supergroup"}, "from": {"id": uid, "first_name": "Telegram"}, "text": text, "message_id": mid, "date": int(NOW[0] - age)}
        if auto: m["is_automatic_forward"] = True
        if via == "sender_chat": m["sender_chat"] = {"id": channel, "title": "چنل خبر"}
        else: m["forward_origin"] = {"type": "channel", "chat": {"id": channel, "title": "چنل خبر"}, "message_id": 9}
        await g.on_message(m); await asyncio.gather(*g.tasks)
        return mid
    def count(): return len(posts)

    # ---- کشف: چنل از TG_DESTINATION، گروه گفتگوی متصل از getChat
    assert cc.ChannelComments.refs() == ["@mychan"]
    await g.cc.refresh(force=True)
    assert g.cc.allowed == {CH} and g.cc.linked == {GRP: CH}, (g.cc.allowed, g.cc.linked)
    os.environ["TG_COMMENT_CHANNELS"] = "-1001, other"; assert cc.ChannelComments.refs() == [-1001, "@other"]; os.environ["TG_COMMENT_CHANNELS"] = "@mychan"

    # ---- گروه گفتگوی متصل بدون /enable: کامنت می‌گذارد ولی چیزی ذخیره نمی‌شود و به حافظه‌ی Supabase نیاز ندارد
    NOW[0] += 20; ops.clear(); k = count()
    mid = await feed("قیمت دلار امروز تغییر کرد" + TAIL)
    assert count() == k + 1 and posts[-1]["reply_parameters"]["message_id"] == mid and posts[-1]["chat_id"] == GRP
    assert posts[-1]["text"].startswith("🤖 نظر ربات:\n") and "منابع رسمی" in posts[-1]["text"]
    assert not store.m and "add_msg" not in ops and "context" not in ops
    assert "CHANNEL POST from چنل خبر: قیمت دلار امروز" in prompts[-1] and "RECENT CHANNEL POSTS" in prompts[-1] and "- (none)" in prompts[-1]
    # ---- ضدتکرار: همان پیام دوباره (بازپخش آپدیت) کامنت دوم نمی‌گیرد
    k = count(); await feed("قیمت دلار امروز تغییر کرد" + TAIL, mid=mid); assert count() == k
    # ---- پست بعدی: پست قبلی به‌عنوان زمینه می‌آید
    await feed("بانک مرکزی نرخ جدید را اعلام کرد" + TAIL)
    assert count() == k + 1 and "- قیمت دلار امروز تغییر کرد" in prompts[-1]
    # ---- چنل غریبه در همان گروه / گروه بی‌ارتباط / پست قدیمی / متن‌های بی‌ارزش
    k = count()
    await feed("خبر یک چنل دیگر که ربطی ندارد" + TAIL, channel=OTHER); assert count() == k
    await feed("پست یک گروه بی‌ارتباط با چنل ما" + TAIL, chat=-7777); assert count() == k
    await feed("پست قدیمی که بعد از ری‌استارت رسیده" + TAIL, age=7200); assert count() == k
    await feed("سلام"); assert count() == k                                                # کوتاه
    await feed("بازی چالش دو گزینه ای هستی؟ ⚔️ @Bale_Dr" + TAIL); assert count() == k       # فیلتر اسپم/بازی
    await feed("برای عضویت در کانال ما به لینک t.me/+AbCdEfGh1234 بپیوندید و جایزه بگیرید"); assert count() == k
    REPLY[0] = "SKIP"; await feed("یک خبر معمولی که مدل ارزشی برایش نمی‌بیند" + TAIL); assert count() == k   # مدل SKIP گفت
    REPLY[0] = "skip."; await feed("یک خبر دیگر که مدل بی‌ارزش می‌داند" + TAIL); assert count() == k
    REPLY[0] = "**نظر** من:\n# تیتر\n- نکته"
    await feed("خبر با پاسخ مارک‌داون از مدل" + TAIL)
    assert posts[-1]["text"] == "🤖 نظر ربات:\nنظر من:\nتیتر\n• نکته", repr(posts[-1]["text"])
    REPLY[0] = "نظر من درباره‌ی این خبر این است که باید منتظر منابع رسمی ماند."
    # ---- متنِ پست هرگز دستور حساب نمی‌شود (/enable داخل پست چنل)
    k = count(); await feed("/enable این متن یک پست چنل است" + TAIL)
    assert count() == k + 1 and "TG_ADMIN_IDS" not in posts[-1]["text"] and not store.g
    # ---- فقط forward_origin (بدون sender_chat) هم تشخیص داده می‌شود
    k = count(); await feed("پست با ساختار جدید forward_origin" + TAIL, via="origin"); assert count() == k + 1
    # ---- خاموش‌کردن با env
    os.environ["CHANNEL_COMMENTS"] = "off"; k = count()
    await feed("وقتی خاموش است کامنت نمی‌گذارد" + TAIL); assert count() == k
    del os.environ["CHANNEL_COMMENTS"]

    # ---- گروه /enable شده: با حافظه کامنت می‌گذارد؛ فقط برای چنل‌های مجاز
    store.g.add(ENAB); g.enabled.add(ENAB)
    k = count(); await feed("خبر برای گروه فعال‌شده با حافظه" + TAIL, chat=ENAB, channel=CH)
    assert count() == k + 1 and store.m[-1]["sender"] == "ربات" and store.m[-1]["body"].startswith("🤖 نظر ربات:") and "context" in ops
    k = count(); await feed("چنل غریبه در گروه فعال‌شده" + TAIL, chat=ENAB, channel=OTHER); assert count() == k

    # ---- سقف ساعتی مشترک (۳۰۰) و فاصله‌ی ارسال
    g.hits[GRP].clear(); g.hits[GRP].extend([NOW[0]] * 300); k = count()
    await feed("بیشتر از سقف ساعتی هر گروه" + TAIL); assert count() == k
    g.hits[GRP].clear()
    sleeps = []
    real_sleep = asyncio.sleep
    async def fake_sleep(t, *a, **kw): sleeps.append(t)
    asyncio.sleep = fake_sleep; cc.GAP = 5; g.cc.next_at = 0
    try:
        NOW[0] += 20; k = count()
        await asyncio.gather(feed("خبر اول از دو خبر پشت‌سرهم" + TAIL), feed("خبر دوم از دو خبر پشت‌سرهم" + TAIL))
    finally:
        asyncio.sleep = real_sleep; cc.GAP = 0
    assert count() == k + 2 and sleeps and 4 <= sleeps[-1] <= 5, sleeps                 # کامنت دوم ~۵ ثانیه صبر می‌کند

    # ---- /comments: فقط ادمین، با وضعیت و علت‌یابی
    async def cmd(text, uid):
        n[0] += 1
        await g.on_message({"chat": {"id": GRP, "type": "supergroup"}, "from": {"id": uid, "first_name": "u"}, "text": text,
                            "message_id": n[0], "date": int(NOW[0])})
        await asyncio.gather(*g.tasks)
    k = count(); await cmd("/comments", 5); assert count() == k                          # غیرادمین: بی‌پاسخ
    await cmd("/comments", 1); t = posts[-1]["text"]
    assert "فعال" in t and "گروه گفتگوی متصل به چنل -1001" in t and "دقیقه پیش" in t and "کامنت‌های ارسال‌شده از شروع:" in t, t
    # ---- خطای getChat: نگاشت قبلی می‌ماند، خطا ثبت می‌شود، پروسه نمی‌شکند
    getchat_fail[0] = True; e = panel.counters["errors"]; await g.cc.refresh(force=True)
    assert g.cc.linked == {GRP: CH} and g.cc.error.startswith("getChat:TgErr:403") and panel.counters["errors"] > e
    await cmd("/comments", 1); assert "آخرین خطای شناسایی چنل: getChat:TgErr:403" in posts[-1]["text"]
    getchat_fail[0] = False
    # ---- چند چنل: اگر فقط یکی در getChat خطا بدهد، نگاشت قبلی آن از بین نمی‌رود و چنل دوم هم اضافه می‌شود
    chat_info["@other"] = {"id": -1008, "linked_chat_id": -1009}
    os.environ["TG_COMMENT_CHANNELS"] = "@mychan,@other"
    g3 = groups.Groups(panel, store, clock=lambda: NOW[0]); g3.me, g3.username = 99, "mybot"
    await g3.cc.refresh(force=True)
    assert g3.cc.allowed == {CH, -1008} and g3.cc.linked == {GRP: CH, -1009: -1008}
    fail_refs.add("@mychan"); await g3.cc.refresh(force=True); fail_refs.clear()
    assert g3.cc.allowed == {CH, -1008} and g3.cc.linked == {GRP: CH, -1009: -1008} and g3.cc.error.startswith("getChat:TgErr:403")
    assert g3.cc.next_check - NOW[0] == cc.REFRESH_BAD                                    # خطا = زودتر دوباره تلاش می‌کند
    os.environ["TG_COMMENT_CHANNELS"] = "@mychan"
    # ---- شروع با getChat خراب: گروه متصل (بدون /enable) کامنت نمی‌گذارد، گروه /enable شده می‌گذارد
    g2 = groups.Groups(panel, store, clock=lambda: NOW[0]); g2.me, g2.username = 99, "mybot"; g2.enabled, g2.loaded = {ENAB}, NOW[0]
    getchat_fail[0] = True; await g2.cc.refresh(force=True); getchat_fail[0] = False
    assert g2.cc.allowed is None and g2.cc.linked == {}
    g_old, g = g, g2
    k = count(); await feed("گروه متصل وقتی شناسایی نشده"+TAIL); assert count() == k
    await feed("گروه فعال‌شده وقتی شناسایی نشده"+TAIL, chat=ENAB, channel=OTHER); assert count() == k + 1
    print("ALL CHANNEL COMMENTS OK")

def test_channel_comments():
    asyncio.run(main())
