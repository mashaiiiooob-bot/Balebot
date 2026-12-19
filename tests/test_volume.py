import asyncio, os, random, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import digest, poll, settings, volume
from state import State

H = 3600.0

# ---- ۱) سطل توکن: بازسازی از زمان‌های ارسال
now = 1_000_000.0
assert volume.bucket_level([], now, 4, 6) == 4                                   # بدون سابقه: پر
assert volume.bucket_level([now - 1] * 3, now, 4, 6) < 1.01                      # ۳ ارسال همین حالا: ≈ ۱
assert abs(volume.bucket_level([now - 1] * 4, now, 4, 6) - 0.0) < 0.01           # ۴ ارسال: خالی
assert volume.bucket_level([now - 1] * 4, now + H, 4, 6) > 3.9                    # یک ساعت بعد (۶/ساعت): تقریباً پر
assert volume.bucket_level([now - 1] * 6, now, 4, 6) < -1.9                       # قرضِ فوری‌ها: منفی می‌شود
assert volume.bucket_level([now - 7 * H], now, 4, 6) == 4                         # قدیمی‌تر از ۶ ساعت: نادیده

# ---- ۲) امتیاز هرگز رده‌ی اهمیت را عوض نمی‌کند (خاصیت پایه)
nz = volume.Normalizer()
rnd = random.Random(5)
for _ in range(400):
    nz.cands.append((now - rnd.random() * 3 * H, 4 + rnd.random(), f"s{rnd.randint(0, 3)}"))
worst5, best4 = 9, 0
for i in range(3000):
    kw = dict(novelty=rnd.choice([None, rnd.random()]), story_n=rnd.randint(0, 9), follow_up=rnd.choice(["", "repeat", "commentary", "development"]),
              src=f"s{rnd.randint(0, 3)}", key=f"k{i}", now=now)
    worst5 = min(worst5, nz.score(5, **kw))
    best4 = max(best4, nz.score(4, **kw))
assert worst5 > best4, (worst5, best4)
a = nz.score(4, novelty=1.0, key="x", now=now); b = nz.score(4, novelty=0.0, key="x", now=now)
assert a > b                                                                      # درون یک رده، تازه‌تر بالاتر
assert nz.score(4, story_n=0, key="x", now=now) > nz.score(4, story_n=4, key="x", now=now)
assert nz.score(None, key="x", now=now) < nz.score(4, key="x", now=now) < nz.score(5, key="x", now=now)   # اهمیت نامشخص زیر ۴
assert nz.score(4, key="same", now=now) == nz.score(4, key="same", now=now)       # قطعی (تکرارپذیر)

# ---- ۳) شروع سرد: نمونه‌ی کم ⇒ هیچ فشاری از لایه‌ی چندکی
nz = volume.Normalizer(target=6)
assert nz.keep_fraction(now) == (1.0, None)

# ---- ۴) کنترل نرخ: ورودی ۱۸/ساعت، هدف ۶ ⇒ خروجیِ پایدار نزدیک ۶–۸ (سطل ۷٫۵/ساعت می‌دهد)، همه‌ی فوری‌ها می‌رسند
def simulate(rate, hours, target, p5=0.1, seed=3):
    rnd = random.Random(seed)
    nz, ts, sent, urgent_in, urgent_out = volume.Normalizer(target=target), [], [], 0, 0
    t, end = now, now + hours * H
    while t < end:
        t += rnd.expovariate(rate / H)
        imp = 5 if rnd.random() < p5 else 4
        s = nz.score(imp, rnd.random(), 0, "", f"s{rnd.randint(0, 9)}", f"k{t}", t)
        r, _ = nz.decide(imp, s, "s0", t, ts, "")
        urgent_in += imp == 5
        if r is None:
            ts.append(t); sent.append((t, imp)); urgent_out += imp == 5
    last = [x for x in sent if x[0] > now + (hours - 6) * H]
    return len(last) / 6.0, urgent_out, urgent_in

