"""انتخاب مدل چت گروه از پنل: /model (فقط ادمین)، ماندگاری در state، ترتیب و حالت only در groups.llm."""
import asyncio, collections, os, sys, tempfile, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.pop("GROUPS_MODEL_ORDER", None)
import ai, ask, groups, model_pick, tg_panel
from state import State

calls = []
MODE = {"groq": "ok", "gemini": "ok"}

def post(url, body, headers=None, timeout=20):
    name = "gemini" if ai.GL in url or "generateContent" in url else "groq"
    calls.append(name)
    if MODE[name] != "ok": return 500, {}
    if name == "gemini": return 200, {"candidates": [{"content": {"parts": [{"text": "از gemini"}]}}]}
    return 200, {"choices": [{"message": {"content": "از groq"}}]}
ai._post = post

# ---- parse
assert model_pick.parse("/model") == ("show", [], False)
assert model_pick.parse("/model auto")[0] == "reset" and model_pick.parse("/model reset")[0] == "reset"
assert model_pick.parse("/model gemini") == ("set", ["gemini"], False)
assert model_pick.parse("/model Gemini,groq") == ("set", ["gemini", "groq"], False)
assert model_pick.parse("/model gemini only") == ("set", ["gemini"], True)
assert model_pick.parse("/model groq groq gemini") == ("set", ["groq", "gemini"], False)       # تکراری حذف
assert model_pick.parse("/model gpt5")[0] == "error" and model_pick.parse("/model gpt5")[1] == ["gpt5"]
assert model_pick.parse("/model only")[0] == "error"                                           # فقط «only» بدون مدل

# ---- get/save/order روی state واقعی + ماندگاری بین اجراها
path = os.path.join(tempfile.mkdtemp(), "s.json")
st = State(path)
assert model_pick.get(st) == ([], False)
assert model_pick.order(st, ["groq", "gemini", "mistral"]) == (["groq", "gemini", "mistral"], False)
model_pick.save(st, ["gemini"], False); st.save()
assert model_pick.order(st, ["groq", "gemini", "mistral"]) == (["gemini", "groq", "mistral"], False)   # انتخاب اول، بقیه پشتیبان
model_pick.save(st, ["gemini"], True); st.save()
assert model_pick.order(st, ["groq", "gemini"]) == (["gemini"], True)
st2 = State(path)                                                                                      # اجرای بعدی: state از دیسک
assert model_pick.get(st2) == (["gemini"], True), model_pick.get(st2)
st2.data["groups_model"] = "خراب"; assert model_pick.get(st2) == ([], False)                         # ساختار خراب = بدون انتخاب
st2.data["groups_model"] = {"order": ["gpt5", "groq"], "only": True}; assert model_pick.get(st2) == (["groq"], True)
model_pick.save(st2, [], False); assert "groups_model" not in st2.data

async def main():
    q = ai.Groq("k"); q.model = "qm"
    gm = ai.Gemini("k"); gm.model, gm.backend = "gm", "gl"
    posts = []
    state = State(os.path.join(tempfile.mkdtemp(), "s.json"))
    panel = NS(ai=NS(providers=[q, gm]), state=state, ask_admins={1}, counters=collections.Counter(), last_error=None,
               bot=NS(_post=lambda m, p: posts.append(p) or {"message_id": 1}))
    g = groups.Groups(panel, lambda op, **k: None, clock=time.time)

    # ---- پیش‌فرض: groq اول
    calls.clear(); assert await g.llm("سلام") == "از groq" and calls == ["groq"] and g.last_ok == "groq qm"
    # ---- انتخاب gemini: gemini اول
    model_pick.save(state, ["gemini"], False); calls.clear(); ask._reserve = lambda p, s: None
    assert await g.llm("سلام") == "از gemini" and calls == ["gemini"] and g.last_ok == "gemini gm"
    # ---- gemini خراب: پشتیبان groq
    MODE["gemini"] = "500"; calls.clear()
    assert await g.llm("سلام") == "از groq" and calls == ["gemini", "groq"]
    # ---- only: بدون پشتیبان؛ شکست = None
    model_pick.save(state, ["gemini"], True); calls.clear(); fails = panel.counters["groups_llm_fail"]
    assert await g.llm("سلام") is None and calls == ["gemini"] and panel.counters["groups_llm_fail"] == fails + 1
    # ---- only روی مدل غیرفعال (mistral کلید ندارد): هیچ درخواستی نمی‌رود
    model_pick.save(state, ["mistral"], True); calls.clear()
    assert await g.llm("سلام") is None and calls == []
    model_pick.save(state, [], False); MODE["gemini"] = "ok"

    # ---- دستور /model در پنل: فقط ادمین، در چت خصوصی
    class Bot:
        def __init__(s): s.sent = []
        def send(s, chat, text, markup=None): s.sent.append(text); return {"message_id": 1}
    bot = Bot()
    pn = tg_panel.Panel(bot, {7}, state, None, "@c", lambda: {})
    pn.ai, pn.groups = NS(providers=[q, gm]), g

    async def cmd(text, uid=7, ctype="private"):
        bot.sent.clear()
        await pn.on_message({"chat": {"id": uid, "type": ctype}, "from": {"id": uid}, "text": text})
        return bot.sent

    s = await cmd("/model"); assert len(s) == 1 and "groq" in s[0] and "gemini" in s[0] and "✅" in s[0] and "mistral" in s[0] and "❌" in s[0], s
    s = await cmd("/model gemini"); assert "ذخیره شد" in s[0] and model_pick.get(state) == (["gemini"], False)
    assert not state.dirty                                   # بلافاصله روی دیسک نوشته شد
    s = await cmd("/model groq only"); assert "فقط همین" in s[0] and model_pick.get(state) == (["groq"], True)
    s = await cmd("/model gpt5"); assert "مدل ناشناخته" in s[0] and "gpt5" in s[0] and model_pick.get(state) == (["groq"], True)   # خطا: تغییری نمی‌کند
    s = await cmd("/model auto"); assert "پیش‌فرض" in s[0] and model_pick.get(state) == ([], False)
    # غیرادمین: بی‌صدا رد می‌شود و تغییری نمی‌کند
    before = pn.counters["unauthorized"]
    assert await cmd("/model gemini", uid=99) == [] and model_pick.get(state) == ([], False) and pn.counters["unauthorized"] == before + 1
    # بدون دستیار گروه: ذخیره می‌شود ولی هشدار می‌دهد
    pn.groups = None; s = await cmd("/model gemini"); assert "دستیار گروه خاموش" in s[0] and model_pick.get(state) == (["gemini"], False)
    # فهرست دستورهای ربات شامل model است
    assert "model" in dict(tg_panel.COMMANDS)

asyncio.run(main())
print("MODEL PICK OK")
