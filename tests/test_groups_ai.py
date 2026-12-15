import asyncio, collections, json, os, sys, tempfile, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import ai, ask, groups
from state import State

NOW = [time.time()]
sent, calls, tos = [], [], []
MODE = {"groq": "ok", "gemini": "ok"}             # ok | 500 | hang | boom
TEXT = {"groq": "پاسخ groq", "gemini": "پاسخ gemini"}

def post(url, body, headers=None, timeout=20):
    name = "gemini" if ai.GL in url or "generateContent" in url else "groq"
    calls.append(name); tos.append(timeout)
    m = MODE[name]
    if m == "hang": time.sleep(1.2)
    if m == "boom": raise OSError("network")
    if m in ("500", "hang"): return 500, {}
    if name == "gemini": return 200, {"candidates": [{"content": {"parts": [{"text": TEXT[name]}]}}]}
    return 200, {"choices": [{"message": {"content": TEXT[name]}}]}
ai._post = post

class Mem:
    def __init__(s): s.m, s.fail, s.t = [], False, []
    def __call__(s, op, **k):
        if op == "groups": return [{"chat_id": -5}]
        if op == "claim_due": return [t for t in s.t if t["status"] == "pending"]
        if op == "finish_task": s.t[k["id"] - 1].update(status="done" if k["ok"] else "pending")
        if op == "add_msg": s.m.append(k)
        if op == "context":
            if s.fail: raise RuntimeError("groups store HTTP 502")
            return {"recent": s.m, "mine": [], "thread": [], "summaries": [], "found": []}

class TgErr(Exception):
    def __init__(s, status, retry_after=0): super().__init__(f"HTTP {status}"); s.status, s.retry_after = status, retry_after

