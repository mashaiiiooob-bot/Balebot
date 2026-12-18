"""«نبض جهان»: یک پیام سنجاق‌شده‌ی زنده در کانال که به‌جای پیام جدید، همان‌جا ویرایش می‌شود (editMessageText).

محتوا: نمودار شدت خبرها در چند ساعت اخیر، فوری‌ترین/مهم‌ترین خبرهای اخیر، داغ‌ترین موضوع و ساعت دایجست بعدی.

اصول (هم‌سو با digest.py):
- فقط «خلاصه‌ی یک‌جمله‌ایِ بدون منبع» و اهمیت/موضوع از حافظه‌ی RAM همین اجرا خوانده می‌شود؛ هیچ متنی در state یا لاگ نوشته نمی‌شود.
  در state فقط چند «عدد» می‌ماند: شناسه‌ی پیام، زمان آخرین ویرایش و امتیاز ساعتی نمودار (کلیدهای pulse_* در alerts).
- شکست هرگز مسیر اصلی ارسال را مختل نمی‌کند؛ پیام نبض از کلاینت واقعیِ بله می‌رود (نه FanoutBale)، پس به تلگرام فوروارد،
  وارد دفتر تحویل یا دایجست نمی‌شود.
- شبکه (execute) در thread اجرا می‌شود و به state دست نمی‌زند؛ همه‌ی تغییرات state (plan/apply) در حلقه‌ی اصلی انجام می‌شود.
"""
import hashlib
import os
import time
from collections import Counter
from datetime import datetime, timezone

import digest as digest_mod
import presentation as pres

_BARS = "▁▂▃▄▅▆▇█"
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_HB = "pulse_hb:"                       # alerts["pulse_hb:<ساعت-epoch>"] = امتیاز آن ساعت (عدد)
K_MID, K_DEST, K_TS, K_CREATED = "pulse_mid", "pulse_dest", "pulse_ts", "pulse_created"
CREATE_COOLDOWN_S = 6 * 3600            # سقف ساخت پیام تازه (اگر ویرایش کار نکند، کانال پر از پیام نبض نشود)
REFRESH_S = 1800                        # حتی بدون تغییر محتوا، هر نیم‌ساعت ساعتِ «به‌روزرسانی» تازه می‌شود
KEEP_HB_HOURS = 26


def fa(value):
    return str(value).translate(_FA)


def _flag(name, default="off"):
    return (os.environ.get(name, "").strip() or default).lower() in ("1", "on", "true", "yes", "روشن")


def _num(name, default, lo=None):
    try:
        v = float(os.environ.get(name, "").strip() or default)
    except ValueError:
        v = float(default)
    return max(lo, v) if lo is not None else v


def weight(imp):
    """وزن یک خبر در «شدت». اهمیت نامشخص (AI در دسترس نبود) = ۱."""
    if isinstance(imp, bool) or not isinstance(imp, int):
        return 1
    return {5: 6, 4: 3, 3: 1, 2: 1}.get(imp, 0)


