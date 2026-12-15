"""مدیر هوشمند تکراری‌ها (Duplicate Manager): لایه‌ی «تصمیم ایمن» و ثبت کامل مراحل روی خروجی تشخیص‌های موجود.

نقش:
- تشخیص‌های فعلی (dedupe واژگانی، حافظه‌ی معنایی، admin_brain، تحلیل‌گر LLM) همچنان کار می‌کنند و بدون تغییر می‌مانند.
- این ماژول وقتی تصمیمِ آن‌ها «تکراری» است شواهد را می‌سنجد و یکی از چهار نتیجه را می‌دهد: NEW | DUPLICATE | UPDATE | REVIEW.
  فقط DUPLICATE (شواهد قوی، بدون اطلاعات تازه، بدون خطا/تردید AI) حذف می‌شود؛ بقیه منتشر می‌شوند. بازبینی انسانی وجود ندارد.
- برای هر پیام یک رکورد مرحله‌به‌مرحله ثبت می‌شود: هر مرحله دقیقاً یکی از PASS | REJECT | SKIPPED | ERROR با دلیل.
  (متن فقط در RAM؛ هرگز در state/لاگ عمومی نمی‌رود.)

حالت‌ها با Variable به نام DUP_MANAGER:
  off     : هیچ کاری نمی‌کند (ثبتی هم انجام نمی‌شود).
  shadow  : (پیش‌فرض) فقط ارزیابی و ثبت؛ تصمیم‌ها و انتشار دقیقاً مثل قبل.
  on      : موارد UPDATE/REVIEW/نامطمئن به‌جای حذف منتشر می‌شوند.
DUP_POLICY: conservative (پیش‌فرض). مقدار balanced پذیرفته می‌شود ولی دیگر حذف بدون شاهد قوی ندارد.
خطای داخلی این ماژول: در shadow = تصمیم قبلی؛ در on = پیام منتشر می‌شود (حذفِ تأییدنشده ممنوع).
"""

import collections
import os
import re
import time

import dedupe

MODES = ("off", "shadow", "on")
POLICIES = ("conservative", "balanced")
NEW, DUPLICATE, UPDATE, REVIEW = "NEW", "DUPLICATE", "UPDATE", "REVIEW"
PASS, REJECT, SKIPPED, ERROR = "PASS", "REJECT", "SKIPPED", "ERROR"
STATUSES = (PASS, REJECT, SKIPPED, ERROR)
# مراحل ثابت مسیر پیام؛ هر پیام برای همه‌ی آن‌ها یک ردیف دارد (مرحله‌ی اجرانشده = SKIPPED با دلیل)
STAGES = ("classify", "semantic", "analyst", "ai", "dupmgr", "gate", "ratecap", "deliver")
# شمارنده‌های poll.STATS که برای تشخیص «اجرا شد / خطا داد / نوبت نرسید» اختلافشان خوانده می‌شود
WATCH = ("sem_calls", "sem_errors", "analyst_calls", "analyst_errors", "analyst_veto_confirmed", "ai_calls", "ai_errors",
         "ai_skipped", "gate_calls", "gate_errors")

# نشانه‌های اصلاحیه/تکذیب/به‌روزرسانی (روی متن نرمال‌شده؛ نیم‌فاصله = فاصله)
_MARKERS = re.compile(
    r"اصلاحیه|تصحیح|تکذیب|به ?روز ?رسانی|به ?روز ?شد|جزئیات (?:جدید|بیشتر)|اطلاعات (?:جدید|تکمیلی)|"
    r"(?:تایید|تأیید|تاييد) رسمی|پیرو (?:خبر|انتشار)|خبر تکمیلی|\bupdate\b|\bcorrection\b|\bdenied\b",
    re.I,
)

LOG_CAP = 200  # سقف رکوردهای پایدار در state (فقط متادیتا، بدون متن)
RESTORE_CAP = 50
RESTORE_TRIES = 3
SEM_STRONG_MIN = 0.93  # شباهت معنایی حداقلی برای «شاهد قوی» (آستانه‌ی کالیبره بالاتر باشد از آن استفاده می‌شود)
# خطای ارسالی که ممکن است پیام رسیده باشد (قطع ارتباط بعد از ارسال)؛ برای «فقط یک بار» دوباره تلاش نمی‌شود
_AMBIGUOUS_SEND = re.compile(r"network error|invalid json|timed? ?out", re.I)
_REC_KEYS = ("id", "ts", "src", "mid", "out", "trace", "dm", "shadow")  # فهرست مجاز کلیدهای رکورد پایدار (متن پیام هرگز نه)


