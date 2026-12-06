import asyncio, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import tail_learn as TL
from state import State

os.environ.pop("TAIL_LEARN", None); os.environ.pop("TAIL_LEARN_MIN", None)
def mk(): return State(os.path.join(tempfile.mkdtemp(), "s.json"))
SIG = "[تحویل با تأخیر از طریق ویژه‌نامه‌ی ۱۲۰ ثانیه‌ای]"                      # امضای واقع‌نما (با عدد)
NOW = 1_000_000.0
def feed(st, src, body, sig=SIG, now=NOW): return TL.process(st, src, f"{body}\n\n{sig}", now)

# ---- بعد از «۳ پیامِ متفاوت» یاد می‌گیرد؛ دو پیام اول نشت می‌کنند (و مستند است)
st = mk()
outs = [feed(st, "srcA", f"خبر شماره {i} درباره‌ی رویدادی مهم در شهر") for i in range(1, 6)]
assert [o[1] for o in outs] == [0, 0, 1, 1, 1], [o[1] for o in outs]            # ۱–۲ نشت می‌کنند (مستند)؛ پیام ۳ یاد می‌گیرد و همان لحظه حذف می‌شود
assert outs[0][0].endswith(SIG) and outs[1][0].endswith(SIG)
assert outs[3][0] == "خبر شماره 4 درباره‌ی رویدادی مهم در شهر" and outs[4][0] == "خبر شماره 5 درباره‌ی رویدادی مهم در شهر"   # بدنه کامل، بدون امضا
# ---- پیام سوم: یاد می‌گیرد و «همان لحظه» هم حذف می‌شود (شمارش شامل خودش است)
st = mk(); a = feed(st, "s", "الف یک"); b = feed(st, "s", "ب دو"); c = feed(st, "s", "ج سه")
assert a[1] == 0 and b[1] == 0 and c[1] == 1 and c[0] == "ج سه"
# ---- عدد نرمال می‌شود: «۱۲۰ ثانیه» و «۶۰ ثانیه» یک امضاست
st = mk(); feed(st, "s", "الف", "[تأخیر ۱۲۰ ثانیه‌ای]"); feed(st, "s", "ب", "[تأخیر ۶۰ ثانیه‌ای]"); r = feed(st, "s", "ج", "[تأخیر ۹ ثانیه‌ای]")
assert r == ("ج", 1)
# ---- فقط پیام‌های «متفاوت»: یک پیامِ تکراری (چند بار ارسال) امضا نمی‌سازد
st = mk()
for _ in range(6): r = feed(st, "s", "دقیقاً همین یک خبر")
assert r[1] == 0 and r[0].endswith(SIG), "تکرارِ یک پیام امضا نیست"
# ---- جدایی منبع‌ها: امضای منبع A روی منبع B اثر ندارد
st = mk()
for i in range(4): feed(st, "A", f"بدنه {i}")
assert feed(st, "A", "بدنه تازه")[1] == 1
rb = feed(st, "B", "بدنه تازه")
assert rb[1] == 0 and rb[0].endswith(SIG)
# ---- پیام تک‌خطی هرگز امضا نمی‌شود (و حذف هم نمی‌شود)
st = mk()
for i in range(6): r = TL.process(st, "s", SIG, NOW)
assert r == (SIG, 0) and not st.data["tail_learn"]["s"]
# ---- خط‌های بلند/خبری هرگز امضا نمی‌شوند
LONG = "این یک جمله‌ی خبری بسیار بلند است که شامل بیش از چهارده واژه می‌شود و هر بار در پایان پیام آمده است چون منبع همیشه همین را می‌نویسد"
st = mk()
for i in range(6): r = feed(st, "s", f"خبر {i}", LONG)
assert r[1] == 0 and r[0].endswith(LONG)
# ---- خطِ تکراری «اول» (سرتیتر) دست نمی‌خورد؛ فقط انتها
st = mk()
for i in range(6): r = TL.process(st, "s", f"‼️ فوری | ستاد مدیریت بحران\nجزئیات شماره {i} از رویداد", NOW)
assert r[1] == 0 and r[0].startswith("‼️ فوری"), r
# حتی اگر همان خط در پیام‌های دیگرِ همین منبع «خط آخر» هم بوده و یاد گرفته شده باشد، در «ابتدای» پیام دیگر حذف نمی‌شود (فقط انتها)
st = mk(); HEAD = "‼️ فوری | ستاد مدیریت بحران"
for i in range(4): TL.process(st, "s", f"گزارش شماره {i} از رویداد\n{HEAD}", NOW)                 # این‌بار خط در «انتها» تکرار شد ⇒ یاد گرفته می‌شود
assert TL.stats(st)["learned"] >= 1
out = TL.process(st, "s", f"{HEAD}\nجزئیات تازه‌ی رویداد دیگر", NOW)
assert out[1] == 0 and out[0].startswith(HEAD), out                                              # ولی در ابتدای پیام باقی می‌ماند
out = TL.process(st, "s", f"خبر تازه\n{HEAD}", NOW)
assert out == ("خبر تازه", 1)                                                                    # در انتها حذف می‌شود (امضای یادگرفته‌شده)
# ---- حداکثر ۲ خط امضا از انتها؛ بدنه حفظ می‌شود
st = mk()
for i in range(4): TL.process(st, "s", f"بدنه {i}\n🚨\n[تأخیر ۱۲ ثانیه]\nدوستاتو خبردار کن", NOW)
out = TL.process(st, "s", "بدنه تازه\n[تأخیر ۱۲ ثانیه]\nدوستاتو خبردار کن", NOW)
assert out[0] == "بدنه تازه" and out[1] == 2
# ---- حریم خصوصی: در state فقط هش؛ هیچ متنی از امضا/بدنه
st = mk()
for i in range(5): feed(st, "srcX", f"بدنه‌ی محرمانه {i}")
dumped = json.dumps(st.data.get("tail_learn"), ensure_ascii=False)
for secret in ("تأخیر", "ویژه‌نامه", "محرمانه", "بدنه", "۱۲۰"): assert secret not in dumped, secret
assert all(len(h) == 12 for h in st.data["tail_learn"]["srcX"]) and TL.stats(st) == {"sources": 1, "learned": 1}
st.save()
# ---- ماندگاری بین اجراها: ذخیره → «شیءِ تازه از روی فایل» (قبلاً State.__init__ این کلید را بارگذاری نمی‌کرد و هر ریستارت همه‌چیز را فراموش می‌کرد)
st2 = State(st.path)
assert TL.stats(st2) == {"sources": 1, "learned": 1}, TL.stats(st2)
r = feed(st2, "srcX", "بدنه‌ی بعد از ریستارت"); assert r[1] == 1
raw = json.loads(st.path.read_text(encoding="utf-8")); raw["tail_learn"] = {"bad": "x", "srcY": {"h1": "not-a-dict", "h2": {"b": "oops"}, "h3": {"b": ["z"], "t": 1, "L": 1, "n": 3}}}
st.path.write_text(json.dumps(raw), encoding="utf-8")
assert list(State(st.path).data["tail_learn"]) == ["srcY"] and list(State(st.path).data["tail_learn"]["srcY"]) == ["h3"]        # ساختار خراب دور ریخته می‌شود، بقیه می‌ماند
# ---- فراموشی: ۱۴ روز بدون دیدن → پاک؛ سقف تعداد
st = mk()
for i in range(3): feed(st, "s", f"ب{i}")
assert TL.stats(st)["learned"] == 1
TL.process(st, "s", "بدنه‌ی جدید\nخط دیگر", NOW + 15 * 86400)
assert TL.stats(st)["learned"] == 0, "امضای ندیده‌شده پس از ۱۴ روز فراموش می‌شود"
st = mk()
for i in range(80): TL.process(st, "s", f"بدنه\nامضای یکتای شماره {i} اینجا", NOW + i)
assert len(st.data["tail_learn"]["s"]) <= TL.MAX_PER_SRC
# امضای «یادگرفته‌شده» در برابر هرس جان سالم به در می‌برد
st = mk()
for i in range(3): feed(st, "s", f"ب{i}")
for i in range(60): TL.process(st, "s", f"بدنه\nخط یکتای {i} است", NOW + i)
assert feed(st, "s", "تازه", now=NOW + 100)[1] == 1
# ---- خاموش/حداقل قابل‌تنظیم
os.environ["TAIL_LEARN"] = "off"; st = mk()
for i in range(6): r = feed(st, "s", f"خبر {i}")
assert r[1] == 0 and "tail_learn" not in st.data
os.environ["TAIL_LEARN"] = "on"; os.environ["TAIL_LEARN_MIN"] = "5"; st = mk()
res = [feed(st, "s", f"خبر {i}")[1] for i in range(7)]
assert res == [0, 0, 0, 0, 1, 1, 1], res
os.environ["TAIL_LEARN_MIN"] = "bogus"; assert TL.min_bodies() == 3
os.environ.pop("TAIL_LEARN", None); os.environ.pop("TAIL_LEARN_MIN", None)
# ---- ورودی‌های مرزی بدون خطا
st = mk(); assert TL.process(st, "s", "", NOW) == ("", 0) and TL.process(st, "", "x\ny", NOW) == ("x\ny", 0) and TL.process(st, "s", None, NOW) == (None, 0)

