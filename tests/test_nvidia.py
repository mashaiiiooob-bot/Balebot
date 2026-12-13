import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ai as A
from state import State

st = State(tempfile.mkdtemp() + "/s.json")
os.environ.pop("NVIDIA_RPM", None)

# ثبت شده در ORDER و با اولویت اول
assert A.ORDER[0][0] is A.Nvidia and A.ORDER[0][1] == "NVIDIA_API_KEY"
os.environ["NVIDIA_API_KEY"] = "k"
assert A.AI().providers[0].name == "nvidia"
os.environ.pop("NVIDIA_API_KEY")

# پیش‌فرض ۳۸ در دقیقه
p = A.Nvidia("k"); p.ok = True
assert p.rpm == 38 and abs(p.min_interval - 60 / 38) < 1e-9

# NVIDIA_RPM و مقدار نامعتبر
os.environ["NVIDIA_RPM"] = "20"; assert A.Nvidia("k").rpm == 20
os.environ["NVIDIA_RPM"] = "abc"; assert A.Nvidia("k").rpm == 38
os.environ.pop("NVIDIA_RPM")

# سقف پنجره: بعد از ۳۸ درخواست در ۶۰ ثانیه ready نیست، با گذشت زمان آزاد می‌شود
calls = []
A.OpenAICompat._generate = lambda self, text: (calls.append(1), (200, {"ok": True}))[1]
p = A.Nvidia("k"); p.ok = True; p.min_interval = 0.0
for _ in range(38):
    assert p.ready(st); p._run("x")
assert p.used() == 38 and not p.ready(st), "must stop at 38/min"
p._win[0] -= 61  # قدیمی‌ترین درخواست از پنجره بیرون می‌افتد
assert p.used() == 37 and p.ready(st)
assert len(calls) == 38

# NVIDIA_MODEL در اولویت انتخاب مدل
os.environ["NVIDIA_MODEL"] = "nvidia/custom-model"
A.requests.get = lambda *a, **k: type("R", (), {"status_code": 200, "json": lambda s: {"data": [{"id": "meta/llama-3.3-70b-instruct"}, {"id": "nvidia/custom-model"}]}})()
p = A.Nvidia("k"); p.init(); assert p.model == "nvidia/custom-model", p.model
os.environ.pop("NVIDIA_MODEL")
print("test_nvidia OK")
