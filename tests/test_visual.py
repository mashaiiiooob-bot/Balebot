"""سیستم طراحی بصری (visual.py + render.py + quote.py). بدون تلگرام/بله واقعی: فقط «متن و ساختار خروجی» سنجیده می‌شود، نه ظاهرِ رندرشده در اپ."""
import ast, os, re, sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import quote, render, settings, visual
import telegram_out as tg

SIG = "✍️  F16\n\n⚔️ @Bale_Dr"
NOW = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)                  # ۱۴:۳۰ تهران
RLM, BAR = "\u200f", "▎"
T = "وزیر خارجه از توافق جدید میان دو کشور خبر داد\nجزئیات توافق در نشست امروز اعلام شد و منبع: خبرگزاری نمونه https://example.org/a?b=1&c=2"


def cfg(**kw):
    base = dict(RICH_MODE=True, BADGE=True, STORY_LABEL=True, TOPIC_TAGS=True, TLDR_MIN_CHARS=50, RICH_TITLE="first_line", RICH_TG="html",
                RICH_BALE="md", RICH_QUOTE_MIN=600, RICH_STAMP=True, SIGNATURE=SIG, RICH_BALE_BTN=False, RICH_CARD=False,
                VISUAL_STYLE=True, VISUAL_LABELS="en", VISUAL_ENDING=True, VISUAL_TECH=True)
    base.update(kw)
    return NS(**base)


def out(text=T, deco=None, **kw):
    return render.for_poll(text, deco, cfg(**kw), NOW)


def plain(text=T, deco=None, **kw):
    return out(text, deco, **kw)["plain"]


def balanced(h):
    depth = 0
    for m in re.finditer(r"<(/?)(blockquote|b|i)\b[^>]*>", h):
        depth += -1 if m.group(1) else 1
        assert depth >= 0, h
    assert depth == 0, h
    return True


# ---------------------------------------------------------------- ۱) طیف رنگی از متای موجود
ACC = {"politics": "🟥", "economy": "🟩", "science": "🟪", "world": "🔷"}
for topic, g in ACC.items():
    assert visual.classify(T, {"topic": topic}).accent == g, topic
for topic in ("military", "society", "accident", "sports", "health", "culture", "", "nonsense", None):
    assert visual.classify(T, {"topic": topic}).accent == "⬜" and visual.classify(T, {"topic": topic}).identity == "general"
for topic in list(ACC) + ["military", ""]:
    assert visual.classify(T, {"imp": 5, "topic": topic}).accent == "🟧"           # فوری = نارنجیِ زنده، مستقل از موضوع
assert len(set(visual.ACCENTS.values())) == 7 and visual.classify(T, None).accent == "⬜" and visual.classify(T, {}).labels == ()

# فناوری: فقط داخل «علم_و_فناوری» و با حداقل دو واژه‌ی مشخص (محافظه‌کارانه)
tech = "شرکت اپل از تراشه‌ی جدید خود برای آیفون رونمایی کرد"
assert visual.classify(tech, {"topic": "science"}).identity == "technology" and visual.classify(tech, {"topic": "science"}).accent == "🟦"
assert visual.classify("شرکت اپل خبر تازه‌ای منتشر کرد", {"topic": "science"}).identity == "science"      # فقط یک واژه
assert visual.classify(tech, {"topic": "economy"}).identity == "economy"                                  # موضوع دیگر: هرگز فناوری نمی‌شود
assert visual.classify(tech, {"topic": "science"}, tech=False).identity == "science"
assert visual.classify("OpenAI announced a new AI model", {"topic": "science"}).identity == "technology"
assert visual.classify("دانشمندان سیاره‌ای تازه کشف کردند", {"topic": "science"}).identity == "science"

# ---------------------------------------------------------------- ۲) برچسب‌ها: فقط با پشتوانه‌ی متا، بدون تکرار، هرگز VERIFIED حدسی
L = lambda d, text=T: visual.classify(text, d).labels
assert L({"imp": 5}) == ("breaking",) and L({"imp": 4}) == ("important",) and L({"imp": 3}) == () and L({"imp": 1}) == ()
for bad in (None, True, False, 0, 6, -1, "5", 5.0, [], {}):
    assert "breaking" not in L({"imp": bad}) and "important" not in L({"imp": bad}), bad           # اهمیت نامعتبر = بدون برچسب
