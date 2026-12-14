import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
for k in ("DROP_WORDS", "DROP_WORDS_EXTRA"): os.environ.pop(k, None)
import settings, poll
from news_filter import has_dropword
from state import State
W = settings.DROP_WORDS

# ---- دو پست واقعیِ بازیِ «چالش دو گزینه‌ای» (کانال Bale_Dr) باید کامل از classify رد شوند
POST1 = """𝗗𝗥 𝗕𝗔𝗟𝗘 𝗡𝗘𝗪𝗦 | اخبار جنگ و تعطیلی:
پایه بازی چالش دو گزینه ای هستی؟🤓
🤖موضوع: 🔠 زبان انگلیسی

⚖️قوانین بازی👇

⁉️ تعداد سوالات: ۸
⏱ زمان پاسخ دهی هر سوال: ۲۰ ثانیه
🤯 سطح سوالات: درهم
📺 نمایش درستی پاسخ ها: ✅
👊کی پایست؟ (بروز رسانی هر۱۰ثانیه)
‏🥷 ‌Nikoo ॐ پایست!
‏🥷 €¶m پایست!
‏🥷 •𝑨 𝑴 𝑰 𝑹• پایست!
‏🥷 🦕 随便 پایست!
‏🥷 ◆❏ғᴀᴛᴇᴍᴇ پایست!

✍️  F16

⚔️ @Bale_Dr"""
POST2 = """پایه بازی چالش دو گزینه ای هستی؟🤓
🤖موضوع: 🔬 علوم تجربی و پزشکی

⚖️قوانین بازی👇

⁉️ تعداد سوالات: ۸
⏱ زمان پاسخ دهی هر سوال: ۲۰ ثانیه
🤯 سطح سوالات: درهم
📺 نمایش درستی پاسخ ها: ✅
👊کی پایست؟ (بروز رسانی هر۵ثانیه)

‏

✍️  F16

⚔️ @Bale_Dr"""
ST = State(tempfile.mkdtemp() + "/s.json")
settings.DROP_WORDS[:] = W
poll.AIC = None
for p in (POST1, POST2, "𝗗𝗥 𝗕𝗔𝗟𝗘 𝗡𝗘𝗪𝗦 | اخبار جنگ و تعطیلی:\nخبر فوری\n⚔️ @Bale_Dr"):
    assert has_dropword(p, W), p[:40]
    assert poll.classify(p, p, ST)[0] is not None, p[:40]                    # هر دلیلی که باشد ارسال نمی‌شود
for p in (POST1, POST2):
    assert poll.classify(p, p, ST)[0] in ("dropword", "contest", "ad")
# ---- تک‌تک نشانه‌های قالب به‌تنهایی کافی است (حتی اگر پاک‌ساز بقیه‌ی متن را بردارد)
for t in ("کی پایست؟", "کی پایست", "⚔️ @Bale_Dr", "t.me/bale_dr", "@BALE_DR", "پایه بازی چالش دو گزینه‌ای هستی", "بازی چالش دو‌گزینه ای",
          "⏱ زمان پاسخ‌دهی هر سوال: ۲۰ ثانیه", "نمایش درستی پاسخ‌ها: ✅", "𝗕𝗔𝗟𝗘_𝗗𝗥"):
    assert has_dropword(t, W), t
# ---- خبر واقعیِ نزدیک دست‌نخورده می‌ماند
for t in ("جنگنده F16 به اوکراین تحویل داده شد", "سطح سوالات کنکور امسال اعلام شد", "تعداد سوالات آزمون استخدامی ۱۰۰ عدد است",
          "چالش اقتصادی دولت در سال جدید", "زمان پاسخ‌دهی اورژانس کاهش یافت", "نمایش درستی ادعاها در گزارش جدید", "کی بود که پایستاد؟",
          "بازی دو گزینه‌ای میان ایران و آمریکا", "مذاکره‌ی دو گزینه‌ای تهران"):
    assert not has_dropword(t, W), t
assert len(W) == len(set(W))
print("bale game posts tests ok")