def _norm(text):
    t = (text or "").lower().translate(dedupe._DIGITS).translate(dedupe._NORM)
    return dedupe._DIAC.sub("", t)


def find_markers(text):
    """نشانه‌های اصلاحیه/تکمیل در متن (لیست رشته‌ها)."""
    return sorted({m.group(0).strip() for m in _MARKERS.finditer(_norm(text))})


def _entry(e):
    return {"w": list(e.get("w", ())), "n": list(e.get("n", ())), "p": list(e.get("p", ())), "t": e.get("t", 0), "text": e.get("text")}


def best_match(sig, entries, ctx):
    """نزدیک‌ترین پیام قبلی (بیشترین پوشش وزن‌دار). خروجی: (entry, metrics) یا (None, None)."""
    best = None
    for raw in entries:
        e = _entry(raw)
        if not e["w"]:
            continue
        c = dedupe.compare(sig, e, ctx)
        key = (c["wo_min"], c["wj"])
        if best is None or key > best[0]:
            best = (key, e, c)
    return (best[1], best[2]) if best else (None, None)


def diff(sig, text, old):
    """اختلاف‌های مهم نسبت به پیام قبلی. همه‌چیز روی امضای هش‌شده است، پس به متن قبلی نیاز نیست."""
    if old is None:
        return {"new_numbers": 0, "lost_numbers": 0, "new_places": 0, "new_words": len(sig["w"]), "markers": find_markers(text)}
    an, bn = set(sig["n"]), set(old["n"])
    ap, bp = set(sig.get("p", ())), set(old["p"])
    return {
        "new_numbers": len(an - bn), "lost_numbers": len(bn - an),
        "new_places": len(ap - bp),
        "new_words": len(set(sig["w"]) - set(old["w"])),
        "markers": find_markers(text),
    }


def judge_evidence(c, d, sig, confirmed=False, sem_cos=None, sem_hi=None, ai_trouble=False):
    """آیا شواهد برای حذف خودکار کافی است؟ خروجی: (strong, کد دلیل).

    - هر اطلاعات تازه (عدد/مکان/اصلاحیه) یا تضاد، شاهد را باطل می‌کند.
    - تأیید LLM (confirmed = تحلیل‌گر + نظر دوم هر دو «همان خبر») به‌تنهایی کافی نیست؛ باید معیار واژگانی/معنایی خودِ ما هم «مرتبط» بگوید.
    - اگر در ارزیابی این پیام AI خطا داد یا در دسترس نبود (ai_trouble)، فقط متن کوتاهِ کاملاً یکسان حذف می‌شود.
    """
    if d["new_numbers"] or d["new_places"] or d["markers"]:
        return False, "new_information"
    if c is not None and c["conflict"]:
        return False, "conflict"
    if c is not None and c["small"] < 5 and c["equal"]:
        return True, "exact_text"                       # متن کوتاهِ کاملاً یکسان
    if ai_trouble:
        return False, "ai_unavailable"                  # خطا/ناتوانی AI = تردید = انتشار
    related = c is not None and c["wo_min"] >= 0.5
    sem_high = sem_cos is not None and sem_cos >= max(sem_hi or 0.0, SEM_STRONG_MIN)
    if confirmed:
        return (True, "llm_confirmed") if (related or sem_high) else (False, "llm_only")
    if sem_high:
        return (True, "semantic_and_lexical") if related else (False, "semantic_only")
    if c is None:
        return False, "no_lexical_match"
    slack = max(2, int(0.15 * len(sig["w"])))
    if c["small"] >= 5 and c["wo_min"] >= 0.9 and c["wj"] >= 0.6 and d["new_words"] <= slack:
        return True, "lexical_high"
    return False, "evidence_not_strong"


def is_strong(c, d, sig, confirmed=False, sem_cos=None, sem_hi=None, ai_trouble=False):
    return judge_evidence(c, d, sig, confirmed, sem_cos, sem_hi, ai_trouble)[0]