assert L({"fu": "development", "of": 1}) == ("developing",) and L({"fu": "development", "of": 0}) == ()
assert L({"fu": "commentary", "of": 2}) == ("analysis",) and L({"fu": "repeat", "of": 1}) == ("update",)
assert L({"fu": "repeat", "of": 1, "reply_note": "↩️ ادامه‌ی خبر ساعت ۱۴:۱۰"}) == ()             # یادداشتِ ادامه همان کار را می‌کند؛ تکرار نمی‌شود
assert L({"imp": 5, "fu": "development", "of": 1}) == ("breaking", "developing")
assert len(L({"imp": 5, "fu": "development", "of": 1, "verified": True})) == 2 and "verified" not in L({"imp": 5, "fu": "development", "of": 1, "verified": True})   # سقف ۲
for v in (None, False, 1, "true", "yes", 0):
    assert "verified" not in L({"imp": 3, "verified": v}), v                                        # هرگز بدون True صریح
assert L({"imp": 3, "verified": True}) == ("verified",)
assert L({"topic": "economy"}) == ("economy",) and L({"imp": 5, "topic": "economy"}) == ("breaking",)   # برچسب دسته فقط وقتی برچسب دیگری نیست
assert L({"topic": "science"}, tech) == ("technology",)
assert len(L({"imp": 5, "fu": "development", "of": 1, "topic": "economy"})) == len(set(L({"imp": 5, "fu": "development", "of": 1, "topic": "economy"})))

# ---------------------------------------------------------------- ۳) قاب‌ها و پایان‌بندیِ هم‌خانواده
FR = lambda d: visual.classify(T, d)
assert FR({"imp": 5}).frame == "breaking" and FR({"imp": 4}).frame == "important" and FR({"imp": 3}).frame == "normal" and FR(None).frame == "normal"
assert FR({"imp": 3, "fu": "commentary", "of": 1}).frame == "analysis" and FR({"imp": 5, "fu": "commentary", "of": 1}).frame == "breaking"
for f in visual.FRAME_CHAR:
    st = visual.Style(frame=f)
    assert visual.is_rule(st.rule) and visual.is_ending(st.ending) and not visual.is_rule(st.ending)
    assert st.ending.startswith(visual.FRAME_CHAR[f] * 3) and st.ending.endswith(visual.FRAME_CHAR[f] * 3) and len(st.rule) <= 14
assert len({visual.Style(frame=f).rule for f in visual.FRAME_CHAR}) == 4
assert visual.is_rule(render.RULE) and not visual.is_rule("متن ━━━━━━━━ متن") and not visual.is_rule("--------") and not visual.is_ending("◆")

# ---------------------------------------------------------------- ۴) چیدمان نهایی و حفظ محتوا
D5 = {"imp": 5, "topic": "politics", "sum": "خلاصه‌ی خبر برای آزمون سیستم", "fu": "development", "of": 1}
p = plain(T, D5)
lines = p.split("\n")
assert lines[0] == "🟧 BREAKING · DEVELOPING ┃ سیاسی" and lines[1] == "━" * 14 and lines[2] == "" and lines[3].startswith("▌ وزیر خارجه")   # HEADER_GAP: دقیقاً یک خط خالی بعد از سربرگ
assert "\n\n\n" not in p and p == p.strip()
assert p.endswith("━━━ ◆ ━━━\n" + SIG) and "\n\n━━━ ◆ ━━━\n" in p                              # امضا آخرین بخش؛ پایان‌بندی چسبیده به آن
assert p.count("◆") == 1 and p.count("🟧") == 1 and p.count("BREAKING") == 1                      # بدون تکرار
for keep in ("https://example.org/a?b=1&c=2", "منبع: خبرگزاری نمونه", "جزئیات توافق در نشست امروز", "📝 خلاصه‌ی خبر", "#سیاسی ┃ 🕐 ۱۴:۳۰"):
    assert keep in p, keep                                                                         # متن/لینک/منبع/خلاصه/پانویس دست‌نخورده