per_h, uo, ui = simulate(18, 30, 6)
assert 4.5 <= per_h <= 9.0, per_h                                                 # از ۱۸ به ≈۶–۸ نرمال شد
per_h2, _, _ = simulate(5, 30, 6)
assert per_h2 >= 4.0, per_h2                                                      # ورودیِ کم: همه می‌روند (آستانه بالا نمی‌رود)
assert uo >= 0.9 * ui, (uo, ui)                                                   # فوری‌ها (بدون واقعیتِ تازه‌نبودن) تقریباً همیشه فردی می‌رسند

# ---- ۵) فوریِ «تکراری/تفسیری» فوری حساب نمی‌شود؛ فوریِ تازه تا سقف قرض می‌گذرد
nz = volume.Normalizer(burst=4)
ts = [now - 1] * 4                                                                 # سطل خالی
r, _ = nz.decide(5, 5.2, "s", now, ts, "development"); assert r is None            # فوری با واقعیتِ تازه: قرض
r, _ = nz.decide(5, 5.2, "s", now, ts, "repeat"); assert r == "norm_burst"          # فوریِ تکراری: مثل پیام عادی
r, _ = nz.decide(4, 4.4, "s", now, ts, ""); assert r == "norm_burst"                # عادی: سطل خالی
r, _ = nz.decide(5, 5.2, "s", now, [now - 1] * 13, "development"); assert r == "norm_burst"   # بیش از سقف قرض

# ---- ۶) ذخیره/بازیابی
nz = volume.Normalizer()
for i in range(10):
    nz.cands.append((now - i, 4.1 + i / 100, f"s{i % 2}"))
n2 = volume.Normalizer(); n2.load(nz.dump()); assert len(n2.cands) == 10 and n2.cands[-1][2] == nz.cands[-1][2]
n2.load([None, [1], "x", [1, 2]]); assert len(n2.cands) == 10                      # ورودی خراب نادیده گرفته می‌شود

# ---- ۷) سازگاری digest: بدون score رفتار قدیمی؛ با score ترتیب امتیاز؛ عنوان دلخواه
d = digest.Digest()
d.add({"sum": "الف", "imp": 4}, "x", now=now - 10); d.add({"sum": "ب", "imp": 5}, "x", now=now - 20); d.add({"sum": "ج", "imp": 4}, "x", now=now - 5)
assert [i["sum"] for i in d.pick(now, 8, 3)] == ["ب", "ج", "الف"]                  # قدیمی: اهمیت، بعد تازگی
d2 = digest.Digest()
d2.add({"sum": "الف", "imp": 4, "score": 4.40}, "x", now=now - 10); d2.add({"sum": "ب", "imp": 4, "score": 4.10}, "x", now=now - 5); d2.add({"sum": "ج", "imp": 5, "score": 5.0}, "x", now=now - 20)
assert [i["sum"] for i in d2.pick(now, 8, 3)] == ["ج", "الف", "ب"]
assert digest.build(d2.pick(now, 8, 3), 6, "", title="عنوان من").startswith("عنوان من")
assert digest.build(d2.pick(now, 8, 3), 6, "").startswith("🗞 مرور خبرهای مهم")

# ---- ۸) یکپارچگی با poll.py
class Msg:
    def __init__(self, i, text): self.id = i; self.message = text; self.media = None; self.file = None; self.date = None
class Ent: id = 91; title = "Chan"; username = "c"
class FakeClient:
    def __init__(self, msgs): self.msgs = msgs
    async def get_messages(self, e, limit=1): return sorted(self.msgs, key=lambda m: -m.id)[:limit]
    def iter_messages(self, e, min_id=0, reverse=True, limit=100):
        async def g():
            for m in sorted(self.msgs, key=lambda m: m.id):
                if m.id > min_id: yield m
        return g()
class FakeBale:
    def __init__(self): self.sent = []
    def send_text(self, chat, text, **kw): self.sent.append(text)

_S = (settings.NORM_MODE, settings.NORM_HOLD, settings.NORM_HOLD_MIN, settings.NORM_HOLD_EVERY_H, settings.MAX_PER_HOUR, settings.MIN_IMPORTANCE, settings.DIGEST,
      list(poll.SENT_TS), dict(poll.STATS), poll.AIC, dict(poll.SEM), poll.NORM, list(poll.HELD_STORE.items))