def decide(reason, c, d, strong, why_strong=""):
    """(decision, confidence, reasons). reason: تصمیم قبلی سیستم (None=ارسال، "duplicate")."""
    why = []
    if reason == "duplicate":
        if d["markers"]:
            return UPDATE, 0.9, ["correction_or_followup"] + d["markers"][:2]
        if d["new_numbers"] or d["new_places"]:
            if d["new_numbers"]:
                why.append("new_numbers")
            if d["new_places"]:
                why.append("new_places")
            return UPDATE, 0.8, why
        if strong:
            return DUPLICATE, 0.95, ["strong_evidence", why_strong] if why_strong else ["strong_evidence"]
        return REVIEW, 0.5, [why_strong or "evidence_not_strong"]
    # تصمیم قبلی «ارسال» بود: فقط برچسب‌گذاری (بدون تغییر رفتار)
    if c is not None and not c["conflict"] and c["wo_min"] >= 0.5 and (d["new_numbers"] or d["new_places"] or d["markers"] or d["new_words"] >= 3):
        return UPDATE, 0.6, ["related_event_new_info"]
    return NEW, 0.9, ["no_related_message"]


# ---------------------------------------------------------------------- ردیابی مراحل یک پیام
class NullTrace:
    confirmed = False
    ai_trouble = False

    def step(self, *a, **k):
        pass

    def put(self, *a, **k):
        pass

    def finish(self, *a, **k):
        pass


