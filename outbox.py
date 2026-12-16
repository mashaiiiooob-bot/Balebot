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

import requests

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
    async def aclaim(self, key, ref=""): return True
    async def adone(self, key): pass
    async def arelease(self, key): pass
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

    async def aclaim(self, key, ref=""):
        return self.claim(key, ref)

    async def adone(self, key):
        self.done(key)

    async def arelease(self, key):
        self.release(key)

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


class RemoteLedger(Ledger):
    """دفتر مشترک روی Supabase (supabase/ledger.sql + Edge Function balebot-ledger).

    ادعا یک INSERT ... ON CONFLICT اتمیک در Postgres است: همه‌ی ران‌ها (حتی هم‌پوشان) روی یک «حقیقت» توافق می‌کنند و
    پایداری فوری است؛ پس دیگر لازم نیست پیش از هر پیام روی گیت push شود (چند ثانیه → چند ده میلی‌ثانیه).
    Supabase در دسترس نبود → تنزل ملایم به رفتار Ledger محلی (ادعای محلی + push گیت)؛ ارسال هرگز متوقف نمی‌شود.
    هر ادعای محلی هم‌چنان آینه می‌شود، پس state گیت (و دروازه‌ی زودهنگام poll.py) همیشه خبر دارد.
    """

    def __init__(self, state, url, key, session=None, sending_ttl=None, timeout=(3, 6), **kw):
        super().__init__(state, **kw)
        self.url, self.key = url, key
        self.session = session or requests.Session()
        self.sending_ttl = int(sending_ttl or float(os.environ.get("LEDGER_SENDING_TTL_MIN", "30") or 30) * 60)
        self.timeout = timeout
        self._refs = {}                 # key → ref ادعای راه‌دورِ همین ران (برای done/release)
        self._remote_ok = False         # آخرین ادعا روی سرور تأیید شد → flush نیازی به push گیت ندارد
        self._rfail, self._rskip_until = 0, 0.0
        self.c.update({"remote_claimed": 0, "remote_taken": 0, "remote_down": 0, "remote_done_fail": 0, "remote_release_fail": 0})

    def _call(self, op, key, ref, force=False, **extra):
        """True/False = جواب سرور؛ None = در دسترس نبود/نامعتبر (هیچ‌وقت exception نمی‌دهد)."""
        if not force and time.monotonic() < self._rskip_until:
            return None
        try:
            r = self.session.post(self.url, json={"op": op, "key": key, "ref": ref, **extra},
                                  headers={"x-ingest-key": self.key}, timeout=self.timeout)
            if r.status_code >= 400:
                raise RuntimeError(f"http {r.status_code}")
            data = r.json().get("data")
            if not isinstance(data, bool):
                raise RuntimeError("bad payload")
        except Exception as exc:                    # noqa: BLE001  (متن خطای requests شامل URL است؛ فقط نوع)
            self._rfail += 1
            if self._rfail >= 3:                    # مدار-شکن: سرور خراب/کلید غلط؛ ۲ دقیقه تلاش نکن
                self._rskip_until = time.monotonic() + 120
                log.warning("Ledger remote failing (%s); local-only for 2 min", type(exc).__name__)
            return None
        self._rfail = 0
        return data

    async def aclaim(self, key, ref=""):
        if not key:
            return True
        ref = str(ref)[:40]
        if self.known(key):                         # مسیر سریعِ محلی (آینه‌ی ادعاهای قبلی)
            self.c["hit"] += 1
            return False
        res = await asyncio.to_thread(self._call, "claim", key, ref, sent_ttl=self.ttl, sending_ttl=self.sending_ttl)
        if res is False:                            # کس دیگری (ران دیگر/تلاش قبلی) صاحب این محتواست
            self.c["remote_taken"] += 1
            self.d[key] = {"t": int(self.clock()), "s": "sent", "r": ref}   # کش محلی: دفعه‌ی بعد بدون شبکه رد می‌شود
            self.state.dirty = True
            self._remote_ok = False
            return False
        self._refs[key] = ref                       # True یا None(نامشخص): احتمالاً ردیف با ref ما وجود دارد؛ done/release امن‌اند
        self._remote_ok = res is True
        self.c["remote_claimed" if res is True else "remote_down"] += 1
        return super().claim(key, ref)              # آینه‌ی محلی (و ادعای اصلی در حالت تنزل)

    async def flush(self):
        if self._remote_ok:                         # پایداری را سرور تضمین کرده؛ push گیت لازم نیست
            self._remote_ok = False
            self.state.save()
            return True
        return await super().flush()

    async def adone(self, key):
        self.done(key)
        ref = self._refs.pop(key, None)
        if ref is not None and not await asyncio.to_thread(self._call, "done", key, ref) is True:
            self.c["remote_done_fail"] += 1         # فقط حسابداری؛ ردیف sending هم همان‌قدر مانع تکرار است (و محلی sent است)

    async def arelease(self, key):
        self.release(key)
        ref = self._refs.pop(key, None)
        if ref is None:
            return
        for _ in range(3):                          # باید قطعی شود وگرنه پیام تا انقضای sending (۳۰ دقیقه) قفل می‌ماند
            if await asyncio.to_thread(self._call, "release", key, ref, True) is not None:
                return
            await asyncio.sleep(0.5)
        self.c["remote_release_fail"] += 1
        log.warning("Ledger remote release failed; row self-heals after %d s", self.sending_ttl)

    def stats(self):
        return {**super().stats(), "remote": True, "remote_skip": time.monotonic() < self._rskip_until}


def from_env(state):
    """LEDGER_URL + LEDGER_KEY تنظیم باشد → دفتر مشترک روی Supabase؛ وگرنه دفتر محلی (گیت)."""
    url = os.environ.get("LEDGER_URL", "").strip()
    key = os.environ.get("LEDGER_KEY", "").strip()
    return RemoteLedger(state, url, key) if url and key else Ledger(state)


async def send_once(ledger, key, ref, do_send):
    """ارسالِ حداکثر-یک‌باره.
    - محتوا قبلاً رفته/ادعا شده → AlreadyDelivered
    - موفق → done
    - خطای قطعی (نرسیده) → ادعا آزاد و همان خطا برای منطق تلاش مجدد قدیمی
    - خطای نامشخص (سیاست skip) → ادعا می‌ماند و Unconfirmed
    """
    if not await ledger.aclaim(key, ref):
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
        await ledger.arelease(key)
        raise
    await ledger.adone(key)
