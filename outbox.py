"""دفتر تحویل (Delivery Ledger): ضمانت «هر محتوا حداکثر یک‌بار» مستقل از هر هوش مصنوعی.

چرا لازم است؟  تشخیص شباهت (dedupe/semantic/analyst/dup_manager) تصمیمِ احتمالاتی است و عمداً fail-open طراحی شده
(خطای AI = منتشر شود). اما «این دقیقاً همان متنی است که همین الان فرستادم؟» یک سؤال قطعی است و باید با یک جدول هش
جواب داده شود؛ نه با مدل. این ماژول همین لایه‌ی قطعی است و دو کار می‌کند:

۱) دروازه‌ی محتوای یکسان: کلید = هش متنِ نرمال‌شده (+ نوع/اندازه‌ی مدیا). اگر قبلاً ارسال شده یا «در حال ارسال» بوده
   → رد فوری، بدون هیچ فراخوانی AI (هم تکرار صفر می‌شود، هم سریع‌تر و ارزان‌تر).
۲) ادعای ارسال (write-ahead claim): پیش از فرستادن به بله، «قصد ارسال» در state ثبت و (در GitHub Actions) همان لحظه
   روی شاخه‌ی state پوش می‌شود. اگر ران وسط کار بمیرد، ران بعدی «sending» را هم «ارسال‌شده» حساب می‌کند و دوباره نمی‌فرستد.
   (ثبت «sent» بعد از ارسال لازم نیست پایدار باشد؛ چون هر دو وضعیت یعنی «نفرست».)

خطای نامشخص (timeout بعد از ارسال، قطع ارتباط، ۵۰۴): ممکن است بله پیام را گرفته باشد؛ ارسال مجدد = تکراری.
سیاست پیش‌فرض LEDGER_AMBIGUOUS=skip: دوباره نمی‌فرستد، شمارنده و هشدار می‌دهد. با =retry رفتار قدیمی برمی‌گردد.

در state فقط هش نمکی ذخیره می‌شود؛ متن هرگز.
"""
import asyncio
import hashlib
import logging
import os
import re
import subprocess
import time

import dedupe

log = logging.getLogger("outbox")

TTL_S = int(float(os.environ.get("LEDGER_TTL_H", "24") or 24) * 3600)
CAP = int(os.environ.get("LEDGER_CAP", "4000") or 4000)

_WORDS = re.compile(r"\w+")


class Skip(Exception):
    """پیام نباید (دوباره) فرستاده شود؛ خطا نیست و نباید در شمارنده‌ی شکست یا تلاش مجدد حساب شود."""


class AlreadyDelivered(Skip):
    """همین محتوا قبلاً فرستاده شده یا ادعای ارسالش ثبت شده است."""


class Unconfirmed(Skip):
    """ارسال با خطای نامشخص قطع شد؛ بله ممکن است پیام را گرفته باشد. (سیاست skip)"""


def normalize(text):
    """متن → دنباله‌ی واژه‌ها با حفظ ترتیب. فرق‌های بی‌اهمیت (لینک، @، #، اعراب، ی/ک عربی، نیم‌فاصله، ارقام فارسی/عربی،
    علائم نگارشی، فاصله‌ها) حذف می‌شود؛ ترتیب واژه‌ها و مرز عددها حفظ می‌شود (بر خلاف dedupe.tokens که مجموعه‌ی ریشه‌هاست)."""
    t = dedupe._NOISE.sub(" ", text or "").lower().translate(dedupe._DIGITS).translate(dedupe._NORM)
    t = dedupe._DIAC.sub("", t)
    return " ".join(_WORDS.findall(t))


def content_key(text, kind="", size=0):
    salt = (os.environ.get("TG_API_HASH", "") + "|ledger").encode()
    body = normalize(text)
    if not body:
        return ""
    media = f"{kind}:{int(size or 0)}" if kind else ""
    return hashlib.blake2b(salt + body.encode() + b"\x1f" + media.encode(), digest_size=10).hexdigest()


class NullLedger:
    """وقتی دفتر ساخته نشده (تست‌ها/ابزارها)؛ هیچ‌کاری نمی‌کند."""
    enabled = False
    policy = "retry"

    def key(self, *a, **k): return ""
    def known(self, key): return None
    def claim(self, key, ref=""): return True
    def done(self, key): pass
    def release(self, key): pass
    def classify_failure(self, exc): return "retry"
    async def flush(self): return True
    def stats(self): return {"enabled": False}


