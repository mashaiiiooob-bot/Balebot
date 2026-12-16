import asyncio, collections, datetime as dt, json, os, sys, tempfile, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["CHANNEL_COMMENT_MODE"] = "thread"          # این تست‌ها کامنت در گروه گفتگو را می‌سنجند (حالت channel در test_channel_mode)
import ai, channel_comments, groups
channel_comments.GAP = 0; channel_comments.DEFAULT_CHANNEL = ""              # بدون کانال پیش‌فرض: این تست getChat نمی‌خواهد
#                                                  # فاصله‌ی ۸ثانیه‌ای بین کامنت‌ها در تست صفر
TAIL = " و بازار واکنش نشان داد و کارشناسان تحلیل کردند"        # پست‌ها باید ≥ MIN_CHARS باشند
from state import State

class Mem:
    def __init__(s): s.g, s.m, s.t = set(), [], []
    def __call__(s, op, **k):
        if op == "groups": return [{"chat_id": c} for c in s.g]
        if op == "enable": s.g.add(k["chat_id"])
        if op == "disable": s.g.discard(k["chat_id"]); s.m.clear(); s.t.clear()
        if op == "add_msg": s.m.append(k)
        if op == "context":
            rows = [x for x in s.m if x["chat_id"] == k["chat_id"]]; by = {x["message_id"]: x for x in rows}; thread, nxt = [], k.get("reply_to")
            while nxt in by and len(thread) < 12: thread.insert(0, by[nxt]); nxt = by[nxt].get("reply_to")
            return {"recent": rows, "mine": [x for x in rows if x.get("user_id") == k.get("user_id")], "thread": thread, "summaries": [], "found": []}
        if op == "add_task": s.t.append(dict(k, id=len(s.t) + 1, status="pending", attempts=0)); return {"id": len(s.t)}
        if op == "list_tasks": return [t for t in s.t if t["status"] == "pending"]
        if op == "claim_due": return [t for t in s.t if t["status"] == "pending" and dt.datetime.fromisoformat(t["due_at"]).timestamp() <= NOW[0]]
        if op == "finish_task": s.t[k["id"] - 1].update(status="done" if k["ok"] else "pending")
        if op == "cancel_task":
            t = s.t[k["id"] - 1]
            if k["is_admin"] or k["user_id"] == t["user_id"]: t["status"] = "cancelled"; return 1
            return 0

NOW = [time.time()]
REPLY = [""]
prompts, sent = [], []
def post(url, body, headers=None, timeout=20):
    prompts.append(body["messages"][0]["content"])
    return 200, {"choices": [{"message": {"content": REPLY[0]}}]}
ai._post = post

