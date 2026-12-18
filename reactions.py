"""دکمه‌های زیر پستِ تلگرام: (۱) دکمه‌ی لینک (کانال بله، اشتراک‌گذاری) و (۲) واکنش‌های شمارنده‌دار 👍 🔥 😢.

اصول:
- لینک‌ها بدون هیچ حالت و callback کار می‌کنند؛ واکنش‌ها فقط وقتی روشن می‌شوند که پنل (getUpdates) در همین اجرا زنده باشد
  (وگرنه ضربه‌ها بی‌پاسخ می‌ماند). تا آن لحظه پست‌ها فقط دکمه‌ی لینک می‌گیرند.
- هر کاربر روی هر پست یک واکنش دارد (ضربه‌ی دوباره روی همان = برداشتن؛ روی دیگری = تغییر). شناسه‌ی کاربر هرگز ذخیره نمی‌شود،
  فقط HMAC کوتاه آن با راز خصوصی (مثل بقیه‌ی پروژه)؛ در state فقط عدد و هش.
- ویرایش دکمه‌ها با ادغام و محدودیت نرخ انجام می‌شود (چند ضربه‌ی پشت‌سرهم روی یک پست = یک ویرایش).
"""
import asyncio
import collections
import hashlib
import hmac
import os
import time
from urllib.parse import quote

KINDS = (("up", "👍"), ("fire", "🔥"), ("sad", "😢"))
KIND_KEYS = frozenset(k for k, _ in KINDS)
PREFIX = "rx:"


def bale_link(dest):
    """@name → https://ble.ir/name؛ هر چیز دیگر (شناسه‌ی عددی) = خالی."""
    d = (dest or "").strip()
    return "https://ble.ir/" + d[1:] if d.startswith("@") and len(d) > 1 else ""


def share_link(tg_dest, text=""):
    d = (tg_dest or "").strip()
    if not (d.startswith("@") and len(d) > 1):
        return ""
    url = "https://t.me/share/url?url=" + quote("https://t.me/" + d[1:], safe="")
    return url + ("&text=" + quote(text, safe="") if text else "")