class Trace:
    """نتیجه‌ی هر مرحله برای یک پیام. از اختلاف شمارنده‌های STATS تشخیص می‌دهد مرحله واقعاً اجرا شد، خطا داد یا نوبتش نرسید؛
    مرحله‌ای که اجرا نشده همیشه با دلیل SKIPPED ثبت می‌شود (هیچ مرحله‌ای بی‌ثبت نمی‌ماند)."""

    def __init__(self, mgr, key, msg, stats):
        self.mgr, self.src, self.mid = mgr, str(key)[:12], getattr(msg, "id", None)
        self.stats = stats if stats is not None else {}
        self.snap = self._take()
        self.reason, self.rows, self.dm = None, {}, None
        self.decided = self.analysed = False
        self.confirmed = self.ai_trouble = False   # تأیید معتبرِ تحلیل‌گر (+نظر دوم) / خطا یا ناتوانی AI در این پیام

    def _take(self):
        return {k: self.stats.get(k, 0) for k in WATCH}

    def _delta(self):
        cur = self._take()
        d = {k: cur[k] - self.snap[k] for k in WATCH}
        self.snap = cur
        return d

    def put(self, name, status, detail=""):
        if name not in self.rows:
            self.rows[name] = (status, detail)

    @staticmethod
    def _effect(prev, after, rescued="rescued"):
        if after is not None and after != prev:
            return REJECT, after
        if prev == "duplicate" and after is None:
            return PASS, rescued
        return PASS, ("kept:" + after) if after else ""

    def step(self, name, reason, env=None, decided=None, analysed=None):
        """بعد از اجرای هر مرحله صدا زده می‌شود. reason = دلیل ردِ فعلی (None = ادامه)."""
        try:
            d, prev, env = self._delta(), self.reason, env or {}
            if decided is not None:
                self.decided = bool(decided)
            if analysed is not None:
                self.analysed = bool(analysed)
            if name == "analyst_gate":
                # poll.py تحلیل‌گر و دروازه را همزمان و در یک تابع اجرا می‌کند؛ اینجا به دو ردیفِ جدا شکسته می‌شود
                confirmed = d["analyst_veto_confirmed"] > 0
                after_a = reason if confirmed else (None if self.analysed else prev)   # دیدِ خودِ تحلیل‌گر
                after_g = None if (confirmed or reason == prev) else reason            # سهمِ دروازه
                self.put("analyst", *self._judge("analyst", prev, after_a, d, env))
                if confirmed:
                    self.put("gate", SKIPPED, "prior_reject:" + str(reason))             # حکم تحلیل‌گر مقدم است
                else:
                    self.put("gate", *self._judge("gate", prev, after_g, d, env))
            else:
                self.put(name, *self._judge(name, prev, reason, d, env))
            self.reason = reason
        except Exception:  # noqa: BLE001  ثبت هرگز مسیر پیام را مختل نمی‌کند
            self.mgr.c["errors"] += 1

    def _judge(self, name, prev, after, d, env):
        if name == "classify":
            return (REJECT, after) if after else (PASS, "")
        if name == "semantic":
            if d["sem_errors"]:
                self.ai_trouble = True
                return ERROR, "embedding_failed"
            if d["sem_calls"]:
                return self._effect(prev, after)
            return SKIPPED, ("semantic_off" if not env.get("sem_on") else "no_candidates")
        if name == "analyst":
            if d["analyst_errors"]:
                self.ai_trouble = True
                return ERROR, "analyst_failed"
            if d["analyst_calls"]:
                if after is not None and after == "duplicate" and d["analyst_veto_confirmed"]:
                    self.confirmed = True
                    return REJECT, "duplicate:confirmed"
                return self._effect(prev, after, "rescued")
            if d["ai_skipped"]:
                self.ai_trouble = True
                return SKIPPED, "service_busy"
            if not env.get("analyst_on"):
                return SKIPPED, "analyst_off"
            return SKIPPED, ("ai_off" if not env.get("gate_on") else "not_applicable")
        if name == "ai":
            if d["ai_errors"]:
                self.ai_trouble = True
                return ERROR, "judge_failed"
            if d["ai_calls"]:
                return self._effect(prev, after)
            if d["ai_skipped"]:
                self.ai_trouble = True
                return SKIPPED, "service_busy"
            return SKIPPED, ("ai_off" if not env.get("ai_on") else "outside_gray_zone")
        if name == "gate":
            if d["gate_errors"]:
                return ERROR, "gate_failed"
            if d["gate_calls"]:
                return (REJECT, after) if after else (PASS, "")
            if d["ai_skipped"]:
                return SKIPPED, "service_busy"
            return SKIPPED, ("gate_off" if not env.get("gate_on") else "not_applicable")
        if name == "ratecap":
            return (REJECT, after) if after else (PASS, "")
        return (REJECT, after) if after else (PASS, "")

    def _missing(self, name, final_reason):
        """دلیل SKIPPED برای مرحله‌ای که مسیر پیام به آن نرسید."""
        r = self.reason
        if name in ("semantic", "analyst", "ai", "dupmgr") and r not in (None, "duplicate"):
            return "prior_reject:" + str(r)
        if name == "analyst" and self.decided:
            return "decided_by_semantic"
        if name == "ai" and (self.decided or self.analysed):
            return "decided_by_semantic" if self.decided else "decided_by_analyst"
        if name == "gate":
            if r is not None:
                return "prior_reject:" + str(r)
            if self.analysed:
                return "decided_by_analyst"
        if name == "ratecap" and r is not None:
            return "prior_reject:" + str(r)
        if name == "deliver":
            return "prior_reject:" + str(final_reason)
        return "not_reached"

    def finish(self, state, outcome):
        """پایان پردازش پیام: رکورد پایدار می‌نویسد. outcome: None=ارسال شد | کد رد | 'failed'."""
        try:
            if outcome is None:
                self.put("deliver", PASS)
            elif outcome == "failed":
                self.put("deliver", ERROR, "send_failed")
            for name in STAGES:
                if name not in self.rows:
                    self.put(name, SKIPPED, self._missing(name, outcome))
            out = "failed" if outcome == "failed" else ("sent" if outcome is None else "rejected:" + str(outcome))
            trace = ">".join(f"{n}:{self.rows[n][0]}" + (f":{self.rows[n][1]}" if self.rows[n][1] else "") for n in STAGES)
            rec = {"id": f"{self.src}:{self.mid}", "ts": int(self.mgr.clock()), "src": self.src, "mid": self.mid, "out": out,
                   "trace": trace, "dm": self.dm, "shadow": not self.mgr.live}
            log = [r for r in state.data.get("dm_log", []) if r.get("id") != rec["id"]]  # تلاش مجدد = جایگزینی
            log.append({k: rec[k] for k in _REC_KEYS})
            state.data["dm_log"] = log[-LOG_CAP:]
            state.dirty = True
            for n in STAGES:
                self.mgr.stage_counts[f"{n}.{self.rows[n][0]}"] += 1
        except Exception as exc:  # noqa: BLE001
            self.mgr.c["errors"] += 1
            self.mgr.last_error = type(exc).__name__