async def main():
    q = ai.Groq("k"); q.model = "m"
    gm = ai.Gemini("k"); gm.model, gm.backend = "m", "gl"
    posts, behave = [], [None]
    def bot_post(method, payload):
        posts.append(dict(payload))
        if behave[0]: behave[0](payload)
        return {"message_id": 1000 + len(posts)}
    panel = NS(ai=NS(providers=[q, gm]), state=State(os.path.join(tempfile.mkdtemp(), "s.json")), ask_admins={1},
               counters=collections.Counter(), last_error=None, bot=NS(_post=bot_post))
    store = Mem()
    g = groups.Groups(panel, store, clock=lambda: NOW[0]); g.me, g.username = 99, "mybot"
    g.enabled, g.loaded = {-5}, NOW[0]
    n = [0]
    async def ask_bot(text, uid=2):
        n[0] += 1; NOW[0] += 20
        await g.on_message({"chat": {"id": -5, "type": "supergroup"}, "from": {"id": uid, "first_name": f"u{uid}"}, "text": text,
                            "message_id": n[0], "date": int(NOW[0])})
        await asyncio.gather(*g.tasks)
    ans = lambda r: json.dumps({"action": "answer", "reply": r})

    assert g.llm_pool is not g.pool                                              # استخر مدل جدا از دیتابیس/ارسال
    # ---- ترتیب پیش‌فرض: groq اول؛ مهلت HTTP واقعی به مدل پاس داده می‌شود (نه ۳ ثانیه‌ی ثابت)
    TEXT["groq"] = ans("جواب سریع"); calls.clear(); tos.clear()
    await ask_bot("@mybot سلام")
    assert calls == ["groq"] and "جواب سریع" in posts[-1]["text"] and tos[0] == groups.ATTEMPT_TIMEOUT and tos[0] > 3
    # ---- failover: groq خطا ← gemini جواب می‌دهد
    MODE["groq"] = "500"; TEXT["gemini"] = ans("جواب gemini"); calls.clear()
    await ask_bot("@mybot سلام ۲")
    assert calls == ["groq", "gemini"] and "جواب gemini" in posts[-1]["text"] and g.last_llm[0][0] == "groq"
    MODE["groq"] = "boom"; calls.clear()
    await ask_bot("@mybot سلام ۳")                                               # استثنای شبکه هم failover می‌شود
    assert calls == ["groq", "gemini"] and "جواب gemini" in posts[-1]["text"]
    # ---- همه خراب: پیام خطا و شمارنده
    MODE["gemini"] = "500"; k = len(posts)
    await ask_bot("@mybot سلام ۴")
    assert "در دسترس نیست" in posts[-1]["text"] and panel.counters["groups_llm_fail"] == 1 and len(posts) == k + 1
    MODE["gemini"] = "ok"
    # ---- مدل گیرکرده: بعد از مهلت قطع می‌شود و مدل بعدی جواب می‌دهد (پاسخ منتظر ۱.۲ ثانیه‌ی مدل اول نمی‌ماند)
    groups.ATTEMPT_TIMEOUT, groups.GRACE = 0.2, 0.1
    MODE["groq"] = "hang"; calls.clear(); t0 = time.monotonic()
    await ask_bot("@mybot سلام ۵"); dt_ = time.monotonic() - t0
    assert dt_ < 1.0 and calls == ["groq", "gemini"] and "جواب gemini" in posts[-1]["text"], dt_
    groups.ATTEMPT_TIMEOUT, groups.GRACE = 25, 3; MODE["groq"] = "ok"
    # ---- ترتیب قابل‌تنظیم
    groups.ORDER[:] = ["gemini", "groq"]; calls.clear()
    await ask_bot("@mybot سلام ۶"); assert calls == ["gemini"]
    groups.ORDER[:] = ["groq", "gemini"]
    # ---- سقف زمانی کل
    old = groups.DEADLINE; groups.DEADLINE = 0.5; MODE["groq"] = MODE["gemini"] = "500"; calls.clear()
    await ask_bot("@mybot سلام ۷"); groups.DEADLINE = old; MODE["groq"] = MODE["gemini"] = "ok"
    assert len(calls) <= 2
    # ---- قطعی Supabase هنگام خواندن حافظه: بدون حافظه جواب می‌دهد
    store.fail = True; TEXT["groq"] = ans("بدون حافظه هم جواب می‌دهم"); e = panel.counters["errors"]
    await ask_bot("@mybot سلام ۸"); store.fail = False
    assert "بدون حافظه" in posts[-1]["text"] and panel.counters["errors"] == e + 1
    # ---- Markdown خام تمیز می‌شود
    TEXT["groq"] = ans("**مهم** است\n\n\n\n# عنوان\n- یک\n* دو\n2*3=6")
    await ask_bot("@mybot سلام ۹")
    assert posts[-1]["text"] == "مهم است\n\nعنوان\n• یک\n• دو\n2*3=6", repr(posts[-1]["text"])
    # ---- JSON قطع‌شده (توکن تمام شد) و JSON با fence و متن ساده
    TEXT["groq"] = '{"action":"answer","reply":"سلام دوست\\nعزیز'
    await ask_bot("@mybot سلام ۱۰"); assert posts[-1]["text"] == "سلام دوست\nعزیز", repr(posts[-1]["text"])
    TEXT["groq"] = '```json\n{"action":"answer","reply":"داخل fence"}\n```'
    await ask_bot("@mybot سلام ۱۱"); assert posts[-1]["text"] == "داخل fence"
    TEXT["groq"] = "فقط متن ساده"
    await ask_bot("@mybot سلام ۱۲"); assert posts[-1]["text"] == "فقط متن ساده"
    TEXT["groq"] = json.dumps({"reply": "بدون action"})
    await ask_bot("@mybot سلام ۱۳"); assert posts[-1]["text"] == "بدون action"
    # ---- خطای تلگرام: HTML نامعتبر (۴۰۰) ← همان پیام ساده؛ ۴۲۹ ← صبر و تلاش مجدد
    TEXT["groq"] = ans("سلام [[tag:2]]"); posts.clear()
    def html400(p):
        if p.get("parse_mode"): raise TgErr(400)
    behave[0] = html400
    await ask_bot("@mybot سلام ۱۴")
    assert len(posts) == 2 and "parse_mode" not in posts[-1] and "<a" not in posts[-1]["text"] and "u2" in posts[-1]["text"], posts
    flood = [True]
    def f429(p):
        if flood[0]: flood[0] = False; raise TgErr(429, 0)
    behave[0] = f429; posts.clear()
    await ask_bot("@mybot سلام ۱۵"); assert len(posts) == 2 and "سلام" in posts[-1]["text"]
    # ---- ارسال کاملاً ناموفق: بدون استثنا، شمارنده‌ی خطا، و کار زمان‌دار «انجام‌شده» حساب نمی‌شود
    def dead(p): raise TgErr(403)
    behave[0] = dead; e = panel.counters["errors"]
    await ask_bot("@mybot سلام ۱۶"); assert panel.counters["errors"] > e and not g.tasks
    # ---- یادآوری: ارسال ناموفق = کار pending می‌ماند تا بعداً دوباره تلاش شود؛ ارسال موفق = done
    store.t.append({"id": 1, "chat_id": -5, "user_id": 2, "reply_to": 1, "task": "گزارش بده", "status": "pending", "attempts": 0})
    TEXT["groq"] = "**گزارش** آماده است"
    await g.run_due(); assert store.t[0]["status"] == "pending"
    behave[0] = None; posts.clear()
    await g.run_due(); assert store.t[0]["status"] == "done" and "گزارش آماده است" in posts[-1]["text"] and "**" not in posts[-1]["text"]
    print("ALL GROUPS AI OK")

asyncio.run(main())
