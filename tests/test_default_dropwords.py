import importlib.util, os, sys
ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, ROOT)
from news_filter import has_dropword

# نسخه‌ی «مستقل» از settings با محیطِ تمیز: تست‌های دیگر در همان پروسه DROP_WORDS=x می‌گذارند و ماژولِ مشترک کش می‌شود؛
# بارگذاریِ مستقل، تست را از ترتیبِ اجرا مستقل می‌کند و ماژولِ مشترک را دست نمی‌زند.
_SAVED = {k: os.environ.pop(k, None) for k in ("DROP_WORDS", "DROP_WORDS_EXTRA")}
def fresh_settings(**env):
    for k in ("DROP_WORDS", "DROP_WORDS_EXTRA"): os.environ.pop(k, None)
    os.environ.update(env)
    spec = importlib.util.spec_from_file_location("settings_fresh_for_test", os.path.join(ROOT, "settings.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
settings = fresh_settings()

WANT = ["پهلوی", "بی بی", "بی‌بی", "اتاق", "کیر", "رایگان", "عجب", "بدو", "آرایش", "شاه",
        "نیوشا صارمی", "حضرت", "اعلی", "شاهزاده"]
for w in WANT:
    assert w in settings.DROP_WORDS, w
    assert has_dropword(f"خبر فوری: {w} در بیانیه‌ای گفت", settings.DROP_WORDS), w
assert len(settings.DROP_WORDS) == len(set(settings.DROP_WORDS))
for t in ["شاهزاده رضا پهلوی", "گزارش بی‌بی‌سی", "به نقل از بی بی سی فارسی", "نیوشا  صارمی حاضر شد", "حضرت علی", "مقام اعلی", "اتاق فکر"]:
    assert has_dropword(t, settings.DROP_WORDS), t
# تطبیق واژه‌ی کامل: شهر/واژه‌های مشابه سالم می‌مانند
for t in ["شاهرود و شاهین‌شهر و شاهدان", "خبر فوری از سپاه پاسداران", "قیمت دلار و سکه امروز", "بدون تغییر و اتاقک", "عجیب و آرایشگاه", "کیرکوک"]:
    assert not has_dropword(t, settings.DROP_WORDS), t
# با Secret هم ادغام و بی‌تکرار می‌شود
merged = fresh_settings(DROP_WORDS="شاه\nکلمه‌ی تازه")
assert merged.DROP_WORDS.count("شاه") == 1 and "کلمه‌ی تازه" in merged.DROP_WORDS and "شاهزاده" in merged.DROP_WORDS
for k, v in _SAVED.items():                                   # محیط را همان‌طور که بود برمی‌گردانیم
    os.environ.pop(k, None)
    if v is not None: os.environ[k] = v
print("DEFAULT DROPWORDS OK", len(settings.DROP_WORDS))
