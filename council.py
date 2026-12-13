"""شورای ضدتکرار: «نظرِ همه‌ی لایه‌های ربات» را جمع می‌کند.

لایه‌ها: قوانین (dedupe v2)، شباهت معنایی (embedding)، ماجرا (STORY)، سقف ساعتی و تنظیمات (MIN_IMPORTANCE).
دو کاربرد:
  ۱) خلاصه‌ی نظرها به‌عنوان «سیگنال‌های سیستم» به تحلیل‌گر اصلی (NVIDIA و بقیه‌ی AIها) داده می‌شود تا با دانستنِ نظر بقیه تصمیم بگیرد؛
  ۲) در تأییدِ حذفِ تکراری، رأیِ «مستقل» حساب می‌شود (support): تحلیل‌گر + یک لایه‌ی غیر-LLM که موافق است.
فقط عدد و برچسب؛ هیچ متنِ پیامی در خروجی نیست.
"""

DUP, NEW, UNSURE = "dup", "new", "unsure"


def gather(rules=None, sem_c=None, thr=None, story_n=0, sent_hour=0, max_hour=0, min_imp=0):
    """فهرست نظرها: [{layer, stance, note}]. thr = (پایین، بالا) آستانه‌های کالیبره‌ی شباهت معنایی."""
    ops = [{"layer": "rules", "stance": DUP if rules == "duplicate" else (NEW if rules is None else UNSURE),
            "note": "lexical engine v2 (IDF weights + place/number anchors) " + ("says duplicate" if rules == "duplicate" else "found no near-duplicate")}]
    if sem_c is not None:
        lo, hi = (thr[0], thr[1]) if thr else (0.6, 0.9)
        st = DUP if sem_c >= hi else (NEW if sem_c <= lo else UNSURE)
        ops.append({"layer": "semantic", "stance": st, "note": f"embedding cosine to the closest earlier message = {sem_c:.2f} (calibrated: new<={lo:.2f}, duplicate>={hi:.2f})"})
    if story_n and story_n > 0:
        ops.append({"layer": "story", "stance": UNSURE, "note": f"{int(story_n)} earlier post(s) already belong to this ongoing story; only a materially new fact deserves another post"})
    if max_hour and sent_hour >= 0.8 * max_hour:
        ops.append({"layer": "rate", "stance": UNSURE, "note": f"channel is near its hourly cap ({int(sent_hour)}/{int(max_hour)}); drop marginal items"})
    if min_imp:
        ops.append({"layer": "policy", "stance": UNSURE, "note": f"policy: relay only news of importance >= {int(min_imp)} that adds genuinely new facts; unrelated chatter is not news"})
    return ops


def render(ops):
    """متنِ کوتاه برای پرامپت تحلیل‌گر (بدون هیچ متنِ پیام)."""
    if not ops:
        return ""
    lines = ["SYSTEM SIGNALS from other components of this relay (internal metadata, advisory; decide from the message text itself, but weigh these):"]
    lines += [f"- {o['layer']}: {o['stance']} — {o['note']}" for o in ops]
    return "\n".join(lines)


def support(ops):
    """چند لایه‌ی «غیر-LLM» می‌گویند تکراری است (قوانین، معنایی)؟"""
    return sum(1 for o in ops if o["layer"] in ("rules", "semantic") and o["stance"] == DUP)
