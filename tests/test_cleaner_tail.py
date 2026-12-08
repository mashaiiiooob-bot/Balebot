import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import cleaner, settings
from cleaner import clean_message, clean_text, strip_promo_tail

BAIT = "اولین چنلی که خبر تعطیلی رو میذاره❤️👇"
cm = lambda t: clean_message(t, None, [], [])

# ---- نمونه‌های واقعیِ تولید (پیام‌هایی که ارسال شدند)
assert cm("بقیه تا آخر هفته تعطیلن و میخوابن 💤\n\n" + BAIT) == "بقیه تا آخر هفته تعطیلن و میخوابن 💤"
assert cm('استاندار زنجان با ماشین زده به نماینده مبارکه\n\n"🚨کانال 🚨') == "استاندار زنجان با ماشین زده به نماینده مبارکه"
assert cm("🔹 تاکنون تصمیمی برای تعطیلی دانشگاه‌ها اعلام نشده است.\n\n" + BAIT).endswith("اعلام نشده است.")
# ---- چند خطِ تبلیغاتی پشت‌سرهم؛ فقط انتها
assert cm("خبر اصلی\n\n🚨کانال 🚨\n" + BAIT) == "خبر اصلی"
# ---- کل پیام فقط تبلیغ: خالی (در poll به «emptied_by_cleaner» رد می‌شود)
assert cm(BAIT) == "" and cm("🚨کانال 🚨") == "" and cm("🚨کانال 🚨\n" + BAIT) == ""
# ---- خبر واقعی هرگز حذف نمی‌شود (جدولِ مرزی؛ خطای اولیه‌ی الگوی «عضو/دنبال + اشاره‌گر» که خبر واقعی را حذف می‌کرد همین‌جا گرفته می‌شود)
KEEP = ["🔴 فوری: کانال سوئز بسته شد 👇", "وای نت: کانال ۱۲ گزارش داد که نتانیاهو ...", "کانال دیپلماتیک ایران و عمان فعال شد",
        "شبکه‌ی تلویزیونی چنل ۴ بریتانیا گزارش داد", "اولین کانال گفت‌وگوی مستقیم میان دو کشور برقرار شد",
        "مسیر عضو شدن ایران در سازمان همکاری شانگهای 👇", "ایران عضو دائم شانگهای شد 👇", "عضو دائم شورای امنیت شدن ایران 👇",
        "نتانیاهو: دنبال جنگ نیستیم 👇", "جزئیات بیشتر را از دنبال کردن این لینک ببینید 👇", "او فالو کردن این صفحه را توصیه کرد 👇",
        "گزارش کامل 👇", "ایران به بریکس پیوست 👇"]
for real in KEEP:
    assert cm("متن خبر\n" + real) == "متن خبر\n" + real, real
STRIP = ["عضو شوید 👇", "عضو کانال شوید👇", "عضو کانال ما شوید 👇", "لایک و فالو کنید 👆", "لایک کنید 👇", "Join us 👇", "Subscribe 👇",
         "عضویت در کانال 👇", "برای دریافت اخبار عضو شوید 👇", BAIT, "🚨کانال 🚨", '"🚨کانال 🚨']
for promo in STRIP:
    assert cm("متن خبر\n" + promo) == "متن خبر", promo
# ---- فقط «خط‌های آخر»؛ خطِ تبلیغاتی وسط یا اول متن دست نمی‌خورد
assert BAIT in cm(BAIT + "\nمتن خبر مهم"), "promo line at the top must stay (only tail is stripped)"
assert BAIT in cm("الف\n" + BAIT + "\nخبر پایانی که ربطی ندارد"), "middle line must stay"
# ---- سقف ۴ خط (محافظ در برابر حذف بی‌پایان)
assert cm("خبر\n" + "\n".join(["🚨کانال 🚨"] * 6)).count("کانال") == 2
# ---- ي/ك عربی نرمال می‌شود
assert cm("خبر\nاولین چنلي که خبر تعطیلي رو میذاره👇") == "خبر"
# ---- فراخوان با اشاره‌گر
assert cm("خبر\nعضو کانال ما شوید 👇") == "خبر" and cm("خبر\nلایک و فالو کنید 👆") == "خبر" and cm("خبر\nJoin us 👇") == "خبر"
assert cm("خبر\nعضو کانال ما شوید") == "خبر\nعضو کانال ما شوید"                      # بدون اشاره‌گر: دست نمی‌خورد (الگوی تنگ)
# ---- clean_text مستقیم هم همین را اعمال می‌کند (مثلاً dup_audit)
assert clean_text("خبر\n" + BAIT) == "خبر"
assert strip_promo_tail("") == "" and strip_promo_tail(None) == ""

