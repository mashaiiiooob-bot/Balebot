"""افزودن کلید API از پنل (/api): رمزنگاری، ماندگاری بدون افشای کلید، آزمون زنده، جایگزینی سرویس و دسترسی."""
import asyncio, collections, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
for k in list(os.environ):
    if k.endswith("_API_KEY") or k in ("CLOUDFLARE_API_TOKEN", "API_KEYS_SECRET", "TG_ADMIN_IDS"):
        del os.environ[k]
os.environ["TG_API_HASH"] = "a" * 32
import ai, api_keys, secret_box, tg_panel
from state import State

KEY = "gsk_abcdefghij1234567890"

# ---------- secret_box
b1, b2 = secret_box.seal(KEY, "GROQ_API_KEY"), secret_box.seal(KEY, "GROQ_API_KEY")
assert b1["c"] != b2["c"] and b1["n"] != b2["n"]                                  # nonce تازه برای هر رکورد
assert KEY.encode().hex() not in b1["c"] and KEY not in json.dumps(b1)
assert secret_box.open_(b1, "GROQ_API_KEY") == KEY
assert secret_box.open_(secret_box.seal("کلید-یونیکد", "X"), "X") == "کلید-یونیکد"
for bad in ({**b1, "c": b1["c"][:-2] + ("00" if b1["c"][-2:] != "00" else "01")}, {**b1, "t": "0" * 64}, {**b1, "n": "1" * 32}, {}, None, "x", {**b1, "v": 9}):
    try: secret_box.open_(bad, "GROQ_API_KEY"); raise SystemExit(f"باید رد می‌شد: {bad}")
    except secret_box.SecretError: pass
try: secret_box.open_(b1, "GEMINI_API_KEY"); raise SystemExit("اسلات دیگر نباید باز شود")
except secret_box.SecretError: pass
os.environ["TG_API_HASH"] = "b" * 32
try: secret_box.open_(b1, "GROQ_API_KEY"); raise SystemExit("راز دیگر نباید باز کند")
except secret_box.SecretError: pass
os.environ["TG_API_HASH"] = "short"
assert not secret_box.available()
try: secret_box.seal(KEY, "X"); raise SystemExit("بدون راز نباید رمز کند")
except secret_box.SecretError: pass
os.environ["TG_API_HASH"] = "a" * 32
os.environ["API_KEYS_SECRET"] = "c" * 32; assert secret_box.open_(secret_box.seal("z", "X"), "X") == "z"      # API_KEYS_SECRET اولویت دارد
del os.environ["API_KEYS_SECRET"]

# ---------- parse
P = api_keys.parse
assert P("/api")[0] == "list" and P("/api list")[0] == "list"
assert P(f"/api add Groq {KEY}") == ("add", "groq", KEY, "")
assert P(f"/api set gemini {KEY}")[0] == "add"
assert P(f"/api add gpt5 {KEY}") == ("error", "gpt5", "", "provider")
assert P("/api add groq short")[3] == "key" and P(f"/api add groq {KEY} extra")[3] == "key" and P("/api add groq")[3] == "syntax"
assert P("/api del groq") == ("del", "groq", "", "") and P("/api del nope")[3] == "provider" and P("/api zzz")[3] == "syntax"
assert set(api_keys.PROVIDERS) == {"nvidia", "groq", "gemini", "cloudflare", "cerebras", "mistral", "openrouter", "deepseek"}