async def main():
    q = ai.Groq("k"); q.model = "m"
    panel = NS(ai=NS(providers=[q]), state=State(os.path.join(tempfile.mkdtemp(), "s.json")), ask_admins={1},
               counters=collections.Counter(), last_error=None, bot=NS(_post=lambda m, p: (sent.append(p), {"message_id": 1000 + len(sent)})[1]))
    store = Mem()
    g = groups.Groups(panel, store, clock=lambda: NOW[0]); g.me, g.username = 99, "mybot"
    n = [0]
    async def say(text, uid=2, chat=-5, age=0, reply_bot=False):
        n[0] += 1
        m = {"chat": {"id": chat, "type": "supergroup"}, "from": {"id": uid, "first_name": f"u{uid}"}, "text": text,
             "message_id": n[0], "date": int(NOW[0] - age)}
        if reply_bot: m["reply_to_message"] = {"from": {"id": 99}, "text": "قبلی"}
        await g.on_message(m)
        await asyncio.gather(*g.tasks)

    await say("راز")                                                         # غیرمدیر نمی‌تواند فعال کند
    await say("/enable"); assert "TG_ADMIN_IDS" in sent[-1]["text"] and not store.g
    assert not store.m and not store.g and not prompts
    def broken(op, **k): raise RuntimeError("groups store HTTP 401")
    g.store = broken; await say("/enable", uid=1); assert "HTTP 401" in sent[-1]["text"]; g.store = store
    await say("/enable", uid=1); assert store.g == {-5} and "فعال" in sent[-1]["text"]
    await say("قرار ما جمعه است"); assert len(store.m) == 1 and not prompts   # ذخیره بدون پاسخ
    await say("سلام", chat=-6); assert len(store.m) == 1                      # گروه فعال‌نشده ذخیره نمی‌شود

    REPLY[0] = json.dumps({"action": "answer", "reply": "جمعه <است>"})
    NOW[0] += 20; await say("@mybot قرار کی بود؟", uid=3)
    assert "قرار ما جمعه است" in prompts[-1] and sent[-1]["text"] == "جمعه &lt;است&gt;"
    k = len(prompts); await say("@mybotx سلام", uid=4); await say("/ai@otherbot x", uid=4); assert len(prompts) == k
    NOW[0] += 20; await say("ادامه بده", reply_bot=True); assert len(prompts) == k + 1
    await say("/ai دوباره"); assert len(prompts) == k + 1 and "⏳" in sent[-1]["text"]   # فاصله‌ی هر کاربر

    due = dt.datetime.fromtimestamp(NOW[0], groups.TEHRAN) + dt.timedelta(days=60)
    REPLY[0] = json.dumps({"action": "schedule", "due": f"{due:%Y-%m-%d %H:%M}", "task": "نتیجه قرار را گزارش کن", "reply": "ok"})
    NOW[0] += 20; await say("/ai دو ماه دیگر نتیجه را بده", uid=7)
    assert store.t and "ثبت شد (#1)" in sent[-1]["text"]
    await say("/cancel 1", uid=8); assert store.t[0]["status"] == "pending"
    await say("/tasks", uid=8); assert "#1" in sent[-1]["text"]
    k = len(sent); await g.run_due(); assert len(sent) == k                   # هنوز موعد نرسیده
    NOW[0] += 61 * 86400; REPLY[0] = "گزارش"
    await g.run_due(); assert store.t[0]["status"] == "done" and "گزارش" in sent[-1]["text"]
    k = len(sent); await say("/ai قدیمی", age=7200); assert len(sent) == k and store.m[-1]["body"] == "/ai قدیمی"

    REPLY[0] = json.dumps({"action": "schedule", "due": "2000-01-01 00:00", "task": "x"})
    await say("/ai دیروز", uid=9); assert len(store.t) == 1 and "متوجه نشدم" in sent[-1]["text"]
    panel.ai.providers = []; NOW[0] += 20; await say("/ai سلام", uid=9); assert "در دسترس نیست" in sent[-1]["text"]
    # ریپلای روی جواب ربات: رشته‌ی قبلی در حافظه و جواب تازه هم ریپلای
    panel.ai.providers = [q]; REPLY[0] = json.dumps({"action": "answer", "reply": "پاسخ اول"})
    NOW[0] += 20; await say("/ai رنگ من آبی است", uid=5); first = 1000 + len(sent)
    assert sent[-1]["reply_parameters"]["message_id"] == n[0]
    REPLY[0] = json.dumps({"action": "answer", "reply": "پاسخ دوم"})
    NOW[0] += 20; n[0] += 1
    await g.on_message({"chat": {"id": -5, "type": "supergroup"}, "from": {"id": 6, "first_name": "u6"}, "text": "یعنی چه؟",
                        "message_id": n[0], "date": int(NOW[0]), "reply_to_message": {"message_id": first, "from": {"id": 99}, "text": "پاسخ اول"}})
    await asyncio.gather(*g.tasks)
    chain = prompts[-1].split("reply chain you are continuing")[1]
    assert "رنگ من آبی است" in chain and "پاسخ اول" in chain and sent[-1]["reply_parameters"]["message_id"] == n[0]
    # پست چنل که خودکار به گروه فوروارد شده: تحلیل ربات به صورت ریپلای (کامنت) روی همان پست
    assert groups.PER_HOUR == 300
    async def channel_post(text, chat=-5, age=0, title="چنل خبر"):
        n[0] += 1
        await g.on_message({"chat": {"id": chat, "type": "supergroup"}, "from": {"id": 777000, "first_name": "Telegram"}, "sender_chat": {"id": -100123, "title": title},
                            "is_automatic_forward": True, "text": text, "message_id": n[0], "date": int(NOW[0] - age)})
        await asyncio.gather(*g.tasks)
        return n[0]
    REPLY[0] = "تحلیل: این خبر یعنی ..."
    k, kp = len(sent), len(prompts); NOW[0] += 20
    pid = await channel_post("قیمت دلار امروز تغییر کرد" + TAIL)
    assert len(sent) == k + 1 and sent[-1]["reply_parameters"]["message_id"] == pid and "تحلیل" in sent[-1]["text"]
    assert "CHANNEL POST from چنل خبر" in prompts[-1] and "قیمت دلار امروز تغییر کرد" in prompts[-1] and "RECENT CHANNEL POSTS" in prompts[-1] and len(prompts) == kp + 1
    assert store.m[-2]["sender"] == "چنل خبر" and store.m[-1]["sender"] == "ربات" and store.m[-1]["reply_to"] == pid
    k = len(sent); await channel_post("پست قدیمی" + TAIL, age=7200); assert len(sent) == k      # پست قدیمی تحلیل نمی‌شود
    await channel_post("پست گروه غیرفعال" + TAIL, chat=-6); assert len(sent) == k              # گروه فعال‌نشده
    panel.ai.providers = []; await channel_post("بدون مدل" + TAIL); assert len(sent) == k      # بدون مدل: هیچ پیام خطایی برای پست چنل
    panel.ai.providers = [q]
    g.hits[-5].clear(); g.hits[-5].extend([NOW[0]] * 299); await channel_post("آخرین سهمیه" + TAIL); assert len(sent) == k + 1
    k = len(sent); await channel_post("بیش از سقف" + TAIL); assert len(sent) == k              # ۳۰۰ در ساعت؛ بیشتر بی‌صدا رد می‌شود
    g.hits[-5].clear()
    # تگ کردن اعضا
    async def speak(gr, text, uid, uname=None, chat=-5):
        n[0] += 1
        u = {"id": uid, "first_name": f"u{uid}"}
        if uname: u["username"] = uname
        await gr.on_message({"chat": {"id": chat, "type": "supergroup"}, "from": u, "text": text, "message_id": n[0], "date": int(NOW[0])})
        await asyncio.gather(*gr.tasks)
    NOW[0] += 20
    await speak(g, "سلام من علی‌ام", 21, "ali_x"); await speak(g, "منم سارا", 22)
    assert store.m[-2]["sender"] == "u21 (@ali_x)" and store.m[-1]["sender"] == "u22"      # username در تاریخچه می‌ماند
    REPLY[0] = json.dumps({"action": "answer", "reply": "سلام [[tag:21]] و [[tag:22]] و [[tag:999]]"})
    NOW[0] += 20; await speak(g, "@mybot علی و سارا را صدا کن", 23)
    t = sent[-1]["text"]
    assert "سلام @ali_x و " in t and '<a href="tg://user?id=22">u22</a>' in t and "999" not in t and "[[" not in t   # ناشناخته حذف می‌شود
    assert "REQUEST from u23 (id 23)" in prompts[-1] and "21 | u21 | @ali_x" in prompts[-1] and "22 | u22 | -" in prompts[-1]
    assert store.m[-1]["sender"] == "ربات" and "[[tag" not in store.m[-1]["body"] and "@ali_x" in store.m[-1]["body"]
    REPLY[0] = json.dumps({"action": "answer", "reply": "[[tag:21]]" * 12})
    NOW[0] += 20; await speak(g, "@mybot همه", 24)
    assert sent[-1]["text"].count("@ali_x") == groups.MAX_TAGS and sent[-1]["text"].count("u21") == 2
    # بعد از ری‌استارت: فهرست اعضا از تاریخچه‌ی ذخیره‌شده ساخته می‌شود
    g2 = groups.Groups(panel, store, clock=lambda: NOW[0]); g2.me, g2.username = 99, "mybot"; g2.enabled, g2.loaded = {-5}, NOW[0]
    REPLY[0] = json.dumps({"action": "answer", "reply": "[[tag:21]] [[tag:22]]"})
    NOW[0] += 20; await speak(g2, "@mybot بعد از ری‌استارت", 25)
    assert "@ali_x" in sent[-1]["text"] and 'user?id=22' in sent[-1]["text"]
    # یادآوری کار زمان‌دار سازنده را منشن می‌کند
    store.t.append({"id": len(store.t) + 1, "chat_id": -5, "user_id": 21, "reply_to": 1, "task": "گزارش بده", "status": "pending", "attempts": 0,
                    "due_at": dt.datetime.fromtimestamp(NOW[0] - 10, groups.TEHRAN).isoformat()})
    REPLY[0] = "یادآوری"; await g.run_due()
    assert "@ali_x" in sent[-1]["text"] and "یادآوری" in sent[-1]["text"] and "[[tag" not in store.m[-1]["body"]
    k = len(sent); await g.send(-5, "الف\n" * 3000, 7)
    assert len(sent) > k + 1 and all(x["reply_parameters"]["message_id"] == 7 for x in sent[k:])
    await say("/disable", uid=1); assert not store.g and not store.m
    print("ALL GROUPS OK")

asyncio.run(main())