# ---- یادداشتِ بازنشر «وسطِ» پیام (قالب: متنِ اصلی ← [یادداشت] ← برچسبِ ترجمه ← ترجمه‌ی فارسی)؛ از تولید: ۲۹ از ۵۹ پیامِ یک منبع دقیقاً این‌طور بود
MID = ("11:14 Local time / 0744Z\nMissile launch from Nariman, Qeshm, toward the Persian Gulf.\nHormozgan Province, Iran\n\n"
       "[Delayed Post via SomeService · 120-second delay]\n\nترجمه خودکار فارسی\n\n۱۱:۱۴ به وقت محلی / 0744Z\nشلیک موشک از نریمان، قشم")
out = cm(MID)
assert "via" not in out.lower() and "SomeService" not in out and "ترجمه خودکار" not in out and "120-second" not in out, out
assert out.startswith("11:14 Local time") and out.endswith("شلیک موشک از نریمان، قشم") and "Hormozgan Province, Iran" in out and "\n\n\n" not in out   # محتوا کامل و بدون فاصله‌ی اضافه
for note in ("[Delayed Post via X · 120-second delay]", "[Posted with delay via X]", "[پست با تأخیر از طریق سرویس · تأخیر ۱۲۰ ثانیه‌ای]", "[انتشار از طریق X]", "[  Via X  ]"):
    assert cm("بالا\n" + note + "\nپایین") == "بالا\nپایین", note                                              # وسط
    assert cm("بالا\n\n" + note) == "بالا" and cm(note + "\nپایین") == "پایین", note                       # انتها و ابتدا
for label in ("ترجمه خودکار فارسی", "ترجمه ماشینی", "ترجمه خودکار", "Auto translated", "auto-translation", "🔤 ترجمه خودکار فارسی", "ترجمه‌خودکار"):
    assert cm("الف\n" + label + "\nب") == "الف\nب", label
# مثبت کاذب: خبر واقعی هرگز حذف نمی‌شود
for real in ("[ویدئو] حمله به پایگاه", "[فوری] تأخیر در پروازها", "[1] طبق گزارش از طریق منابع محلی", "پرواز از طریق ترکیه انجام شد", "گزارش از طریق خبرنگار ما در تهران",
             "او via ایمیل پیام داد", "[Reuters] قیمت نفت بالا رفت", "ترجمه‌ی این قطعنامه به فارسی منتشر شد", "ترجمه خودکار فارسی در گوگل بهتر شده است", "[توضیح: عکس از آرشیو است]",
             "رد پیام از طریق [سامانه] بررسی شد"):
    assert cm("خبر\n" + real + "\nادامه") == "خبر\n" + real + "\nادامه", real
assert cm("الف\nترجمه‌ی خودکار\nب") == "الف\nترجمه‌ی خودکار\nب"                                              # شکلِ «ترجمه‌ی ...» مرزِ شناخته‌شده؛ برچسبِ واقعیِ منبع نیست و عمداً دست‌نخورده می‌ماند
assert cm("[Delayed Post via X]") == "" and cm("ترجمه خودکار فارسی") == ""                                      # کل پیام فقط همین: تهی (رد می‌شود)