poll.AIC = None; poll.SEM["mode"] = "off"; poll.SEM["vec"] = None
settings.MAX_PER_HOUR = 0; settings.MIN_IMPORTANCE = 0; settings.DIGEST = False
poll.NORM = volume.Normalizer(target=6, burst=2)                                    # سطل کوچک ⇒ سومین پیامِ پشت‌سرهم رد می‌شود
words = ["زلزله", "انفجار", "سیل", "طوفان", "آتش‌سوزی", "اعتصاب"]
cities = ["تهران", "مشهد", "تبریز", "شیراز", "اهواز", "اصفهان"]

def fresh(mode):
    poll.SENT_TS.clear(); poll.HELD_STORE.items.clear(); poll.NORM = volume.Normalizer(target=6, burst=2)
    for k in ("norm_rate", "norm_burst", "norm_shadow_rate", "norm_shadow_burst", "norm_held", "norm_held_sent", "sent"): poll.STATS[k] = 0
    settings.NORM_MODE = mode; settings.NORM_HOLD = True; settings.NORM_HOLD_MIN = 3; settings.NORM_HOLD_EVERY_H = 0
    d = tempfile.mkdtemp(); s = State(d + "/state.json"); b = FakeBale()
    msgs = [Msg(1, "خبر قدیمی")]; c = FakeClient(msgs)
    asyncio.run(poll.process_source(c, b, s, Ent(), tempfile.mkdtemp()))            # اولین اجرا: از اکنون
    msgs += [Msg(10 + i, f"فوری: {words[i]} شدید در {cities[i]} اعلام شد، {50 + i * 7} نفر زخمی") for i in range(6)]
    asyncio.run(poll.process_source(c, b, s, Ent(), tempfile.mkdtemp()))
    return b, s

b, s = fresh("off")
assert len(b.sent) == 6 and poll.STATS["norm_held"] == 0                            # خاموش: رفتار قبلی
b, s = fresh("shadow")
assert len(b.sent) == 6 and poll.STATS["norm_shadow_burst"] == 4 and poll.STATS["norm_held"] == 0   # shadow: فقط می‌شمارد
b, s = fresh("on")
assert len(b.sent) == 2 and poll.STATS["norm_burst"] == 4 and poll.STATS["norm_held"] == 4, (len(b.sent), dict((k, v) for k, v in poll.STATS.items() if k.startswith("norm")))
assert len(poll.HELD_STORE.items) == 4                                              # حذف نشدند؛ نگه داشته شدند
asyncio.run(poll.held_tick(b, s))                                                   # مرور فشرده
assert len(b.sent) == 3 and b.sent[-1].startswith("🗂") and poll.STATS["norm_held_sent"] == 1 and not poll.HELD_STORE.items
assert sum(1 for line in b.sent[-1].split("\n") if line.startswith(("•", "⚪"))) == 4   # هر ۴ مورد در مرور آمد
asyncio.run(poll.held_tick(b, s)); assert len(b.sent) == 3                          # صف خالی ⇒ چیزی نمی‌رود

# خرابیِ نرمال‌ساز هرگز ارسال را متوقف نمی‌کند (fail-open)
settings.NORM_MODE = "on"
class Boom:
    def score(self, *a, **k): raise RuntimeError("x")
saved, poll.NORM = poll.NORM, Boom()
assert poll.norm_gate("abcdef123", Msg(1, "x")) is None
poll.NORM = saved

# بازگرداندن وضعیت سراسری
(settings.NORM_MODE, settings.NORM_HOLD, settings.NORM_HOLD_MIN, settings.NORM_HOLD_EVERY_H, settings.MAX_PER_HOUR, settings.MIN_IMPORTANCE, settings.DIGEST,
 sent_ts, stats, poll.AIC, sem, poll.NORM, held) = _S
poll.SENT_TS.clear(); poll.SENT_TS.extend(sent_ts); poll.STATS.clear(); poll.STATS.update(stats); poll.SEM.update(sem); poll.HELD_STORE.items[:] = held
print("OK test_volume")