old = plain(T, D5, VISUAL_STYLE=False)
assert old.split("\n")[0].startswith("🔴 فوری · 🔄 تحول تازه") and "◆" not in old and "🟧" not in old
strip = lambda s: [l for l in s.split("\n") if l.strip() and not visual.is_rule(l) and not visual.is_ending(l) and not l.startswith(("🔴 فوری", "🟧 BREAKING"))]
assert strip(p) == strip(old)                                                                      # جز سربرگ/قاب/پایان‌بندی، پیام عیناً همان است
fa = plain(T, D5, VISUAL_LABELS="fa")
assert fa.startswith("🟧 فوری · تحول تازه ┃ سیاسی") and "BREAKING" not in fa
assert plain(T, D5, VISUAL_ENDING=False).endswith("\n\n" + SIG) and "◆" not in plain(T, D5, VISUAL_ENDING=False)
assert plain(T, {"imp": 4, "topic": "economy"}).startswith("🟩 IMPORTANT ┃ اقتصاد\n" + "─" * 14)
assert plain(T, {"topic": "economy"}).startswith("🟩 ECONOMY\n" + "╌" * 10) and "اقتصاد ┃" not in plain(T, {"topic": "economy"}).split("\n")[0]
assert plain(T, {"imp": 3, "topic": "world", "fu": "commentary", "of": 1}).startswith("🔷 ANALYSIS ┃ جهان\n" + "┄" * 14)
assert plain(T, {"imp": 3, "topic": "politics"}).startswith("🟥 سیاسی\n" + "╌" * 10)              # بدون برچسب: فقط مربع + موضوع

# HEADER_GAP با قالب بصری: بعد از سربرگ(+خط) دقیقاً یک خط خالی، در هر سه خروجی؛ یادداشت ادامه با تیتر می‌ماند؛ بدون سربرگ خط خالیِ ابتدایی نیست
NOTE = "↩️ ادامه‌ی خبر ساعت ۱۴:۱۰"
for d in (D5, {"imp": 4}, {"topic": "economy"}, {"imp": 3, "topic": "politics"}, {"imp": 5, "reply_note": NOTE}, None, {}):
    for kw in ({}, {"TOPIC_TAGS": False}, {"RICH_STAMP": False}, {"RICH_TITLE": "off"}):
        rr = out(T, d, **kw)
        for fmt, msg in (("plain", rr["plain"]), ("html", rr["extra"]["tg_html"]), ("md", rr["extra"]["bale_md"])):
            assert "\n\n\n" not in msg and msg == msg.strip() and not msg.startswith("\n"), (d, kw, fmt)
            ls = msg.split("\n")
            if any(visual.is_rule(l) for l in ls[:3]):                                              # سربرگ دارد: [سربرگ, خط, ""]
                assert visual.is_rule(ls[1]) and ls[2] == "" and ls[3].strip(), (d, kw, fmt, ls[:4])
            if d and d.get("reply_note"):
                head, rest = msg.split("\n\n", 1)
                assert "↩️" not in head and rest.lstrip("<i>").startswith("↩️"), (fmt, msg[:80])

# جایگزین‌های امن: AI در دسترس نیست / متای ناشناخته
for d in (None, {}, {"imp": None, "topic": ""}, {"imp": "x", "topic": "???", "fu": 7, "of": "?"}):
    q = plain(T, d)
    assert q.endswith("╌╌╌ ◆ ╌╌╌\n" + SIG) and "▌ وزیر خارجه" in q and "BREAKING" not in q and "IMPORTANT" not in q
    assert q.split("\n")[0] == "▌ وزیر خارجه از توافق جدید میان دو کشور خبر داد" or q.split("\n")[0].startswith(("🟥", "⬜"))
# TOPIC_TAGS خاموش: نام موضوع نمی‌آید، رنگ و برچسب می‌آید
assert plain(T, {"imp": 5, "topic": "politics"}, TOPIC_TAGS=False).split("\n")[0] == "🟧 BREAKING"

