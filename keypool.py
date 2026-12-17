"""استخر کلیدهای API: برای هر سرویس چند کلید (پنل ربات + متغیرهای محیطی) به‌ترتیب مصرف می‌شوند.

- همیشه اولین کلیدِ «قابل‌استفاده» برداشته می‌شود؛ تا سهمیه‌ی روزانه‌اش تمام نشود سراغ کلید بعدی نمی‌رود.
- تمام‌شدن سهمیه را خودِ سرویس اعلام می‌کند (۴۲۹ روزانه / ۴۰۲)؛ کلید تا زمان تازه‌شدن سهمیه کنار می‌رود و بعد برمی‌گردد.
- ۴۲۹ِ دقیقه‌ای کلید را عوض نمی‌کند. کلید ردشده (۴۰۱/۴۰۳) یک ساعت کنار گذاشته می‌شود.
- AI_LIMIT_<NAME> (اختیاری) سقف روزانه‌ی «هر کلید» است.
- در state فقط هشِ کوتاهِ کلید ذخیره می‌شود؛ کلید خام هرگز ذخیره یا لاگ نمی‌شود.
"""
import calendar
import hashlib
import json
import os
import re
import threading
import time

import requests

STATE_KEY = "ai_keys"
EXTRA = {}          # {ENV: [کلیدهای افزوده از پنل]}؛ api_keys پرش می‌کند (برای semantic)
_STATE = None
_LOCK = threading.RLock()
_ACCOUNTS = {}

DAILY = re.compile(r"per[ _-]?day|\(rpd\)|\(tpd\)|daily|neurons|insufficient_quota")


def bind(state):
    """وضعیت مصرف کلیدها در state.data نگه داشته می‌شود تا با ریستارت فراموش نشود."""
    global _STATE
    _STATE = state


def split(value):
    """یک یا چند کلید جداشده با ویرگول، ; ، فاصله یا خط جدید."""
    if isinstance(value, (list, tuple)):
        return list(dict.fromkeys(k for v in value for k in split(v)))
    return list(dict.fromkeys(k for k in re.split(r"[,;\s]+", str(value or "")) if k))


def env_keys(env):
    """ENV و سپس ENV_2 تا ENV_20."""
    return split([os.environ.get(env, "")] + [os.environ.get(f"{env}_{i}", "") for i in range(2, 21)])


def collect(env, extra=None):
    """کلیدهای پنل اول، سپس متغیرهای محیطی (بدون تکرار)."""
    extra = EXTRA.get(env) if extra is None else extra
    return split(split(extra) + env_keys(env))