class Buttons:
    def __init__(self, state, *, bale_url="", bale_text="📲 ما را در بله دنبال کنید", share_url="", share_text="↗️ اشتراک‌گذاری",
                 react=False, secret="", clock=time.time, cap=100, max_voters=500, edit_gap=3.0):
        self.state, self.clock = state, clock
        self.store = state.data.setdefault("reactions", {})      # "chat:mid" -> {"t", "c": {kind: n}, "v": {voterhash: kind}}
        self.bale_url, self.bale_text, self.share_url, self.share_text = bale_url, bale_text, share_url, share_text
        self.react = react
        self._secret = (secret + "|balebot-rx").encode()
        self.cap, self.max_voters, self.edit_gap = cap, max_voters, edit_gap
        self.pending = collections.OrderedDict()                 # (chat, mid) → True؛ ضربه‌های پشت‌سرهم ادغام می‌شوند
        self.counters = collections.Counter()
        self._stop = False

    # ---- ساخت صفحه‌کلید
    def markup(self, counts=None):
        rows = []
        if self.react:
            c = counts or {}
            rows.append([{"text": f"{e} {c[k]}" if c.get(k) else e, "callback_data": PREFIX + k} for k, e in KINDS])
        links = []
        if self.bale_url:
            links.append({"text": self.bale_text, "url": self.bale_url})
        if self.share_url:
            links.append({"text": self.share_text, "url": self.share_url})
        if links:
            rows.append(links)
        return {"inline_keyboard": rows} if rows else None

    # ---- رأی‌ها
    def _vh(self, key, user_id):
        return hmac.new(self._secret, f"{key}:{user_id}".encode(), hashlib.sha256).hexdigest()[:8]

    def vote(self, chat, mid, user_id, kind, now=None):
        """رأی را ثبت/تغییر/برمی‌دارد. خروجی: (شمارنده‌های همین پست، «on» یا «off»)."""
        now = now or self.clock()
        key = f"{chat}:{mid}"
        rec = self.store.setdefault(key, {"t": int(now), "c": {}, "v": {}})
        vh = self._vh(key, user_id)
        prev = rec["v"].get(vh)
        dec = lambda k: rec["c"].__setitem__(k, max(0, rec["c"].get(k, 0) - 1))
        if prev == kind:
            rec["v"].pop(vh, None)
            dec(kind)
            action = "off"
        else:
            if prev:
                dec(prev)
            if prev or len(rec["v"]) < self.max_voters:          # بالاتر از سقف: شمارش می‌شود ولی ردیابی نه (state بزرگ نشود)
                rec["v"][vh] = kind
            rec["c"][kind] = rec["c"].get(kind, 0) + 1
            action = "on"
        rec["c"] = {k: n for k, n in rec["c"].items() if n > 0}
        if len(self.store) > self.cap:
            for old in sorted(self.store, key=lambda k: self.store[k].get("t", 0))[: len(self.store) - self.cap]:
                self.store.pop(old, None)
        self.state.dirty = True
        return dict(rec["c"]), action

    # ---- callback (از پنل)
    async def on_callback(self, panel, cq):
        from telegram_out import TgError
        cid, user, msg = cq.get("id"), cq.get("from") or {}, cq.get("message") or {}
        kind = (cq.get("data") or "")[len(PREFIX):]
        chat, mid = (msg.get("chat") or {}).get("id"), msg.get("message_id")
        text = None
        if kind in KIND_KEYS and chat is not None and mid is not None and user.get("id") and not user.get("is_bot"):
            _, action = self.vote(chat, mid, user["id"], kind)
            self.pending[(chat, mid)] = True
            self.counters["votes"] += 1
            text = dict(KINDS)[kind] + " ثبت شد" if action == "on" else "واکنش شما برداشته شد"
        else:
            self.counters["ignored"] += 1
        try:
            await panel._send(panel.bot.answer, cid, text)
        except TgError:
            self.counters["answer_errors"] += 1                   # «query is too old» پس از وقفه‌ی بین دو اجرا عادی است

    async def run(self, panel):
        """هر edit_gap ثانیه یک پستِ دارای تغییر را ویرایش می‌کند (سقف نرخ تلگرام)."""
        from telegram_out import TgError
        while not self._stop:
            if not self.pending:
                await asyncio.sleep(1)
                continue
            (chat, mid), _ = self.pending.popitem(last=False)
            rec = self.store.get(f"{chat}:{mid}")
            try:
                await panel._send(panel.bot.edit_markup, chat, mid, self.markup((rec or {}).get("c")))
                self.counters["edits"] += 1
            except TgError as exc:
                if exc.retry_after:
                    self.pending[(chat, mid)] = True              # بعداً دوباره
                    await asyncio.sleep(min(exc.retry_after, 60))
                else:
                    self.counters["edit_errors"] += 1             # «message is not modified»/پیام پاک‌شده: نادیده
            await asyncio.sleep(self.edit_gap)

    def stop(self):
        self._stop = True

    def status(self):
        return {"react": self.react, "links": bool(self.bale_url or self.share_url), "tracked_posts": len(self.store),
                "pending": len(self.pending), **{k: self.counters[k] for k in ("votes", "edits", "edit_errors", "answer_errors", "ignored")}}


def from_env(state, settings, tg_dest):
    """بر اساس تنظیمات؛ هیچ دکمه‌ای روشن نباشد None. react همیشه False شروع می‌شود و poll پس از بالا آمدن پنل روشنش می‌کند."""
    want_bale, want_share = settings.TG_BTN_BALE, settings.TG_BTN_SHARE
    if not (want_bale or want_share or settings.TG_REACTIONS):
        return None
    return Buttons(
        state,
        bale_url=(settings.TG_BTN_BALE_URL or bale_link(settings.BALE_DESTINATION)) if want_bale else "",
        bale_text=settings.TG_BTN_BALE_TEXT,
        share_url=(settings.TG_SHARE_URL or share_link(tg_dest, settings.TG_SHARE_TEXT)) if want_share else "",
        share_text=settings.TG_BTN_SHARE_TEXT,
        react=False, secret=os.environ.get("TG_API_HASH", ""))
