"""مرور دوره‌ای (digest.py) + اتصال به poll.digest_tick / forward_once."""
import asyncio, os, sys, tempfile, time
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import digest as G, poll, presentation as P, settings
settings.RICH_MODE = False      # این تست قالبِ ساده‌ی پیام را می‌سنجد؛ Rich Render مستقل در tests/test_render.py تست می‌شود
from state import State

assert G.parse_hours("9,15 ,21") == [9, 15, 21] and G.parse_hours("") == [] and G.parse_hours("25,x,3،4") == [3, 4]
assert G.fallback_summary("جمله‌ی اول. جمله‌ی دوم") == "جمله‌ی اول." and len(G.fallback_summary("ا" * 300)) == 111

NOW = 1_800_000_000.0
d = G.Digest()
mk = lambda imp, topic, s, t=NOW: d.items.append({"t": t, "imp": imp, "topic": topic, "sum": s})
mk(4, "economy", "دلار گران شد", NOW - 60); mk(5, "military", "حمله‌ی بزرگ", NOW - 120); mk(4, "economy", "دلار  گران، شد!", NOW - 30)   # تقریباً یکسان
mk(4, "sports", "تیم ملی برد", NOW - 10); mk(3, "", "خبر کم‌اهمیت", NOW - 5); mk(5, "world", "قدیمی", NOW - 20 * 3600)
pk = d.pick(NOW, 8, 10)
assert [i["sum"] for i in pk][0] == "حمله‌ی بزرگ"                       # اول اهمیت
assert sum(1 for i in pk if "دلار" in i["sum"]) == 1                      # تکراری حذف
assert all(i["sum"] != "قدیمی" for i in pk)                              # خارج از پنجره
assert len(d.pick(NOW, 8, 3)) == 3                                       # سقف
txt = G.build(pk, 8, "SIG")
assert txt.startswith("🗞 مرور خبرهای مهم (8 ساعت اخیر)") and txt.endswith("\n\nSIG") and "#نظامی" in txt and "#اقتصاد" in txt and "#سایر" in txt
assert "🔴 حمله‌ی بزرگ" in txt and "🟠 تیم ملی برد" in txt and "⚪️ خبر کم‌اهمیت" in txt
one = G.build([{"t": NOW, "imp": 4, "topic": "economy", "sum": "فقط یکی"}], 8)
assert "#" not in one and one.endswith("🟠 فقط یکی")                      # یک گروه = بدون هشتگ سرتیتر

# ---- due_slot: ساعت تهران، یک بار در هر ساعتِ فهرست ----
dg = G.Digest()
U = lambda h, m=0: datetime(2026, 12, 18, h, m, tzinfo=timezone.utc)
assert dg.due_slot(U(11, 30), [15], 0) == "2026-12-18@15"                # ۱۱:۳۰ UTC = ۱۵:۰۰ تهران
assert dg.due_slot(U(11, 0), [15], 0) is None                           # ۱۴:۳۰ تهران
assert dg.due_slot(U(11, 59), [15], U(11, 31).timestamp()) is None       # همین ساعت قبلاً فرستاده شده
assert dg.due_slot(U(11, 59), [15], U(7, 31).timestamp()) == "2026-12-18@15"   # ساعت قبلی ۱۱ تهران بود
assert dg.due_slot(U(11, 59), [15], (U(11, 31) - timedelta(days=1)).timestamp()) == "2026-12-18@15"   # دیروز همان ساعت ≠ امروز

# ---- اتصال به poll ----
class FB:
    def __init__(self, fail=None): self.sent, self.fail = [], fail
    def send_text(self, c, t, **kw):
        if self.fail: raise self.fail
        self.sent.append(t)
class Boom(Exception):
    def __init__(self, delivered): super().__init__("x"); self.delivered = delivered

saved = {k: getattr(settings, k) for k in ("DIGEST", "DIGEST_HOURS", "DIGEST_MIN_ITEMS", "SIGNATURE")}
settings.SIGNATURE = "SIG"; settings.DIGEST_MIN_ITEMS = 2
h = P.tehran_now().hour
state = State(tempfile.mkdtemp() + "/s.json")
fill = lambda: [poll.DIGEST_STORE.items.append({"t": time.time(), "imp": 4, "topic": "", "sum": f"خبر {i}"}) for i in range(3)]