def kid(key):
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def _utc_midnight(now):
    return (int(now) // 86400 + 1) * 86400


def _pacific_midnight(now):
    """سهمیه‌ی روزانه‌ی Gemini نیمه‌شبِ Pacific تازه می‌شود."""
    try:
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        local = datetime.fromtimestamp(now, ZoneInfo("America/Los_Angeles"))
        nxt = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return nxt.timestamp()
    except Exception:                                           # noqa: BLE001
        return calendar.timegm(time.gmtime(_utc_midnight(now - 8 * 3600))) + 8 * 3600


def classify(provider, status, data, hint=None, now=None):
    """→ (علت "dead"|"quota"، تا چه زمانی) یا None (کلید همچنان قابل‌استفاده است)."""
    now = now or time.time()
    data = data if isinstance(data, dict) else {}
    text = json.dumps({k: v for k, v in data.items() if k != "_rl"}, default=str).lower()
    if status == 401 or (status == 403 and provider != "nvidia") or (status == 400 and "api_key_invalid" in text):
        return "dead", now + 3600
    if status == 402:
        return "quota", _utc_midnight(now)
    if status != 429:
        return None
    rl = data.get("_rl") or {}
    zero = str(rl.get("x-ratelimit-remaining-requests-day", "")) == "0" or (
        provider == "groq" and str(rl.get("x-ratelimit-remaining-requests", "")) == "0")     # در Groq این سربرگ «روزانه» است
    if not (zero or DAILY.search(text)):
        return None
    if provider == "gemini":
        return "quota", _pacific_midnight(now)
    if provider == "groq":                                      # پنجره‌ی روزانه‌ی Groq لغزان است
        return "quota", now + max(60.0, min(86400.0, hint or 3600.0))
    return "quota", _utc_midnight(now)


class KeyPool:
    def __init__(self, keys, persist=True):
        self.keys = split(keys)
        self.persist = persist
        self._local = {}
        self._strikes = {}

    def _rec(self, scope, key):
        if self.persist and _STATE is not None:
            store = _STATE.data.get(STATE_KEY)
            if not isinstance(store, dict):
                store = _STATE.data[STATE_KEY] = {}
        else:
            store = self._local
        return store.setdefault(scope, {}).setdefault(kid(key), {})

    def _dirty(self):
        if self.persist and _STATE is not None:
            _STATE.dirty = True

    def status(self, scope, key, cap=None):
        """→ ("ok"|"dead"|"quota"، تا چه زمانی)."""
        with _LOCK:
            r, now = self._rec(scope, key), time.time()
            if r.get("until", 0) > now:
                return r.get("why", "quota"), r["until"]
            if cap and r.get("day") == time.strftime("%Y-%m-%d", time.gmtime(now)) and r.get("n", 0) >= cap:
                return "quota", _utc_midnight(now)
            return "ok", 0

    def current(self, scope, cap=None):
        return next((k for k in self.keys if self.status(scope, k, cap)[0] == "ok"), None)

    def count(self, scope, key):
        with _LOCK:
            r, day = self._rec(scope, key), time.strftime("%Y-%m-%d", time.gmtime())
            if r.get("day") != day:
                r["day"], r["n"] = day, 0
            r["n"] += 1
            self._dirty()

    def block(self, scope, key, why, until):
        with _LOCK:
            self._rec(scope, key).update(why=why, until=round(until))
            self._dirty()

    def report(self, provider, scope, key, status, data=None, hint=None):
        """نتیجه‌ی درخواست؛ True یعنی این کلید کنار رفت و باید سراغ کلید بعدی رفت."""
        slot, now = (scope, key), time.time()
        if status == 200:
            self._strikes.pop(slot, None)
            return False
        verdict = classify(provider, status, data, hint)
        if not verdict and status == 429:
            # سرویسی که علت را نمی‌گوید: ۶ خطای پشت‌سرهم در بیش از ۱۰ دقیقه = تمام‌شده؛ یک ساعت بعد دوباره آزموده می‌شود
            n, first = self._strikes.get(slot, (0, now))
            self._strikes[slot] = (n + 1, first)
            if n + 1 >= 6 and now - first >= 600:
                verdict = "quota", now + 3600
        if not verdict:
            return False
        self._strikes.pop(slot, None)
        self.block(scope, key, *verdict)
        return True


def cloudflare_auth(entry):
    """→ (account_id, token). قالب کلید: «token» یا «account_id:token»."""
    m = re.match(r"^([0-9a-fA-F]{32}):(.+)$", entry)
    if m:
        return m.group(1), m.group(2)
    if entry in _ACCOUNTS:
        return _ACCOUNTS[entry], entry
    fixed = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    primary = env_keys("CLOUDFLARE_API_TOKEN")[:1]
    if fixed and primary == [entry]:
        return fixed, entry
    try:
        r = requests.get("https://api.cloudflare.com/client/v4/accounts", headers={"Authorization": f"Bearer {entry}"}, timeout=20)
        res = r.json().get("result", []) if r.status_code == 200 else []
        acct = res[0]["id"] if res else ""
    except Exception:                                           # noqa: BLE001
        acct = ""
    if acct:
        _ACCOUNTS[entry] = acct
    return acct or fixed, entry
