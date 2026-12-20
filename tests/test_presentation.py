"""ظاهر پیام برای کاربر: برچسب اهمیت، تحول تازه، هشتگ، خلاصه، ساعت سکوت + اتصال به poll.forward و بله."""
import asyncio, os, sys, tempfile
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import ai, poll, presentation as P, settings
settings.RICH_MODE = False      # این تست قالبِ ساده‌ی پیام را می‌سنجد؛ Rich Render مستقل در tests/test_render.py تست می‌شود
import bale_client
from bale_client import BaleClient, BaleError

# ---- کلیدهای موضوع در پرامپت و ماژول ظاهر یکی‌اند ----
assert tuple(ai._TOPIC_KEYS.split("|")) == P.TOPIC_KEYS
# ---- پرامپت: خاموش = دقیقاً مثل قبل؛ روشن = فیلد topic با شماره‌ی درست و قالب‌پذیر ----
assert ai.analyst_prompt(False, False) == ai.ANALYST_PROMPT
p8 = ai.analyst_prompt(False, True); assert "8. topic:" in p8 and '"topic":' in p8; p8.format(terms="x")
p10 = ai.analyst_prompt(True, True); assert "9. follow_up" in p10 and "10. topic:" in p10 and p10.index("10. topic:") > p10.index("9. follow_up"); p10.format(terms="x")
# ---- اعتبارسنجی خروجی: topic نامعتبر کل پاسخ را باطل نمی‌کند ----
base = {"banned": False, "ad": False, "newsworthy": True, "adds_new_info": True, "importance": 4, "same_event_as": 0}
assert ai._analysis({**base, "topic": "Economy"}, 0)["topic"] == "economy"
assert ai._analysis({**base, "topic": "<script>"}, 0)["topic"] == "" and ai._analysis(base, 0)["topic"] == ""

# ---- badge ----
assert P.badge(5) == "🔴 فوری" and P.badge(4) == "🟠 مهم" and P.badge(3) == "⚪️" and P.badge(1) == "⚪️"
assert P.badge(None) == "" and P.badge(True) == "" and P.badge(9) == ""     # نامشخص = بدون برچسب

# ---- decorate ----
D = lambda **k: {"imp": 5, "fu": "", "of": 0, "topic": "", "sum": "", **k}
kw = dict(badge_on=True, story_on=True, topic_on=True, tldr_min=0)
assert P.decorate("متن خبر", D(), **kw) == "🔴 فوری\n\nمتن خبر"
assert P.decorate("متن خبر", D(topic="economy"), **kw) == "🔴 فوری\n\nمتن خبر\n\n#اقتصاد"
assert P.decorate("متن", D(topic="science"), **kw).endswith("#علم_و_فناوری")
assert P.decorate("x", D(of=2, fu="development", imp=4), **kw).startswith("🟠 مهم · 🔄 تحول تازه\n\n")
assert "تحول" not in P.decorate("x", D(of=2, fu="repeat"), **kw) and "تحول" not in P.decorate("x", D(of=0, fu="development"), **kw)
assert P.decorate("متن", None, **kw) == "متن" and P.decorate("", D(), **kw) == ""
assert P.decorate("متن", D(), badge_on=False, story_on=False, topic_on=False) == "متن"     # همه خاموش = دست‌نخورده
long = "ا" * 700
t = P.decorate(long, D(sum="خلاصه‌ی رویداد"), tldr_min=600, badge_on=True)
assert t == "🔴 فوری\n\n📝 خلاصه‌ی رویداد\n\n" + long                         # HEADER_GAP: بعد از سربرگ دقیقاً یک خط خالی
assert "📝" not in P.decorate("کوتاه", D(sum="خلاصه"), tldr_min=600)                          # کوتاه = بدون TL;DR
assert "📝" not in P.decorate("این متن شامل خلاصه‌ی رویداد است" + "ا" * 700, D(sum="خلاصه‌ی رویداد"), tldr_min=600)   # خلاصه‌ی تکراری اضافه نمی‌شود
assert P.decorate("a #اقتصاد b", D(topic="economy"), topic_on=True).count("#اقتصاد") == 1

# ---- ساعت سکوت (وقت تهران = UTC+3:30) ----
U = lambda h, m=0: datetime(2026, 12, 18, h, m, tzinfo=timezone.utc)
assert P.parse_hours("23-7") == (23, 7) and P.parse_hours("") is None and P.parse_hours("5-5") is None and P.parse_hours("x") is None and P.parse_hours("25-3") is None
assert P.is_quiet(U(21, 0), "23-7", 4) is True          # ۲۴:۳۰ تهران
assert P.is_quiet(U(2, 0), "23-7", 3) is True           # ۵:۳۰ تهران
assert P.is_quiet(U(4, 0), "23-7", 3) is False          # ۷:۳۰ تهران: بیرون بازه
assert P.is_quiet(U(10, 0), "23-7", 3) is False
assert P.is_quiet(U(21, 0), "23-7", 5) is False          # اهمیت ۵ همیشه با صدا
assert P.is_quiet(U(21, 0), "23-7", None) is True        # نامشخص = بی‌صدا
assert P.is_quiet(U(21, 0), "", 3) is False
assert P.is_quiet(U(0, 0), "1-5", 3) is True and P.is_quiet(U(8, 0), "1-5", 3) is False and P.is_quiet(U(2, 0), "1-5", 3) is False   # بازه‌ی بدون عبور از نیمه‌شب: ۳:۳۰ تهران داخل؛ ۱۱:۳۰ و ۵:۳۰ بیرون