class NullManager:
    enabled = False
    mode = "off"
    live = False

    def begin(self, *a, **k):
        return NullTrace()

    def review(self, reason, *a, **k):
        return reason

    def recent(self, n=20, decision=None):
        return []

    def status_info(self):
        return {"enabled": False, "mode": "off"}

    async def process_restores(self, state, fetch, send, clock=time.time):
        return await restore_pending(state, fetch, send, clock)


class DupManager:
    enabled = True

    def __init__(self, mode="shadow", policy="conservative", clock=time.time, keep=200):
        self.mode = mode if mode in MODES else "shadow"
        self.policy = policy if policy in POLICIES else "conservative"
        self.clock = clock
        self.log = collections.deque(maxlen=keep)  # فقط RAM؛ شامل متن کوتاه‌شده (خصوصی)
        self.c = collections.Counter()
        self.stage_counts = collections.Counter()
        self.last_error = None

    @property
    def live(self):
        return self.mode == "on"

    def begin(self, key, msg, stats=None):
        return Trace(self, key, msg, stats)

    def review(self, reason, sig, text, state, key, msg, analysed=False, sem_top=None, sem_hi=None, recent=(), stats=None,
               trace=None, confirmed=None, ai_trouble=None):
        """تصمیم قبلی (reason) را می‌سنجد و reason نهایی را برمی‌گرداند. در shadow همیشه همان reason ورودی.
        analysed فقط برای ثبت است و هرگز مجوز حذف نیست؛ مجوز فقط از judge_evidence می‌آید."""
        if self.mode == "off" or reason not in (None, "duplicate"):
            return reason
        put = trace.put if trace is not None else (lambda *a, **k: None)
        if not sig or not sig.get("w"):
            put("dupmgr", SKIPPED, "no_words")
            return reason
        if confirmed is None:
            confirmed = bool(getattr(trace, "confirmed", False))
        if ai_trouble is None:
            ai_trouble = bool(getattr(trace, "ai_trouble", False))
        try:
            now = self.clock()
            entries = list(state.recent_seen(now)) + list(recent or ())
            ctx = dedupe.context(entries)
            old, c = best_match(sig, entries, ctx)
            d = diff(sig, text, old)
            strong, why_strong = (False, "")
            if reason == "duplicate":
                strong, why_strong = judge_evidence(c, d, sig, confirmed, (sem_top or (None,))[0], sem_hi, ai_trouble)
            decision, conf, why = decide(reason, c, d, strong, why_strong)
        except Exception as exc:  # noqa: BLE001
            self.c["errors"] += 1
            self.last_error = type(exc).__name__
            put("dupmgr", ERROR, type(exc).__name__)
            if self.live and reason == "duplicate":
                self.c["error_published"] += 1
                return None            # شاهد تأییدنشده → حذف نمی‌شود
            return reason
        self.c[decision] += 1
        final = reason
        if reason == "duplicate" and decision != DUPLICATE:
            self.c["rescued" if self.live else "would_rescue"] += 1
            if self.live:
                final = None  # حذف نمی‌شود؛ منتشر می‌شود
        dm = {
            "decision": decision, "conf": conf, "reasons": why[:4], "prev": reason or "send", "applied": self.live,
            "sim": (round(c["wo_min"], 2) if c else None), "sem": (round(sem_top[0], 2) if sem_top else None),
            "new_nums": d["new_numbers"], "new_places": d["new_places"], "markers": len(d["markers"]),
            "confirmed": bool(confirmed), "ai_trouble": bool(ai_trouble),
        }
        if trace is not None:
            trace.dm = dm
            st, det = (REJECT, "duplicate") if final == "duplicate" else (PASS, decision.lower())
            if final == "duplicate" and decision != DUPLICATE:
                det = "duplicate(shadow:" + decision.lower() + ")"
            put("dupmgr", st, det)
            trace.reason = final
        self.log.append({
            "ts": int(now), "src": str(key)[:12], "msg_id": getattr(msg, "id", None), "prev": reason or "send",
            "decision": decision, "confidence": conf, "reasons": why, "applied": self.live,
            "metrics": ({k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items() if k in ("wo_min", "wj", "conflict", "mismatch", "n_inter")} if c else None),
            "diff": d, "analysed": bool(analysed), "confirmed": bool(confirmed), "sem": (round(sem_top[0], 3) if sem_top else None),
            "new_text": (text or "")[:400], "old_text": ((old or {}).get("text") or "")[:400] or None,
        })
        if stats is not None:  # شمارنده‌های بی‌نام (فقط عدد) برای status.json
            stats["dm_" + decision.lower()] = stats.get("dm_" + decision.lower(), 0) + 1
            if final != reason:
                stats["dm_rescued"] = stats.get("dm_rescued", 0) + 1
            elif reason == "duplicate" and decision != DUPLICATE:
                stats["dm_would_rescue"] = stats.get("dm_would_rescue", 0) + 1
        return final

    # ---- بازیابی (منطق مشترک در توابع سطح ماژول)
    def request_restore(self, state, rec_id):
        return request_restore(state, rec_id)

    async def process_restores(self, state, fetch, send, clock=None):
        n = await restore_pending(state, fetch, send, clock or self.clock)
        self.c["restored"] += n
        return n

    def recent(self, n=20, decision=None):
        rows = [r for r in self.log if decision is None or r["decision"] == decision]
        return rows[-n:][::-1]

    def status_info(self):
        return {"enabled": True, "mode": self.mode, "policy": self.policy, "counts": dict(self.c),
                "stages": dict(self.stage_counts), "last_error": self.last_error}