class Ledger:
    enabled = True

    def __init__(self, state, ttl=TTL_S, cap=CAP, policy=None, durable=None, clock=time.time, pusher=None):
        self.state = state
        self.d = state.data.setdefault("ledger", {})
        self.ttl, self.cap, self.clock = ttl, cap, clock
        pol = (policy or os.environ.get("LEDGER_AMBIGUOUS", "skip")).strip().lower()
        self.policy = pol if pol in ("skip", "retry") else "skip"
        if durable is None:
            mode = os.environ.get("LEDGER_DURABLE", "auto").strip().lower()
            durable = (mode == "on") or (mode == "auto" and os.environ.get("GITHUB_ACTIONS") == "true"
                                         and os.path.isdir("state") and os.path.exists("save_state.sh"))
        self.durable = bool(durable)
        self._push = pusher or self._git_push
        self._fail_streak, self._skip_until = 0, 0.0
        self.c = {"hit": 0, "claimed": 0, "done": 0, "released": 0, "unconfirmed": 0, "flush_ok": 0, "flush_fail": 0}
        self._prune()

    # ---------------------------------------------------------------- کلید و پرس‌وجو
    def key(self, text, kind="", size=0):
        return content_key(text, kind, size)

    def known(self, key):
        """None | 'sending' | 'sent' (فقط ورودی‌های منقضی‌نشده)."""
        if not key:
            return None
        rec = self.d.get(key)
        if rec and self.clock() - rec.get("t", 0) <= self.ttl:
            return rec.get("s")
        return None

    # ---------------------------------------------------------------- چرخه‌ی ارسال
    def claim(self, key, ref=""):
        """اتمیک (حلقه‌ی asyncio تک‌نخی است و بین بررسی و ثبت await نیست). False = قبلاً ادعا/ارسال شده."""
        if not key:
            return True                          # بدون متن قابل‌کلیدگذاری: مسیر قدیمی
        if self.known(key):
            self.c["hit"] += 1
            return False
        self.d[key] = {"t": int(self.clock()), "s": "sending", "r": str(ref)[:40]}
        self.c["claimed"] += 1
        self.state.dirty = True
        return True

    def done(self, key):
        rec = self.d.get(key) if key else None
        if rec:
            rec["s"] = "sent"
            rec["t"] = int(self.clock())
            self.c["done"] += 1
            self.state.dirty = True
            self._prune()

    def release(self, key):
        """فقط وقتی «قطعاً ارسال نشد» (delivered=False)."""
        if key and self.d.pop(key, None) is not None:
            self.c["released"] += 1
            self.state.dirty = True

    def classify_failure(self, exc):
        """'retry' = امن است دوباره تلاش شود؛ 'unconfirmed' = ممکن است رسیده باشد."""
        delivered = getattr(exc, "delivered", False)       # خطاهای غیر-بله (دانلود/تبدیل مدیا) پیش از هر ارسالی رخ می‌دهند
        partial = bool(getattr(exc, "partial", False))
        if (delivered is None or partial) and self.policy == "skip":
            return "unconfirmed"
        return "retry"

    # ---------------------------------------------------------------- پایداری
    def _prune(self):
        now = self.clock()
        if len(self.d) > self.cap or any(now - v.get("t", 0) > self.ttl for v in list(self.d.values())[:50]):
            for k in [k for k, v in self.d.items() if now - v.get("t", 0) > self.ttl]:
                del self.d[k]
            if len(self.d) > self.cap:
                for k, _ in sorted(self.d.items(), key=lambda kv: kv[1].get("t", 0))[: len(self.d) - self.cap]:
                    del self.d[k]
            self.state.dirty = True

    def _git_push(self):
        """فقط اسکریپت را اجرا می‌کند (در thread). نوشتن فایل state باید قبلاً روی حلقه‌ی asyncio انجام شده باشد."""
        try:
            r = subprocess.run(["bash", "save_state.sh"], capture_output=True, timeout=25)
            return r.returncode == 0
        except Exception:                          # noqa: BLE001
            return False

    async def flush(self):
        """ادعای ثبت‌شده را قبل از ارسال پایدار می‌کند. شکست → هشدار در لاگ، ولی ارسال متوقف نمی‌شود (تنزل ملایم)."""
        self.state.save()                       # روی حلقه (نه thread): تسک‌های دیگر هم‌زمان state را تغییر می‌دهند
        if not self.durable:
            return True
        if time.monotonic() < self._skip_until:   # مدار-شکن: گیت‌هاب خراب/کند است؛ هر پیام ۲۵ ثانیه معطل نمی‌ماند
            self.c["flush_skipped"] = self.c.get("flush_skipped", 0) + 1
            return False
        ok = await asyncio.to_thread(self._push)
        self.c["flush_ok" if ok else "flush_fail"] += 1
        if ok:
            self._fail_streak = 0
        else:
            self._fail_streak += 1
            if self._fail_streak >= 3:
                self._skip_until = time.monotonic() + 300
                log.warning("Ledger durable flush failed %d times; local-only for 5 min", self._fail_streak)
            else:
                log.warning("Ledger flush failed; claim is local-only until next state save")
        return ok

    def stats(self):
        return {"enabled": True, "policy": self.policy, "durable": self.durable, "size": len(self.d), **self.c}


async def send_once(ledger, key, ref, do_send):
    """ارسالِ حداکثر-یک‌باره.
    - محتوا قبلاً رفته/ادعا شده → AlreadyDelivered
    - موفق → done
    - خطای قطعی (نرسیده) → ادعا آزاد و همان خطا برای منطق تلاش مجدد قدیمی
    - خطای نامشخص (سیاست skip) → ادعا می‌ماند و Unconfirmed
    """
    if not ledger.claim(key, ref):
        raise AlreadyDelivered(ref)
    await ledger.flush()
    try:
        await do_send()
    except asyncio.CancelledError:
        raise                                       # لغو وسط ارسال: نامشخص؛ ادعا می‌ماند (بدتر از یک ارسال گم‌شده نیست)
    except Exception as exc:                        # noqa: BLE001
        if ledger.classify_failure(exc) == "unconfirmed":
            ledger.c["unconfirmed"] += 1
            raise Unconfirmed(str(exc)) from exc
        ledger.release(key)
        raise
    ledger.done(key)