# ---- الگوهای اضافه‌ی کاربر (TAIL_PATTERNS): عبارتی که الگوهای داخلی نمی‌گیرند
ODD = "ما را در اینستاگرام دنبال کنید"
assert cm("خبر\n" + ODD) == "خبر\n" + ODD                                                  # بدون الگوی کاربر: دست‌نخورده
orig = list(settings.TAIL_PATTERNS)
settings.TAIL_PATTERNS[:] = [r"^ما را در", r"([unclosed"]                                    # یکی معتبر، یکی نامعتبر
assert cm("خبر\n" + ODD) == "خبر" and cm("خبر") == "خبر"                                      # regex نامعتبر نمی‌ترکاند
settings.TAIL_PATTERNS[:] = orig
assert cm("خبر\n" + ODD) == "خبر\n" + ODD                                                  # برگشت: دیگر حذف نمی‌شود
# الگوهای داخلیِ تازه (عمومی؛ بدون نامِ منبع)
for promo in ("[پست با تأخیر از طریق سرویس ۱۲۰ ثانیه‌ای]", "[انتشار با تاخیر ۶۰ ثانیه‌ای]", "💊دوستاتو خبردار کن", "💊دوستای خوزستانیتو خبردار کن",
              "🔗 کانال رسمی اسپورت:👇", "📌کانال رسمی ما:", "کانال اختصاصی ما", "🤖 Discover 🤝 Instagram • YouTube • 𝕏 Media Downloader.", "📌 برای مشاهده ویدیو:"):
    assert cm("متن خبر\n" + promo) == "متن خبر", promo
for real in ("نتیجه‌ی نهایی این بود که ایران پیروز شد", "او گفت: «ما آماده‌ایم»", "کانال دیپلماتیک ایران و عمان فعال شد", "[ویدئو] حمله به پایگاه", "[به نقل از رویترز] قیمت نفت بالا رفت",
             "وزیر گفت:", ):
    out = cm("متن خبر\n" + real)
    if real == "وزیر گفت:": assert out == "متن خبر", "خطِ آخر که با «:» تمام شود برچسبِ بی‌محتواست"   # ثبت‌شده: چنین خطی هرگز محتوای خبر نیست
    else: assert out == "متن خبر\n" + real, real
# لینک‌ها: همه حذف می‌شوند (هویتِ منبع)؛ خطِ فقط-لینک کلاً می‌رود؛ عدد اعشاری و واژه‌ی عادی دست‌نخورده
assert cm("خبر مهم https://example.org/incidents/abc ادامه") == "خبر مهم ادامه"
assert cm("خبر\nhttps://example.org/x") == "خبر" and cm("خبر\nwww.site.ir/a/b") == "خبر" and cm("خبر\nsite.ir/path") == "خبر"
assert cm("زلزله ۵.۲ ریشتری و دمای 3.5 درجه") == "زلزله ۵.۲ ریشتری و دمای 3.5 درجه"
settings.STRIP_URLS = False
assert "example.org" in cm("خبر https://example.org/x ادامه")                                 # خاموش‌کردن
settings.STRIP_URLS = True

# ---- مسیر کامل poll: پیام با دُم تبلیغاتی ارسال می‌شود ولی بدون دُم؛ و پیامِ فقط-تبلیغ رد می‌شود
import poll
from state import State
class Msg:
    def __init__(s, i, t): s.id = i; s.message = t; s.media = None; s.file = None
class Ent: id = 99; title = "Chan"; username = "c"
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
_S = (poll.AIC, dict(poll.ANALYST), dict(poll.SEM), dict(poll.STATS), settings.MAX_PER_HOUR); poll.AIC = None; poll.SEM["mode"] = "off"; settings.MAX_PER_HOUR = 0
st = State(tempfile.mkdtemp() + "/s.json"); b = FB(); msgs = [Msg(1, "قدیمی")]; c = FC(msgs)
run = lambda: asyncio.run(poll.process_source(c, b, st, Ent(), tempfile.mkdtemp()))
run(); before = poll.STATS["emptied_by_cleaner"]
msgs.append(Msg(2, "فوری: مدارس استان خوزستان فردا غیرحضوری شد\n\n" + BAIT)); run()
msgs.append(Msg(3, BAIT)); run()
assert len(b.sent) == 1 and "خوزستان" in b.sent[0] and "چنلی" not in b.sent[0] and "👇" not in b.sent[0], b.sent
assert poll.STATS["emptied_by_cleaner"] == before + 1                                                          # پیامِ فقط-تبلیغ: تهی‌شده و رد
poll.AIC, an_, sem_, st_, settings.MAX_PER_HOUR = _S
for d, v in ((poll.ANALYST, an_), (poll.SEM, sem_), (poll.STATS, st_)): d.clear(); d.update(v)
print("cleaner tail tests ok")