# ---------------------------------------------------------------------- بازیابی تصمیم اشتباه (فقط «تکراریِ ردشده»)
def _rec(state, rec_id):
    return next((r for r in state.data.get("dm_log", []) if r.get("id") == rec_id), None)


def request_restore(state, rec_id):
    """درخواست بازیابی از پنل. فقط پیام‌هایی که به‌عنوان «تکراری» رد شده‌اند؛ تکراری/بازیابی‌شده/نامشخص رد می‌شود."""
    rec = _rec(state, rec_id)
    if rec is None:
        return False, "رکورد پیدا نشد (قدیمی‌تر از سقف نگهداری؟)"
    if rec.get("restored") or rec.get("out") == "restored":
        return False, "قبلاً بازیابی شده است"
    if rec.get("out") == "restore_unconfirmed":
        return False, "ارسال قبلی نامشخص مانده؛ برای جلوگیری از ارسال دوباره، خودکار تکرار نمی‌شود"
    if rec.get("out") != "rejected:duplicate":
        return False, "این پیام به‌عنوان تکراری رد نشده است"
    q = state.data.setdefault("dm_restore", [])
    if any(x.get("id") == rec_id for x in q):
        return True, "از قبل در صف بازیابی است"
    if len(q) >= RESTORE_CAP:
        return False, "صف بازیابی پر است"
    q.append({"id": rec_id, "tries": 0, "st": "queued", "after": 0})
    state.dirty = True
    return True, "در صف بازیابی قرار گرفت"


def _persist(state):
    state.dirty = True
    save = getattr(state, "save", None)
    if save:
        save()