# ---- اتصال به poll.forward ----
class RB:
    def __init__(self): self.calls = []
    def send_text(self, c, t, **kw): self.calls.append(("t", t, kw))
    def send_media(self, c, p, cap, k, **kw): self.calls.append(("m", cap, kw))
class OldRB:                                       # کلاینت قدیمی بدون silent: نباید kwarg اضافه دریافت کند
    def __init__(self): self.t = []
    def send_text(self, c, t): self.t.append(t)
def fw(b, text, deco): asyncio.run(poll.forward(b, type("M", (), {"media": None, "file": None})(), text, tempfile.mkdtemp(), text_only=True, deco=deco))

saved = {k: getattr(settings, k) for k in ("BADGE", "STORY_LABEL", "TOPIC_TAGS", "TLDR_MIN_CHARS", "QUIET_HOURS", "SIGNATURE")}
settings.SIGNATURE = "SIG"
for k in ("BADGE", "STORY_LABEL", "TOPIC_TAGS"): setattr(settings, k, True)
b = RB(); fw(b, "خبر مهم", {"imp": 5, "fu": "", "of": 0, "topic": "economy", "sum": ""})
assert b.calls[0][1] == "🔴 فوری\n\nخبر مهم\n\n#اقتصاد\n\nSIG" and b.calls[0][2] == {}      # امضا آخر می‌ماند؛ ساعت سکوت خاموش = بدون silent
b = OldRB(); fw(b, "خبر", {"imp": 4, "fu": "", "of": 0, "topic": "", "sum": ""}); assert b.t == ["🟠 مهم\n\nخبر\n\nSIG"]
for k in ("BADGE", "STORY_LABEL", "TOPIC_TAGS"): setattr(settings, k, False)
b = OldRB(); fw(b, "خبر", {"imp": 4, "fu": "", "of": 0, "topic": "economy", "sum": ""}); assert b.t == ["خبر\n\nSIG"]     # همه خاموش = مثل قبل
b = OldRB(); fw(b, "خبر", None); assert b.t == ["خبر\n\nSIG"]                                # بدون deco (مسیر قدیمی)
# ساعت سکوت: همیشه-سکوت (بازه‌ی ۲۴ساعته با شروع/پایان نزدیک) را با ساعت فعلیِ تهران می‌سازیم
h = P.tehran_now().hour; settings.QUIET_HOURS = f"{h}-{(h + 2) % 24}"
b = RB(); fw(b, "خبر", {"imp": 3, "fu": "", "of": 0, "topic": "", "sum": ""}); assert b.calls[0][2] == {"silent": True}
b = RB(); fw(b, "خبر", {"imp": 5, "fu": "", "of": 0, "topic": "", "sum": ""}); assert b.calls[0][2] == {}
for k, v in saved.items(): setattr(settings, k, v)

# ---- snapshot: متای هم‌زمان؛ topic نامعتبر حذف می‌شود ----
sm = {"fu": "development", "of": 2, "topic": "bogus", "sum": " s "}
assert P.snapshot(4, sm) == {"imp": 4, "fu": "development", "of": 2, "topic": "", "sum": "s"}
assert poll.STORY_META["topic"] == "" and poll.STORY_META["sum"] == ""

# ---- BaleClient: silent با بازگشت امن ----
class Resp:
    def __init__(self, ok=True, status=200): self.ok, self.status_code = ok, status
    def raise_for_status(self):
        if self.status_code >= 400:
            import requests; e = requests.HTTPError(); e.response = self; raise e
    def json(self): return {"ok": self.ok, "result": {"message_id": 1}}
class Sess:
    def __init__(self, behaviors): self.b, self.calls = list(behaviors), []
    def post(self, url, data=None, files=None, timeout=0):
        self.calls.append(dict(data or {})); r = self.b.pop(0) if self.b else Resp()
        return r
c = BaleClient("T"); c.session = Sess([Resp()])
c.send_text("@x", "hi", silent=True); assert c.session.calls == [{"chat_id": "@x", "text": "hi", "disable_notification": "true"}]
c = BaleClient("T"); c.session = Sess([Resp()]); c.send_text("@x", "hi"); assert "disable_notification" not in c.session.calls[0]   # silent پیش‌فرض نیست
c = BaleClient("T"); c.session = Sess([Resp(ok=False), Resp()])                # بله پارامتر را رد کرد (delivered=False) ⇒ یک‌بار بدون آن
c.send_text("@x", "hi", silent=True); assert len(c.session.calls) == 2 and "disable_notification" not in c.session.calls[1] and c._silent_ok is False
c.session = Sess([Resp()]); c.send_text("@x", "again", silent=True); assert "disable_notification" not in c.session.calls[0]    # دیگر امتحان نمی‌شود
c = BaleClient("T"); c.session = Sess([Resp(status=504)])                       # تحویل نامشخص ⇒ هرگز دوباره فرستاده نمی‌شود
try: c.send_text("@x", "hi", silent=True); raise SystemExit("باید خطا می‌داد")
except BaleError as e: assert e.delivered is None and len(c.session.calls) == 1
print("PRESENTATION OK")