# ================= مسیر کامل poll =================
import poll, settings
class Msg:
    def __init__(s, i, t): s.id = i; s.message = t; s.media = None; s.file = None
class Ent: id = 41; title = "Chan"; username = "c"
class FC:
    def __init__(s, m): s.m = m
    async def get_messages(s, e, limit=1): return sorted(s.m, key=lambda x: -x.id)[:limit]
    def iter_messages(s, e, min_id=0, reverse=True, limit=100):
        async def g():
            for x in sorted(s.m, key=lambda x: x.id):
                if x.id > min_id: yield x
        return g()
class FB:
    def __init__(s): s.sent = []
    def send_text(s, c, t): s.sent.append(t)
_S = (poll.AIC, dict(poll.ANALYST), dict(poll.SEM), dict(poll.STATS), settings.MAX_PER_HOUR, dict(poll.OUTAGE)); poll.AIC = None; poll.SEM["mode"] = "off"; settings.MAX_PER_HOUR = 0
poll.OUTAGE.update({"until": 0.0, "step": 0, "since": 0.0})      # تستِ دیگری در همین پروسه (supa_hooks) قطعیِ بله را شبیه‌سازی و رها می‌کند؛ این تست به ترتیبِ اجرا اتکا نکند
st = mk(); b = FB(); msgs = [Msg(1, "قدیمی")]; c = FC(msgs)
run = lambda: asyncio.run(poll.process_source(c, b, st, Ent(), tempfile.mkdtemp()))
run()
foot = "🛰 ویژه‌نامه‌ی شبانه‌روزی خبر ۲۴"       # امضایی که هیچ الگوی داخلی نمی‌گیرد؛ فقط یادگیریِ خودکار باید حذفش کند
news = ["فوری: انفجار در اهواز ۳ مصدوم", "فوری: حادثه رانندگی در شیراز ۵ کشته", "فوری: آتش‌سوزی در کرج مهار شد", "فوری: زلزله ۴.۱ ریشتری در کرمان", "فوری: بارش برف در تبریز ادامه دارد"]
for i, n in enumerate(news): msgs.append(Msg(i + 2, n + "\n\n" + foot)); run()
assert len(b.sent) == 5
with_foot = [m for m in b.sent if "ویژه‌نامه" in m]
assert len(with_foot) == 2 and "ویژه‌نامه" in b.sent[0] and "ویژه‌نامه" in b.sent[1] and all("ویژه‌نامه" not in b.sent[i] for i in (2, 3, 4)), b.sent       # دو پیام اول نشت (مستند)؛ از سوم به بعد حذف
assert poll.STATS.get("tail_learned_strip", 0) == 3
poll.AIC, an_, sem_, st_, settings.MAX_PER_HOUR, out_ = _S
for d, v in ((poll.ANALYST, an_), (poll.SEM, sem_), (poll.STATS, st_), (poll.OUTAGE, out_)): d.clear(); d.update(v)
print("tail learn tests ok")