async def restore_pending(state, fetch, send, clock=time.time):
    """fetch(src, mid) -> پیام تلگرام یا None ؛ send(src, msg) پیام را بدون بررسی تکراری می‌فرستد و فقط با موفقیت واقعی برمی‌گردد.

    تضمین «فقط یک بار»: قصد ارسال (st=sending) قبل از ارسال ذخیره می‌شود. اگر اجرا وسط ارسال قطع شود یا خطای مبهم (قطع شبکه بعد از ارسال) بیاید،
    نتیجه «restore_unconfirmed» ثبت می‌شود و هرگز خودکار دوباره فرستاده نمی‌شود. «restored» فقط بعد از بازگشت موفق send ثبت می‌شود."""
    done = 0
    for item in list(state.data.get("dm_restore", [])):
        rid = item.get("id")
        rec = _rec(state, rid)

        def drop():
            state.data["dm_restore"] = [x for x in state.data.get("dm_restore", []) if x.get("id") != rid]

        if rec is None or rec.get("restored"):
            drop()
            _persist(state)
            continue
        if item.get("st") == "sending":      # اجرای قبلی وسط ارسال قطع شد: ممکن است رسیده باشد → دوباره نمی‌فرستیم
            rec["out"] = "restore_unconfirmed"
            drop()
            _persist(state)
            continue
        now = clock()
        if item.get("after", 0) > now:
            continue
        item["st"] = "sending"
        _persist(state)                       # قصد ارسال، قبل از ارسال
        msg = None
        try:
            msg = await fetch(rec["src"], rec["mid"])
        except Exception:  # noqa: BLE001  هنوز چیزی فرستاده نشده؛ بعداً دوباره
            item["st"] = "queued"
        if msg is None and item["st"] == "sending":
            rec["restore_error"] = "source_unavailable"      # پیام در تلگرام نیست/منبع حل نشد
            drop()
        elif msg is None:
            _retry(item, rec, drop, now)
        else:
            try:
                await send(rec["src"], msg)
            except LookupError:
                rec["restore_error"] = "source_unavailable"
                drop()
            except Exception as exc:  # noqa: BLE001
                if _AMBIGUOUS_SEND.search(str(exc)):
                    rec["out"] = "restore_unconfirmed"      # شاید رسیده باشد
                    drop()
                else:
                    item["st"] = "queued"
                    _retry(item, rec, drop, now)
            else:
                rec["restored"], rec["out"] = True, "restored"   # فقط پس از تأیید موفقیت ارسال
                rec.pop("restore_error", None)
                drop()
                done += 1
        _persist(state)
    return done


def _retry(item, rec, drop, now):
    item["tries"] = int(item.get("tries", 0)) + 1
    item["after"] = now + 60 * item["tries"]
    if item["tries"] >= RESTORE_TRIES:
        rec["restore_error"] = "send_failed"
        drop()


def load_into(data, loaded):
    """بارگذاری ایمن فیلدهای مدیر تکراری از state ذخیره‌شده (داده‌ی خراب = شروع خالی؛ هرگز استثنا نمی‌دهد)."""
    log, rs = loaded.get("dm_log"), loaded.get("dm_restore")
    data["dm_log"] = [r for r in log if isinstance(r, dict) and isinstance(r.get("id"), str)][-LOG_CAP:] if isinstance(log, list) else []
    data["dm_restore"] = [x for x in rs if isinstance(x, dict) and isinstance(x.get("id"), str)][-RESTORE_CAP:] if isinstance(rs, list) else []


def render_case(row):
    """متن فارسی یک مورد برای پنل/ادمین (شامل متن پیام؛ فقط به چت خصوصی مدیر بفرستید)."""
    names = {NEW: "خبر مستقل", DUPLICATE: "تکرار قطعی", UPDATE: "خبر تکمیلی", REVIEW: "نیازمند بررسی"}
    d, m = row["diff"], row.get("metrics") or {}
    lines = [f"🔎 {names.get(row['decision'], row['decision'])} (اطمینان {int(row['confidence'] * 100)}٪)",
             "دلیل: " + "، ".join(map(str, row["reasons"]))]
    if m:
        lines.append(f"شباهت واژگانی: {int(m.get('wo_min', 0) * 100)}٪" + (f" | شباهت معنایی: {row['sem']}" if row.get("sem") else ""))
    extra = []
    if d["new_numbers"]:
        extra.append(f"{d['new_numbers']} عدد جدید")
    if d["new_places"]:
        extra.append(f"{d['new_places']} مکان جدید")
    if d["markers"]:
        extra.append("نشانه: " + "، ".join(d["markers"]))
    if extra:
        lines.append("تفاوت‌ها: " + "، ".join(extra))
    lines.append("\nپیام جدید:\n" + row["new_text"])
    if row.get("old_text"):
        lines.append("\nپیام مشابه قبلی:\n" + row["old_text"])
    lines.append("\nاعمال‌شده روی انتشار: " + ("بله" if row["applied"] else "خیر (حالت shadow)"))
    return "\n".join(lines)


def from_env():
    mode = (os.environ.get("DUP_MANAGER", "") or "shadow").strip().lower()
    policy = (os.environ.get("DUP_POLICY", "") or "conservative").strip().lower()
    if mode == "off" or mode not in MODES:
        return NullManager()
    return DupManager(mode, policy)
