import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["TG_API_HASH"] = "x"
import poll, settings
from cleaner import clean_message

cm = lambda t: clean_message(t, None, [], [])
BODY = "گزارش در نیویورک تایمز:\n\nاداره ترامپ ممکن است ماه آینده یک عملیات نظامی علیه یک گروه خاص را آغاز کند، با هدف سرنگونی حکومت در آن کشور"

# ---- برچسبِ چسبیده به انتهای همان خط (نمونه‌ی واقعی)
for tail in ("/🚨کانال 🚨", " /🚨کانال 🚨", "/ 🚨کانال🚨", '"🚨کانال 🚨', "|🚨کانال 🚨", " 🚨کانال 🚨", "/کانال"):
    assert cm(BODY + tail) == BODY, repr(tail)
assert cm(BODY + "/🚨کانال 🚨\n\n🚨کانال 🚨") == BODY            # چند برچسب پشت‌سرهم
# ---- خبر واقعی دست نمی‌خورد
for real in ("عبور کشتی‌ها از کانال", "کانال سوئز بسته شد", "ترامپ درباره کانال پاناما هشدار داد", "او به کانال 🚨 اشاره کرد"):
    assert cm(real) == real, real

# ---- تکراری: بدون نظر دوم، فقط با تأییدِ شباهتِ معنایی حذف می‌شود
assert poll.veto_confirmed("duplicate", None) is False and poll.veto_confirmed("story_followup", None) is False   # رفتار قبلی
assert poll.veto_confirmed("duplicate", None, 0.79) is False
assert poll.veto_confirmed("duplicate", None, settings.DUP_SOLO_SIM) is True
assert poll.veto_confirmed("story_followup", None, 0.95) is True
assert poll.veto_confirmed("ai_ad", None, None) is True and poll.veto_confirmed("not_newsworthy", None) is True

# ---- پیام بی‌ربط (غیرخبری)
base = {"importance": 5, "banned": False, "ad": False, "newsworthy": True, "same_event_as": 0, "adds_new_info": False}
assert poll.analysis_verdict(base) is None
assert poll.analysis_verdict(dict(base, newsworthy=False)) == "not_newsworthy"
assert poll.veto_confirmed("not_newsworthy", dict(base, newsworthy=False)) is True
assert poll.veto_confirmed("not_newsworthy", base) is False              # نظر دوم مخالف: ارسال
settings.DROP_NOT_NEWSWORTHY = False
assert poll.analysis_verdict(dict(base, newsworthy=False)) is None
settings.DROP_NOT_NEWSWORTHY = True

# ---- _solo_sim فقط وقتی با همان olds محاسبه شده
poll.SEM.update({"c": 0.9, "olds": ["الف"]})
assert poll._solo_sim(["الف"]) == 0.9 and poll._solo_sim(["ب"]) is None and poll._solo_sim([]) is None
poll.SEM["c"] = None; assert poll._solo_sim(["الف"]) is None
print("test_dedupe_primary OK")