# ---------- state: ذخیره‌ی رمزشده، بدون کلید خام روی دیسک، بارگذاری مجدد
path = os.path.join(tempfile.mkdtemp(), "s.json")
st = State(path)
api_keys.put(st, "groq", KEY); st.save()
raw = open(path, encoding="utf-8").read()
assert KEY not in raw and KEY[:12] not in raw and "1234567890" not in raw and '"tail": "7890"' in raw       # فقط چهار نویسه‌ی آخر
st2 = State(path)
assert api_keys.load(st2) == {"GROQ_API_KEY": [KEY]}
st2.data["api_keys"]["GROQ_API_KEY"]["keys"][0]["c"] = "00" * 5; assert api_keys.load(st2) == {}                         # دستکاری = نادیده
st3 = State(path); st3.data["api_keys"]["EVIL_ENV"] = st3.data["api_keys"]["GROQ_API_KEY"]; assert list(api_keys.load(st3)) == ["GROQ_API_KEY"]
os.environ["API_KEYS_SECRET"] = "d" * 32                                                                        # راز رمزنگاری عوض شد (state همچنان معتبر است)
chg = State(path); assert "GROQ_API_KEY" in api_keys.stored(chg) and api_keys.load(chg) == {}               # خوانده نمی‌شود، بدون خطا؛ رکورد دست‌نخورده می‌ماند
del os.environ["API_KEYS_SECRET"]; assert api_keys.load(State(path)) == {"GROQ_API_KEY": [KEY]}               # با راز قبلی دوباره باز می‌شود
bad = State(path); bad.data["api_keys"] = "خراب"; assert api_keys.load(bad) == {}
assert api_keys.drop(st2, "groq") and not api_keys.drop(st2, "groq")

# ---------- ai.AI(keys=, only=) و adopt؛ آزمون شبکه با init ساختگی
def fake_init(self):
    self.ok = self.key.startswith("good"); self.probe = "ok" if self.ok else "http_401"; self.model = "m-" + self.key[-4:] if self.ok else None
ai.Groq.init = fake_init; ai.Gemini.init = fake_init
a = ai.AI(keys={"GROQ_API_KEY": "good1111"}, only=["GROQ_API_KEY"])
assert [type(p).__name__ for p in a.providers] == ["Groq"] and a.providers[0].key == "good1111" and a.mode != "off"
os.environ["GROQ_API_KEY"] = "good_env0"
assert ai.AI().providers[0].key == "good_env0"                                                                   # رفتار پیش‌فرض بدون تغییر
assert ai.AI(keys={"GROQ_API_KEY": "good_bot1"}).providers[0].key == "good_bot1"                                # کلید ربات بر env اولویت دارد
assert ai.AI(keys={"GROQ_API_KEY": "  "}).providers[0].key == "good_env0"                                       # کلید خالی نادیده
del os.environ["GROQ_API_KEY"]

def live_ai():
    g = ai.Gemini("good_gem1"); g.init(); q = ai.Groq("good_old1"); q.init()
    live = ai.AI(); live.providers = [g, q]; live.failed = []; live.mode = "shadow"; return live
live = live_ai()
ok, n, why = api_keys.apply(live, "groq", "good_new_9999")
assert ok and n == 1 and [type(p).__name__ for p in live.providers] == ["Groq", "Gemini"] and live.providers[0].key == "good_new_9999"   # جایگزین و به ترتیب اولویت
before = list(live.providers)
ok, n, why = api_keys.apply(live, "groq", "BAD_key_0000")
assert (ok, n, why) == (False, 0, "http_401") and live.providers == before                                      # کلید بد: چیزی عوض نمی‌شود
ok, n, why = api_keys.apply(live, "groq", None)                                                                  # حذف بدون env: سرویس برداشته می‌شود
assert ok and [type(p).__name__ for p in live.providers] == ["Gemini"]
os.environ["GROQ_API_KEY"] = "good_env0"; api_keys.apply(live, "groq", None)
assert [p.key for p in live.providers if isinstance(p, ai.Groq)] == ["good_env0"]; del os.environ["GROQ_API_KEY"]
only_g = ai.AI(); only_g.providers = []; only_g.mode = "off"; only_g.failed = []
api_keys.apply(only_g, "groq", "good_x_1234"); assert only_g.mode != "off"                                      # AI خاموش با اولین کلید روشن می‌شود

# ---------- پنل
class Bot:
    def __init__(s): s.log, s.fail_delete = [], False
    def send(s, chat, text, markup=None): s.log.append(("send", chat, text)); return {"message_id": 1}
    def delete(s, chat, mid):
        if s.fail_delete: raise RuntimeError("cannot delete")
        s.log.append(("delete", chat, mid))
texts = lambda bot: [x[2] for x in bot.log if x[0] == "send"]