# ---------------------------------------------------------------- ۵) خاموش = رفتار قبلی؛ HTML/MD؛ کارت
base = cfg(VISUAL_STYLE=False); noflag = NS(**{k: v for k, v in vars(base).items() if not k.startswith("VISUAL")})
assert render.for_poll(T, D5, base, NOW) == render.for_poll(T, D5, noflag, NOW)                    # فلگِ خاموش یا نبودن = یکسان
assert render.for_poll(T, D5, cfg(RICH_MODE=False), NOW) is None
r = out(T, D5)
h, md = r["extra"]["tg_html"], r["extra"]["bale_md"]
assert balanced(h) and h.startswith("<b>🟧 BREAKING · DEVELOPING</b> ┃ سیاسی\n" + "━" * 14 + "\n\n<b>وزیر خارجه") and h.endswith("━━━ ◆ ━━━\n" + SIG)
assert "<blockquote>📝 خلاصه‌ی خبر" in h and "https://example.org/a?b=1&amp;c=2" in h
assert md.startswith("*🟧 BREAKING · DEVELOPING* ┃ سیاسی\n" + "━" * 14 + "\n\n*وزیر خارجه") and md.endswith("━━━ ◆ ━━━\n" + SIG)
ev = out("تیتر کوتاه خبر مهم امروز\n<b>x</b> & <script>", D5)["extra"]["tg_html"]
assert "<script>" not in ev and "&lt;script&gt;" in ev and balanced(ev)
c = out(T, D5, RICH_CARD=True, RICH_CARD_MIN_IMP=5, RICH_CARD_BRAND="@x", RICH_FONT="")["card"]
assert c["head"] == "🔴 فوری · 🔄 تحول تازه" and c["stamp"] == "🕐 ۱۴:۳۰"                         # card.make همان ورودی قبلی (بدون ایموجی رنگی) را می‌گیرد

# ---------------------------------------------------------------- ۶) idempotent و قطعی
assert plain(T, D5) == plain(T, D5) and out(T, D5) == out(T, D5)
again = render.build_post(p, D5, cfg(), NOW)                                                       # خروجیِ قالب‌خورده دوباره به رندر برسد
assert again.styled is False and again.lead == "" and again.ending == ""
re2 = plain(p, D5)
assert re2.count("◆") == 1                                                                         # ◆ فقط همان یکی (پایان‌بندیِ خودِ متن)؛ دومی ساخته نمی‌شود
assert re2.count("🟧") == 1 and re2.count("BREAKING") == 1
assert visual.already_styled(p) and visual.already_styled(h) is True and not visual.already_styled(T) and not visual.already_styled("🟥 خبر تازه از رویداد")

# ---------------------------------------------------------------- ۷) سقف طول: قالب بصری پیام را از سقف نمی‌گذراند
def fits(n_chars):
    body = "تیتر کوتاه برای این خبر آزمایشی ما\n" + ("ک" * n_chars)
    return body
for n in range(880, 1010, 7):
    body = fits(n)
    base_len = len(plain(body, D5, VISUAL_STYLE=False)); vis_len = len(plain(body, D5))
    if base_len <= 1024:
        assert vis_len <= 1024, (n, base_len, vis_len)                                             # قبلاً در کپشن جا می‌شد؛ هنوز می‌شود
body = fits(4096 - 300)
b0, b1 = len(plain(body, D5, VISUAL_STYLE=False)), len(plain(body, D5))
assert (b0 > 4096) or (b1 <= 4096)
assert len(plain(fits(5000), D5)) >= len(plain(fits(5000), D5, VISUAL_STYLE=False))               # از قبل بلند: بدون محدودیت اضافه
assert len(plain(T, D5)) - len(plain(T, D5, VISUAL_STYLE=False)) < 70                              # سربار کوچک و ثابت

# ---------------------------------------------------------------- ۸) Smart Quote با قاب‌ها: سربرگ/خط/تیتر/پانویس/پایان‌بندی/امضا بیرون از کوت
settings.QUOTE_MODE, settings.QUOTE_BAR, settings.QUOTE_SHORT_MAX, settings.QUOTE_RTL, settings.QUOTE_KINDS, settings.SIGNATURE = "bar", "▎", 160, True, "news,update,analysis,system", SIG
eng = quote.from_settings(settings)
for d in (D5, {"imp": 4, "topic": "economy", "sum": "خلاصه‌ی خبر برای آزمون سیستم"}, {"imp": 3, "topic": "world", "fu": "commentary", "of": 1}, {"topic": "politics"}, None):
    pl = plain(T + "\n\nپاراگراف دوم خبر.", d)
    assert eng.classify(pl) == "news"
    q = eng.apply(pl, "news")
    ql = q.split("\n")
    assert q != pl and eng.apply(q, "news") == q                                                   # idempotent
    head_lines = pl.split("\n\n")[0].split("\n")                                                  # بلوک اول: سربرگ+خط (یا فقط تیتر وقتی سربرگی نیست)
    for hl in head_lines + [l for l in pl.split("\n") if l.startswith("▌")]:
        assert hl in ql and not hl.startswith(RLM + BAR), hl                                       # سربرگ/خط/تیتر بیرون از کوت
    assert q.endswith(pl[pl.index("\n\n" + [l for l in pl.split("\n") if visual.is_ending(l)][0]):]) # از پایان‌بندی تا امضا دست‌نخورده
    assert any(l.startswith(RLM + BAR + " جزئیات توافق") for l in ql) and not any(visual.is_ending(l) and l.startswith(RLM) for l in ql)
    assert all(not l.startswith(RLM + BAR) for l in ql if "🕐" in l or visual.is_ending(l) or l.startswith(("✍️", "⚔️")))
    assert [l for l in ql if l.startswith("#") or "🕐" in l] == [l for l in pl.split("\n") if l.startswith("#") or "🕐" in l]
