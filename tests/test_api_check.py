"""/api: آزمون زنده‌ی همه‌ی کلیدها (بدون شبکه)."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "a" * 32
import ai, api_keys, keypool
from state import State

st = State(os.path.join(tempfile.mkdtemp(), "s.json"))
os.environ["GROQ_API_KEY"] = "good_key_1111,dead_key_2222,full_key_3333,busy_key_4444"
ANSWERS = {"dead_key_2222": (401, {}), "full_key_3333": (429, {"error": {"message": "requests per day"}}), "busy_key_4444": (429, {})}
def post(url, body, headers=None, timeout=20):
    return ANSWERS.get(headers["Authorization"].split()[-1], (200, {"choices": [{"message": {"content": '{"ok": true}'}}]}))
ai._post = post
live = ai.AI(only=["GROQ_API_KEY"]); live.providers[0].model = "m"
res = api_keys.check(st, live)
assert [res[("groq", k)][0] for k in os.environ["GROQ_API_KEY"].split(",")] == [200, 401, 429, 429]
api_keys.record(st, res)
pool = live.providers[0].pool
assert [pool.status("groq", k)[0] for k in pool.keys] == ["ok", "dead", "quota", "ok"]
text = api_keys.status(st, live, res)
for part in ("1 از 4", "سالم", "رد شد", "تمام", "موقت", "1111"):
    assert part in text, (part, text)
assert "good_key" not in text and "full_key" not in text
ANSWERS.clear(); api_keys.record(st, api_keys.check(st, live))          # سالم شد = دوباره آزاد
assert all(pool.status("groq", k)[0] == "ok" for k in pool.keys)
assert len(api_keys.pages("x\n" * 5000)) > 1
print("API CHECK OK")