settings.DIGEST = False; poll.DIGEST_STORE = G.Digest(); fill(); b = FB(); settings.DIGEST_HOURS = str(h)
asyncio.run(poll.digest_tick(b, state)); assert b.sent == []                                    # خاموش
settings.DIGEST = True
settings.DIGEST_HOURS = str((h + 5) % 24); asyncio.run(poll.digest_tick(b, state)); assert b.sent == []   # ساعتش نیست
settings.DIGEST_HOURS = str(h)
poll.DIGEST_STORE = G.Digest(); poll.DIGEST_STORE.items.append({"t": time.time(), "imp": 4, "topic": "", "sum": "تک"})
asyncio.run(poll.digest_tick(b, state)); assert b.sent == [] and not state.data["alerts"].get("digest_last")   # کم‌خبر: نمی‌فرستد و اسلات را نمی‌سوزاند
poll.DIGEST_STORE = G.Digest(); fill()
asyncio.run(poll.digest_tick(FB(fail=Boom(False)), state)); assert not state.data["alerts"].get("digest_last") and len(poll.DIGEST_STORE.items) == 3   # قطعاً نرفت ⇒ دور بعد دوباره
asyncio.run(poll.digest_tick(b, state)); assert len(b.sent) == 1 and b.sent[0].startswith("🗞") and b.sent[0].endswith("SIG")
assert state.data["alerts"].get("digest_last") and poll.DIGEST_STORE.items == []              # ثبت شد و خالی شد
poll.DIGEST_STORE = G.Digest(); fill(); asyncio.run(poll.digest_tick(b, state)); assert len(b.sent) == 1     # همان ساعت دوباره نه
# تحویل نامشخص: دوباره فرستاده نمی‌شود (اسلات ثبت می‌شود)
state.data["alerts"].pop("digest_last"); poll.DIGEST_STORE = G.Digest(); fill()
asyncio.run(poll.digest_tick(FB(fail=Boom(None)), state)); assert state.data["alerts"].get("digest_last")
# قطعی بله ⇒ نمی‌فرستد
state.data["alerts"].pop("digest_last"); poll.DIGEST_STORE = G.Digest(); fill(); poll.OUTAGE["until"] = time.monotonic() + 99
b2 = FB(); asyncio.run(poll.digest_tick(b2, state)); assert b2.sent == []; poll.OUTAGE["until"] = 0.0

# ---- forward_once: فقط پس از ارسال موفق به دایجست می‌رود، با متای همان لحظه ----
class OK:
    def send_text(self, c, t, **kw): pass
class M: media = None; file = None
settings.DIGEST = True; poll.DIGEST_STORE = G.Digest()
poll.GATE_IMP["v"] = 5; poll.STORY_META.update(n=0, fu="", of=0, topic="military", sum="حمله‌ی تازه")
poll.LEDGER = poll.outbox.NullLedger()
asyncio.run(poll.forward_once(OK(), M(), "متن کامل خبر", tempfile.mkdtemp(), True, "k1", "r1"))
assert poll.DIGEST_STORE.items and poll.DIGEST_STORE.items[0]["sum"] == "حمله‌ی تازه" and poll.DIGEST_STORE.items[0]["imp"] == 5 and poll.DIGEST_STORE.items[0]["topic"] == "military"
class Bad:
    def send_text(self, c, t, **kw): raise RuntimeError("fail")
n = len(poll.DIGEST_STORE.items)
try: asyncio.run(poll.forward_once(Bad(), M(), "متن دیگر", tempfile.mkdtemp(), True, "k2", "r2"))
except Exception: pass
assert len(poll.DIGEST_STORE.items) == n                                                        # ارسال ناموفق = وارد دایجست نمی‌شود
poll.GATE_IMP["v"] = None; poll.STORY_META.update(n=0, fu="", of=0, topic="", sum="")
poll.DIGEST_STORE = G.Digest(); asyncio.run(poll.forward_once(OK(), M(), "بدون خلاصه. جمله‌ی دوم", tempfile.mkdtemp(), True, "k3", "r3"))
assert poll.DIGEST_STORE.items[0]["sum"] == "بدون خلاصه." and poll.DIGEST_STORE.items[0]["imp"] is None   # AI نبود: جمله‌ی اول
for k, v in saved.items(): setattr(settings, k, v)
print("DIGEST OK")
