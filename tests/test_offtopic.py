import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "x"
from news_filter import is_contest, looks_promotional
import ai as A, settings, tempfile
from state import State
ST = State(tempfile.mkdtemp() + '/s.json'); ST.data.setdefault('ai', {})['nvidia'] = 0

# ---- مسابقه/کوییز/اطلاعات عمومی: باید گرفته شود
CONTEST = [
    "🎯 مسابقه اطلاعات عمومی امروز\nسوال: پایتخت استرالیا کدام شهر است؟\nالف) سیدنی ب) کانبرا ج) ملبورن د) پرت\nجواب خود را کامنت کنید",
    "سوال امروز: بلندترین رود جهان کدام است؟ پاسخ صحیح را برای ما بفرستید",
    "مسابقه‌ی اطلاعات عمومی با جایزه‌ی نقدی؛ همین حالا شرکت کنید",
    "قرعه‌کشی بزرگ ماهانه بین اعضای کانال، جایزه ویژه",
    "مسابقه فرهنگی هفتگی با جوایز ویژه",
    "Giveaway! win a prize today",
    "ایردراپ جدید ارز دیجیتال شروع شد",
    "کدام یک از شهرهای زیر پایتخت است؟\nA) پاریس B) لندن C) رم D) مادرید",
    "برندگان مسابقه مشخص شدند",
]
for t in CONTEST:
    assert is_contest(t), t

# ---- تبلیغِ واضح: باید گرفته شود
ADS = [
    "💎 پکیج آموزش ترید رایگان! همین الان از طریق لینک زیر ثبت نام کنید، ظرفیت محدود ✅🔥",
    "برای مشاوره رایگان پیام دهید @shop_ir 🌟",
    "🔥🔥🔥🎁 پیشنهاد ویژه فقط تا پایان امروز؛ بخرید و هدیه بگیرید",
    "کازینو آنلاین با بونوس ۱۰۰٪؛ همین امروز عضو شوید",
]
for t in ADS:
    assert looks_promotional(t), t

# ---- خبر واقعی: نباید دست بخورد
NEWS = [
    "تیم ملی فوتبال ایران در مسابقه‌ی دیشب عراق را شکست داد و برنده شد",
    "وزیر اقتصاد: ثبت‌نام وام ازدواج از فردا آغاز می‌شود",
    "رئیس‌جمهور در پاسخ به سوال خبرنگاران گفت مذاکرات ادامه دارد",
    "قرعه‌کشی مرحله‌ی گروهی جام جهانی انجام شد",
    "قیمت دلار امروز با ۲ درصد افزایش به ۶۰ هزار تومان رسید",
    "سخنگوی دولت: بسته‌ی حمایتی جدید برای مشاغل اعلام شد",
    "حمله پهپادی به یک پایگاه نظامی؛ ۳ نفر کشته شدند",
    "بنزین رایگان برای آسیب‌دیدگان سیل در این استان توزیع می‌شود",
    "نتایج نظرسنجی جدید: ۴۰ درصد مردم به دولت اعتماد دارند",
    "الف) نخست‌وزیر ب) وزیر خارجه هر دو در نشست حاضر بودند",
]
for t in NEWS:
    assert not is_contest(t), ("contest FP", t)
    assert not looks_promotional(t), ("promo FP", t)

# ---- پرامپت‌ها: موضوع کانال و تعریف بی‌ربط در تحلیل‌گر و دروازه
seen = []
A.Provider._run = lambda self, prompt: (seen.append(prompt), (200, {"banned": False, "ad": False, "importance": 4}))[1]
p = A.Nvidia("k"); p.ok = True
p.gate("متن", ["x"], ST); p.analyze("متن", [], ["x"], ST)
assert len(seen) == 2
for pr in seen:
    assert settings.CHANNEL_TOPIC in pr and "contests" in pr and "newsworthy=false" in pr and "quizzes" in pr, pr[:300]
assert "{topic}" not in A.ANALYST_PROMPT and "{topic}" not in A.GATE_PROMPT                 # قالب‌ها بدون تغییر
os.environ["CHANNEL_TOPIC"] = "football news"
import importlib; importlib.reload(settings)
seen.clear(); p.gate("متن", ["x"], ST); assert "football news" in seen[0]
print("test_offtopic OK")