async def main():
    os.environ["TG_ADMIN_IDS"] = "7"
    path2 = os.path.join(tempfile.mkdtemp(), "s.json"); state = State(path2)
    bot = Bot(); pn = tg_panel.Panel(bot, {7, 8}, state, None, "@c", lambda: {})
    pn.ai = live_ai()
    mid = [100]
    async def cmd(text, uid=7):
        bot.log.clear(); mid[0] += 1
        await pn.on_message({"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": text, "message_id": mid[0]})
        return list(bot.log)

    # دسترسی: ادمین پنل که در TG_ADMIN_IDS نیست و غریبه، هیچ پاسخی نمی‌گیرند و پیام پاک نمی‌شود
    u = pn.counters["unauthorized"]
    assert await cmd(f"/api add groq good_zzzz_1234", uid=8) == [] and await cmd("/api", uid=99) == [] and pn.counters["unauthorized"] == u + 2
    assert api_keys.stored(state) == {}
    # لیست
    s = await cmd("/api"); body = s[-1][2]
    assert s[0][0] == "send" and "groq" in body and "gemini" in body and "کلید" in body
    # افزودن موفق: ابتدا پاک‌کردن پیام، سپس آزمون؛ کلید در هیچ پیامی نیست
    s = await cmd(f"/api add groq good_BOTKEY_7777")
    assert s[0][0] == "delete" and s[0][2] == mid[0], s                                                           # اولین کار: پاک‌کردن پیام حاوی کلید
    assert any("✅" in t and "7777" in t for t in texts(bot)) and not any("good_BOTKEY" in t for t in texts(bot))
    assert api_keys.load(state) == {"GROQ_API_KEY": ["good_BOTKEY_7777"]} and pn.ai.providers[0].key == "good_BOTKEY_7777"
    assert "good_BOTKEY" not in open(path2, encoding="utf-8").read() and not state.dirty                          # روی دیسک رمزشده و ذخیره‌شده
    # وضعیت: منبع ربات + چهار نویسه
    assert "ربات (…7777)" in (await cmd("/api"))[-1][2]
    # کلید بد: ذخیره نمی‌شود، سرویس قبلی می‌ماند
    s = await cmd("/api add groq BAD_keyzzzz_0000")
    assert s[0][0] == "delete" and any("❌" in t and "رد شد" in t for t in texts(bot)) and api_keys.load(state) == {"GROQ_API_KEY": ["good_BOTKEY_7777"]}
    assert pn.ai.providers[0].key == "good_BOTKEY_7777"
    # ورودی نامعتبر: پیام پاک می‌شود و کلید بازتاب داده نمی‌شود
    s = await cmd("/api add gpt5 good_BOTKEY_7777"); assert s[0][0] == "delete" and "ناشناخته" in texts(bot)[0] and "BOTKEY" not in texts(bot)[0]
    s = await cmd("/api add groq short"); assert s[0][0] == "delete" and "نامعتبر" in texts(bot)[0] and "short" not in texts(bot)[0].split("فرمت")[0]
    # پاک‌نشدن پیام: هشدار می‌دهد
    bot.fail_delete = True; s = await cmd("/api add gemini good_GEMKEY_5555"); bot.fail_delete = False
    assert any("پیام حاوی کلید پاک نشد" in t for t in texts(bot)) and "GEMKEY" in "".join(k for v in api_keys.load(state).values() for k in v)
    # بدون راز رمزنگاری: ذخیره نمی‌شود
    del os.environ["TG_API_HASH"]
    s = await cmd("/api add mistral good_NOSECRET_1"); os.environ["TG_API_HASH"] = "a" * 32
    assert any("رازِ رمزنگاری" in t for t in texts(bot)) and "MISTRAL_API_KEY" not in api_keys.stored(state)
    # حذف
    s = await cmd("/api del groq"); assert any("حذف شد" in t for t in texts(bot)) and "GROQ_API_KEY" not in api_keys.stored(state)
    assert not any(isinstance(p, ai.Groq) for p in pn.ai.providers)
    s = await cmd("/api del groq"); assert any("ذخیره نشده" in t for t in texts(bot))
    assert "api" in dict(tg_panel.COMMANDS)

asyncio.run(main())
print("API KEYS OK")