def heartbeat(alerts, items, now, hours=12):
    """امتیاز هر ساعتِ N ساعت اخیر (قدیمی‌ترین اول). امتیاز ماندگار (اجراهای قبلی) و RAM با max ادغام می‌شود؛
    خروجی: (فهرست امتیازها، آیا alerts تغییر کرد). ساعت‌های خیلی قدیمی از alerts پاک می‌شوند."""
    h_now = int(now // 3600)
    ram = {}
    for i in items:
        h = int(i.get("t", 0) // 3600)
        ram[h] = ram.get(h, 0) + weight(i.get("imp"))
    out, changed = [], False
    for h in range(h_now - hours + 1, h_now + 1):
        key = f"{_HB}{h}"
        try:
            prev = int(alerts.get(key, 0) or 0)
        except (TypeError, ValueError):
            prev = 0
        val = max(prev, ram.get(h, 0))
        if val != prev:
            alerts[key] = val
            changed = True
        out.append(val)
    for k in [k for k in list(alerts) if isinstance(k, str) and k.startswith(_HB)]:
        try:
            old = int(k[len(_HB):]) < h_now - KEEP_HB_HOURS
        except ValueError:
            old = True
        if old:
            del alerts[k]
            changed = True
    return out, changed


def sparkline(values):
    vmax = max(max(values or [0]), 10)          # کف ۱۰: روز آرام، نمودار آرام نشان می‌دهد
    out = []
    for v in values:
        out.append(_BARS[0] if v <= 0 else _BARS[min(7, max(1, round(v / vmax * 7)))])
    return "".join(out)


def next_digest_hour(local_hour, hours):
    if not hours:
        return None
    for h in hours:
        if h > local_hour:
            return h
    return hours[0]


def hot_topic(items):
    cnt = Counter(i.get("topic") for i in items if i.get("topic") in pres.TOPICS)
    if not cnt:
        return None
    key, n = cnt.most_common(1)[0]
    return (key, n) if n >= 2 else None


def _short(s, limit=140):
    s = " ".join(str(s or "").split())
    return s if len(s) <= limit else s[:limit].rstrip() + "…"


def build(pick, window_items, spark, hb_hours, local, digest_hours=(), signature=""):
    """(متن کامل, هش محتوا بدون خط ساعت). pick از Digest.pick() می‌آید (اول اهمیت)."""
    reds = [i for i in pick if i.get("imp") == 5][:2]
    oranges = [i for i in pick if i.get("imp") == 4][:3]
    lines = ["🌍 نبض جهان", "", f"📈 شدت خبرها در {fa(hb_hours)} ساعت اخیر: {spark}", ""]
    for i in reds:
        lines.append("🔴 " + _short(i["sum"]))
    for i in oranges:
        lines.append("🟠 " + _short(i["sum"]))
    if not reds and not oranges:
        lines.append("فعلاً خبر فوری یا مهمِ تازه‌ای نداریم.")
    extra = []
    ht = hot_topic(window_items)
    if ht:
        extra.append(f"🔥 داغ‌ترین موضوع: #{pres.TOPICS[ht[0]]} ({fa(ht[1])} خبر)")
    nh = next_digest_hour(local.hour, list(digest_hours))
    if nh is not None:
        extra.append(f"⏱ مرور خبرهای مهم بعدی: ساعت {fa(f'{nh:02d}:00')}")
    body = "\n".join(lines + ([""] + extra if extra else []))
    text = body + "\n\n" + f"🔄 به‌روزرسانی: {fa(local.strftime('%H:%M'))} (وقت تهران)"
    if signature:
        text += "\n\n" + signature
    return text, hashlib.sha1(body.encode("utf-8")).hexdigest()


def _dest_id(dest):
    return int(hashlib.sha256(str(dest).encode("utf-8")).hexdigest()[:8], 16)


class Pulse:
    def __init__(self, enabled=False, interval=180, window_h=4.0, hb_hours=12, pin=True):
        self.enabled, self.interval, self.window_h = enabled, interval, window_h
        self.hb_hours, self.pin = int(hb_hours), pin
        self.last_hash, self.fails, self.next_try, self.last_error = None, 0, 0.0, None
        self.stats = {"edits": 0, "created": 0, "pinned": 0, "errors": 0}

    @classmethod
    def from_env(cls):
        return cls(enabled=_flag("PULSE"), interval=_num("PULSE_INTERVAL", 180, 60), window_h=_num("PULSE_WINDOW_H", 4, 0.5),
                   hb_hours=int(_num("PULSE_HB_HOURS", 12, 4)), pin=_flag("PULSE_PIN", "on"))

    def status(self):
        return {"enabled": self.enabled, **self.stats, "last_error": self.last_error}

    # ---- حلقه‌ی اصلی: تصمیم‌گیری (می‌تواند alerts را تغییر دهد) ----
    def plan(self, state, store, *, signature="", dest="", digest_hours="9,15,21", now=None):
        if not self.enabled or not dest:
            return None
        now = time.time() if now is None else now
        if now < self.next_try:
            return None
        items = list(getattr(store, "items", None) or [])
        if not items:
            return None                                  # هنوز چیزی ندیده‌ایم؛ پیامِ قبلی (اجرای قبل) همان‌طور می‌ماند
        alerts = state.data.setdefault("alerts", {})
        hb, changed = heartbeat(alerts, items, now, self.hb_hours)
        if changed:
            state.dirty = True
        window = [i for i in items if now - i["t"] <= self.window_h * 3600]
        pick = store.pick(now, self.window_h, 10)
        local = pres.tehran_now(datetime.fromtimestamp(now, timezone.utc))
        text, h = build(pick, window, sparkline(hb), self.hb_hours, local, digest_mod.parse_hours(digest_hours), signature)
        destid = _dest_id(dest)
        mid = int(alerts.get(K_MID) or 0) if alerts.get(K_DEST) == destid else 0
        last_ts = float(alerts.get(K_TS) or 0)
        if mid:
            if now - last_ts < self.interval or (h == self.last_hash and now - last_ts < REFRESH_S):
                return None
        elif now - float(alerts.get(K_CREATED) or 0) < CREATE_COOLDOWN_S:
            return None
        return {"text": text, "hash": h, "mid": mid, "chat": dest, "destid": destid, "pin": self.pin}

    # ---- thread: فقط شبکه، بدون دست‌زدن به state ----
    def execute(self, real, plan):
        chat = plan["chat"]
        if plan["mid"]:
            try:
                real._post("editMessageText", {"chat_id": chat, "message_id": plan["mid"], "text": plan["text"]})
                return {"action": "edit", "ok": True}
            except Exception as exc:                     # noqa: BLE001
                return {"action": "edit", "ok": False, "err": str(exc)[:80]}
        try:
            res = real.send_text(chat, plan["text"], silent=True)
        except Exception as exc:                         # noqa: BLE001
            return {"action": "create", "ok": False, "sent": getattr(exc, "delivered", None) is not False, "err": str(exc)[:80]}
        mid = (res or {}).get("message_id") if isinstance(res, dict) else None
        pinned = False
        if mid and plan.get("pin"):
            for extra in ({"disable_notification": "true"}, {}):
                try:
                    real._post("pinChatMessage", {"chat_id": chat, "message_id": mid, **extra})
                    pinned = True
                    break
                except Exception:                        # noqa: BLE001  سنجاق‌نشدن مهم نیست (ربات دسترسی ندارد)
                    continue
        return {"action": "create", "ok": bool(mid), "sent": True, "mid": mid, "pinned": pinned, "err": None if mid else "no_message_id"}

    # ---- حلقه‌ی اصلی: ثبت نتیجه ----
    def apply(self, state, plan, res, now=None):
        now = time.time() if now is None else now
        alerts = state.data.setdefault("alerts", {})
        st = self.stats
        if res.get("action") == "edit":
            if res.get("ok"):
                st["edits"] += 1
                self.fails, self.last_hash, self.last_error = 0, plan["hash"], None
                alerts[K_TS] = now
                state.dirty = True
                return
            st["errors"] += 1
            self.fails += 1
            self.last_error = res.get("err")
            self.next_try = now + 60
            if self.fails >= 3:                          # پیام دیگر قابل ویرایش نیست (حذف شده/دسترسی): دور بعد پیام تازه (با سقف ساخت)
                alerts[K_MID] = 0
                self.fails = 0
                state.dirty = True
            return
        if res.get("sent"):
            alerts[K_CREATED] = now
            state.dirty = True
        if res.get("ok") and res.get("mid"):
            alerts[K_MID], alerts[K_DEST], alerts[K_TS] = int(res["mid"]), plan["destid"], now
            self.fails, self.last_hash, self.last_error = 0, plan["hash"], None
            st["created"] += 1
            st["pinned"] += 1 if res.get("pinned") else 0
        else:
            st["errors"] += 1
            self.last_error = res.get("err")
            self.next_try = now + 300
        if state.dirty:
            state.save()                                  # شناسه‌ی پیام فوراً ماندگار شود (ریستارتِ پیش از ذخیره = پیام تکراری)