# HTML (bar و md)
hh = out(T + "\n\nپاراگراف دوم خبر.", D5)["extra"]["tg_html"]
qb = eng.apply(hh, "news", fmt="html")
assert balanced(qb) and qb.startswith("<b>🟧 BREAKING") and "\n" + "━" * 14 + "\n\n<b>وزیر" in qb and qb.endswith("━━━ ◆ ━━━\n" + SIG) and RLM + BAR + " جزئیات" in qb and eng.apply(qb, "news", fmt="html") == qb
qm = eng.with_mode("md").apply(hh, "news", fmt="html")
assert balanced(qm) and qm.startswith("<b>🟧 BREAKING") and "<blockquote>جزئیات" in qm and qm.endswith("━━━ ◆ ━━━\n" + SIG) and RLM + BAR not in qm
# بدون سربرگ (فقط پایان‌بندی + پانویس): پانویس هرگز داخل کوت نمی‌رود
nohead = plain("متن خبر خط اول که کمی بلند است.\nخط دوم خبر.", {}, TOPIC_TAGS=True)
qn = eng.apply(nohead, "news")
assert "🕐 ۱۴:۳۰" in qn and not [l for l in qn.split("\n") if "🕐" in l and l.startswith(RLM + BAR)] and qn.endswith("╌╌╌ ◆ ╌╌╌\n" + SIG)
# امضای تلگرام (TG_SIGNATURE) + پایان‌بندی از مسیر FanoutBale/TelegramLane
TGSIG = "✍️  TG\n\n⚔️ @Tg_Dr"
class St:
    data, dirty = {}, False
class Bot:
    def __init__(self): self.calls = []
    def send_text(self, chat, text, markup=None, parse_mode=None, reply_to=None): self.calls.append((text, parse_mode)); return {"message_id": 3}
class Real:
    def send_text(self, chat, text, **kw): return {"message_id": 1}
b = Bot(); l = tg.TelegramLane(b, "@c", St()); fb = tg.FanoutBale(Real(), l, "@main", signature=SIG, tg_signature=TGSIG)
fb.send_text("@main", r["plain"], rich={"tg_html": h, "bale_md": md})
item = l._head(); assert l._send(item) is None
sent, pm = b.calls[0]
assert pm == "HTML" and balanced(sent) and sent.endswith("━━━ ◆ ━━━\n" + TGSIG) and "@Bale_Dr" not in sent and sent.count("◆") == 1
assert item["text"].endswith("━━━ ◆ ━━━\n" + TGSIG)                                                  # متن خام صف دست‌نخورده (ضدتکرار/نظر)
# نبض و پیام‌های سیستمی: قاب بصری نمی‌گیرند
pulse = "🌍 نبض جهان\n\n📈 شدت خبرها: ▁▂▃▅\n\n" + SIG
assert eng.classify(pulse) == "raw" and eng.apply(pulse, "raw") == pulse

# ---------------------------------------------------------------- ۹) بدون وابستگی تازه و بدون تصویر
mods = set()
for n in ast.walk(ast.parse(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "visual.py"), encoding="utf-8").read())):
    if isinstance(n, ast.Import): mods |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom): mods.add((n.module or "").split(".")[0])
assert mods <= {"re", "dataclasses"}, mods
assert all(ord(ch) <= 0x1FFFF for ch in "".join(visual.ACCENTS.values()) + visual.FRAME_CHAR["breaking"] + "◆")

print("OK test_visual")
