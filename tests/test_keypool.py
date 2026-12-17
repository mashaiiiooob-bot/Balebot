"""چرخش کلیدها: تا اتمام سهمیه‌ی روزانه روی یک کلید، بعد کلید بعدیِ همان مدل (بدون شبکه)."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "a" * 32
import ai, api_keys, ask, keypool, semantic
from state import State

path = os.path.join(tempfile.mkdtemp(), "s.json")
st = State(path); keypool.bind(st)

# کلیدهای پنل + متغیر محیطی (چندتایی و پسوندی)
os.environ["GROQ_API_KEY"] = "env_key_1111, env_key_2222"; os.environ["GROQ_API_KEY_2"] = "env_key_3333"
assert keypool.collect("GROQ_API_KEY", ["bot_key_0000"]) == ["bot_key_0000", "env_key_1111", "env_key_2222", "env_key_3333"]

used, answers = [], {}
def post(url, body, headers=None, timeout=20):
    key = headers["Authorization"].split()[-1]; used.append(key)
    return answers.get(key, (200, {"choices": [{"message": {"content": '{"ok": true}'}}]}))
ai._post = post
daily = (429, {"error": {"message": "Rate limit reached on requests per day (RPD)"}})
minute = (429, {"error": {"message": "Rate limit reached on requests per minute (RPM)"}})

p = ai.AI(keys={"GROQ_API_KEY": ["bot_key_0000"]}, only=["GROQ_API_KEY"]).providers[0]; p.model = "m"; p.ok = True
for _ in range(3): assert p._run("x")[0] == 200
assert used == ["bot_key_0000"] * 3                                   # تا سهمیه دارد همان کلید
del used[:]; answers["bot_key_0000"] = minute
assert p._run("x")[0] == 429 and used == ["bot_key_0000"]             # خطای دقیقه‌ای کلید را عوض نمی‌کند
del used[:]; answers["bot_key_0000"] = daily
assert p._run("x")[0] == 200 and used == ["bot_key_0000", "env_key_1111"]   # همان درخواست با کلید بعدی
del used[:]; assert p._run("x")[0] == 200 and used == ["env_key_1111"]
answers["env_key_1111"] = (401, {}); answers["env_key_2222"] = daily
del used[:]; assert p._run("x")[0] == 200 and used == ["env_key_1111", "env_key_2222", "env_key_3333"]
answers["env_key_3333"] = daily
assert p._run("x")[0] == 429 and not p.ready(st)                      # همه تمام شد
del used[:]; assert p._run("x")[0] == 429 and used == []              # درخواست بی‌فایده نمی‌رود

# ماندگاری بعد از ریستارت؛ کلید خام در state نیست
st.save(); text = open(path, encoding="utf-8").read(); assert not any(k in text for k in ("bot_key_0000", "env_key_1111", "env_key_2222", "env_key_3333")), text
st2 = State(path); keypool.bind(st2)
assert p.pool.current("groq") is None
p.pool._rec("groq", "bot_key_0000")["until"] = 1                      # زمان تازه‌شدن رسید
assert p.pool.current("groq") == "bot_key_0000"

# AI_LIMIT = سقف هر کلید
os.environ["AI_LIMIT_GROQ"] = "2"; answers.clear(); del used[:]; keypool.bind(State(path + "x"))
q = ai.Groq(["lim_key_aaaa", "lim_key_bbbb"]); q.model = "m"
for _ in range(5): q._run("x")
assert used == ["lim_key_aaaa"] * 2 + ["lim_key_bbbb"] * 2
del os.environ["AI_LIMIT_GROQ"]

# ‎/ask و دستیار گروه هم می‌چرخند
keypool.bind(State(path + "y")); answers.clear(); answers["ask_key_aaaa"] = daily; del used[:]
a = ai.Groq(["ask_key_aaaa", "ask_key_bbbb"]); a.model = "m"
answers["ask_key_bbbb"] = (200, {"choices": [{"message": {"content": "سلام"}}]})
assert ask._call(a, "?") == (True, "سلام") and used == ["ask_key_aaaa", "ask_key_bbbb"]

# Gemini: سهمیه‌ی روزانه تا نیمه‌شب Pacific
g = keypool.classify("gemini", 429, {"error": {"details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})
assert g[0] == "quota" and g[1] > time.time()
assert keypool.classify("gemini", 429, {"error": {"message": "PerMinute"}}) is None
assert keypool.classify("nvidia", 403, {}) is None and keypool.classify("groq", 403, {})[0] == "dead"

# Cloudflare: هر کلید حساب خودش
acct = "0123456789abcdef0123456789abcdef"
assert keypool.cloudflare_auth(acct + ":tok_zzzz") == (acct, "tok_zzzz")

# Embedding هم می‌چرخد
class R:
    def __init__(s, code, body): s.status_code, s.body = code, body
    def json(s): return s.body
seen = []
def epost(url, json=None, headers=None, timeout=None):
    seen.append(headers["x-goog-api-key"])
    if seen[-1] == "gem_key_aaaa":
        return R(429, {"error": {"message": "requests per day"}})
    return R(200, {"embeddings": [{"values": [1.0]}]})
semantic.requests.post = epost
os.environ["GEMINI_API_KEY"] = "gem_key_aaaa,gem_key_bbbb"
e = semantic.Embedder(); e._gem_model = "gemini-embedding-001"
assert e._gem(["x"]) == [[1.0]] and seen == ["gem_key_aaaa", "gem_key_bbbb"]

# پنل: افزودن چندتایی، قالب قدیمی، حذف تکی
s = State(path + "z")
import secret_box
old = secret_box.seal("old_key_9999", "GROQ_API_KEY"); old["tail"] = "9999"
s.data["api_keys"] = {"GROQ_API_KEY": old}
assert api_keys.load(s) == {"GROQ_API_KEY": ["old_key_9999"]}
api_keys.put(s, "groq", "new_key_8888"); api_keys.put(s, "groq", "new_key_8888")
assert api_keys.load(s) == {"GROQ_API_KEY": ["old_key_9999", "new_key_8888"]}
assert "3 کلید" not in api_keys.status(s, None) and "8888" in api_keys.status(s, None)
assert api_keys.parse("/api del groq 9999") == ("del", "groq", "9999", "")
assert api_keys.drop(s, "groq", "0000") == 0 and api_keys.drop(s, "groq", "9999") == 1
assert api_keys.load(s) == {"GROQ_API_KEY": ["new_key_8888"]}
assert api_keys.drop(s, "groq") == 1 and api_keys.load(s) == {}
print("KEYPOOL OK")
