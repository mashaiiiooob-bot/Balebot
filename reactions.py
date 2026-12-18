"""دکمه‌های زیر پستِ تلگرام.

ردیف‌ها (هر کدام جدا قابل خاموش‌شدن):
  ۱) واکنش‌های شمارنده‌دار؛ مجموعه‌ی ایموجی بر اساس «موضوع» پست عوض می‌شود (حوادث: 🙏😢😡، اقتصاد: 📈📉🤔، ورزش: 👏🔥😢 …)
  ۲) ابزار: 📊 آمار (پنجره‌ی پاپ‌آپ با درصدها) · 🔖 ذخیره (کپی پست در گفت‌وگوی خصوصی کاربر با ربات) · 🚩 گزارش (هشدار به ادمین‌ها)
  ۳) لینک‌ها: کانال بله، اشتراک‌گذاری

اصول:
- ردیف ۱ و ۲ callback هستند و فقط وقتی روشن می‌شوند که پنل (getUpdates) در همین اجرا زنده باشد؛ تا آن لحظه فقط لینک‌ها می‌آیند.
- چیدمانِ هر پست (کدام ایموجی‌ها) از خودِ کیبوردِ همان پست در callback خوانده می‌شود؛ چیزی درباره‌ی موضوع در state نمی‌ماند.
- هر کاربر روی هر پست یک واکنش دارد (ضربه‌ی دوباره = برداشتن؛ روی دیگری = تغییر). شناسه‌ی کاربر ذخیره نمی‌شود؛ فقط HMAC کوتاه با راز خصوصی.
- گزارش‌ها عمومی نشان داده نمی‌شوند (ضدّ هجوم)؛ فقط وقتی به آستانه رسید یک‌بار به ادمین‌ها اطلاع می‌رود. اقدام خودکاری انجام نمی‌شود.
- ویرایش دکمه‌ها ادغام و نرخ‌محدود است.
"""
import asyncio
import collections
import hashlib
import hmac
import os
import time
from urllib.parse import quote

EMOJI = {"up": "👍", "down": "👎", "fire": "🔥", "sad": "😢", "angry": "😡", "think": "🤔",
         "pray": "🙏", "clap": "👏", "rise": "📈", "fall": "📉", "wow": "🤯", "love": "❤️"}
KIND_KEYS = frozenset(EMOJI)
ACTIONS = frozenset({"stats", "save", "flag"})
PREFIX = "rx:"
DEFAULT_SET = ("up", "fire", "sad")
SETS = {                                    # موضوع (کلیدهای presentation.TOPICS) → سه واکنش
    "": DEFAULT_SET,
    "politics": ("up", "down", "think"), "military": ("angry", "sad", "pray"), "economy": ("rise", "fall", "think"),
    "society": ("up", "sad", "think"), "accident": ("pray", "sad", "angry"), "sports": ("clap", "fire", "sad"),
    "science": ("wow", "clap", "think"), "health": ("pray", "up", "sad"), "culture": ("love", "clap", "think"),
    "world": ("up", "sad", "think"),
}
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

# رنگ دکمه‌ها (TG_BTN_COLORS=on؛ Bot API ≥ 9.4): success = سبز، primary = آبی، danger = قرمز.
# کلاینت‌های قدیمی (قبل از فوریه‌ی ۲۰۲۶) دکمه‌ی معمولی می‌بینند. برای تغییر پالت همین سه جدول را ویرایش کن.
KIND_STYLE = {"up": "success", "clap": "success", "love": "success", "rise": "success",          # مثبت = سبز
              "down": "danger", "sad": "danger", "angry": "danger", "fall": "danger",            # منفی = قرمز
              "fire": "primary", "think": "primary", "wow": "primary", "pray": "primary"}        # خنثی/هیجان = آبی
ACTION_STYLE = {"stats": "primary", "save": "success", "flag": "danger"}
LINK_STYLE = {"bale": "primary", "share": "success"}


def has_style(markup):
    try:
        return any("style" in b for row in markup["inline_keyboard"] for b in row)
    except (TypeError, KeyError):
        return False


def strip_style(markup):
    """همان صفحه‌کلید بدون رنگ (کپی؛ ورودی تغییر نمی‌کند)."""
    if not markup or "inline_keyboard" not in markup:
        return markup
    return {**markup, "inline_keyboard": [[{k: v for k, v in b.items() if k != "style"} for b in row] for row in markup["inline_keyboard"]]}


def _fa(n):
    return str(n).translate(_FA)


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


def kinds_from(reply_markup):
    """چیدمان واکنش‌های یک پست را از کیبورد خودش بازمی‌یابد (ردیف اول)؛ نامعتبر = None."""
    try:
        row = reply_markup["inline_keyboard"][0]
        ks = tuple(k for k in (str(b.get("callback_data", ""))[len(PREFIX):] for b in row if str(b.get("callback_data", "")).startswith(PREFIX)) if k in EMOJI)
    except (TypeError, KeyError, IndexError, AttributeError):
        return None
    return ks if 2 <= len(ks) <= 4 else None


def post_link(chat, mid):
    """لینک پست از شیء chat در callback؛ کانال عمومی: username، خصوصی: t.me/c/…"""
    chat = chat or {}
    if chat.get("username"):
        return f"https://t.me/{chat['username']}/{mid}"
    cid = str(chat.get("id", ""))
    return f"https://t.me/c/{cid[4:]}/{mid}" if cid.startswith("-100") and len(cid) > 4 else ""


class Buttons:
    def __init__(self, state, *, bale_url="", bale_text="📲 ما را در بله دنبال کنید", share_url="", share_text="↗️ اشتراک‌گذاری",
                 react=False, stats=False, save=False, flag=False, by_topic=True, flag_threshold=3, colors=False,
                 secret="", clock=time.time, cap=100, max_voters=500, edit_gap=3.0):
        self.state, self.clock = state, clock
        self.store = state.data.setdefault("reactions", {})      # "chat:mid" -> {"t", "c": {kind: n}, "v": {voterhash: kind}, "f": {flaghash: 1}, "a": 1}
        self.bale_url, self.bale_text, self.share_url, self.share_text = bale_url, bale_text, share_url, share_text
        self.react, self.stats, self.save, self.flag, self.by_topic = react, stats, save, flag, by_topic
        self.colors = bool(colors)
        self.flag_threshold = max(1, int(flag_threshold))
        self._secret = (secret + "|balebot-rx").encode()
        self.cap, self.max_voters, self.edit_gap = cap, max_voters, edit_gap
        self.pending = collections.OrderedDict()                 # (chat, mid) → kinds (چیدمان)؛ ضربه‌های پشت‌سرهم ادغام می‌شوند
        self.counters = collections.Counter()
        self._username = None                                    # یوزرنیم ربات (getMe) برای لینک Start
        self._stop = False

    # ---- ساخت صفحه‌کلید
    def kinds_for(self, topic=""):
        return SETS.get(topic, DEFAULT_SET) if self.by_topic else DEFAULT_SET

    def _b(self, button, style):
        return {**button, "style": style} if (self.colors and style) else button

    def markup(self, counts=None, kinds=None, topic=""):
        rows, c = [], counts or {}
        if self.react:
            ks = kinds or self.kinds_for(topic)
            rows.append([self._b({"text": f"{EMOJI[k]} {c[k]}" if c.get(k) else EMOJI[k], "callback_data": PREFIX + k}, KIND_STYLE.get(k)) for k in ks])
            util = []
            if self.stats:
                total = sum(c.values())
                util.append(self._b({"text": f"📊 {total}" if total else "📊 آمار", "callback_data": PREFIX + "stats"}, ACTION_STYLE["stats"]))
            if self.save:
                util.append(self._b({"text": "🔖 ذخیره", "callback_data": PREFIX + "save"}, ACTION_STYLE["save"]))
            if self.flag:
                util.append(self._b({"text": "🚩 گزارش", "callback_data": PREFIX + "flag"}, ACTION_STYLE["flag"]))
            if util:
                rows.append(util)
        links = []
        if self.bale_url:
            links.append(self._b({"text": self.bale_text, "url": self.bale_url}, LINK_STYLE["bale"]))
        if self.share_url:
            links.append(self._b({"text": self.share_text, "url": self.share_url}, LINK_STYLE["share"]))
        if links:
            rows.append(links)
        return {"inline_keyboard": rows} if rows else None

    # ---- ذخیره‌ی رکورد هر پست
    def _vh(self, key, user_id):
        return hmac.new(self._secret, f"{key}:{user_id}".encode(), hashlib.sha256).hexdigest()[:8]

    def _rec(self, chat, mid, now=None):
        key = f"{chat}:{mid}"
        rec = self.store.setdefault(key, {"t": int(now or self.clock()), "c": {}, "v": {}})
        if len(self.store) > self.cap:
            for old in sorted(self.store, key=lambda k: self.store[k].get("t", 0))[: len(self.store) - self.cap]:
                if old != key:
                    self.store.pop(old, None)
        return key, rec

    def vote(self, chat, mid, user_id, kind, now=None):
        """رأی را ثبت/تغییر/برمی‌دارد. خروجی: (شمارنده‌های همین پست، «on» یا «off»)."""
        key, rec = self._rec(chat, mid, now)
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
        self.state.dirty = True
        return dict(rec["c"]), action

    def stats_text(self, chat, mid, kinds):
        c = (self.store.get(f"{chat}:{mid}") or {}).get("c") or {}
        total = sum(c.values())
        if not total:
            return "هنوز کسی واکنش نشان نداده؛ اولین نفر باشید 👆"
        order = list(kinds) + sorted((k for k in c if k not in kinds), key=lambda k: -c[k])
        parts = [f"{EMOJI[k]} {_fa(c[k])} ({_fa(round(100 * c[k] / total))}٪)" for k in order if c.get(k)]
        return f"📊 واکنش‌ها · {_fa(total)} نفر\n" + " · ".join(parts)

    # ---- callback (از پنل)
    async def on_callback(self, panel, cq):
        from telegram_out import TgError
        cid, user, msg = cq.get("id"), cq.get("from") or {}, cq.get("message") or {}
        act = (cq.get("data") or "")[len(PREFIX):]
        chat_obj = msg.get("chat") or {}
        chat, mid = chat_obj.get("id"), msg.get("message_id")
        text, alert, url = None, False, None
        valid = chat is not None and mid is not None and user.get("id") and not user.get("is_bot")
        kinds = kinds_from(msg.get("reply_markup")) or self.kinds_for("")
        if valid and act in KIND_KEYS:
            _, action = self.vote(chat, mid, user["id"], act)
            self.pending[(chat, mid)] = kinds
            self.counters["votes"] += 1
            text = EMOJI[act] + " ثبت شد" if action == "on" else "واکنش شما برداشته شد"
        elif valid and act == "stats" and self.stats:
            self.counters["stats_views"] += 1
            text, alert = self.stats_text(chat, mid, kinds), True
        elif valid and act == "save" and self.save:
            text, url = await self._save(panel, user, chat, mid)
        elif valid and act == "flag" and self.flag:
            text = await self._flag(panel, user, chat_obj, mid)
        else:
            self.counters["ignored"] += 1
        try:
            await panel._send(panel.bot.answer, cid, text, alert, url)
        except TgError:
            self.counters["answer_errors"] += 1                   # «query is too old» پس از وقفه‌ی بین دو اجرا عادی است

    async def _save(self, panel, user, chat, mid):
        from telegram_out import TgError
        try:
            await panel._send(panel.bot.copy, user["id"], chat, mid)
            self.counters["saves"] += 1
            return "🔖 در گفت‌وگوی شما با ربات ذخیره شد", None
        except TgError as exc:
            if exc.status in (400, 403):                          # ۴۰۳: کاربر ربات را Start نکرده؛ ۴۰۰: گفت‌وگو هنوز ساخته نشده
                self.counters["save_prompts"] += 1
                return "برای ذخیره، یک‌بار ربات را Start کنید؛ بعد دوباره 🔖 را بزنید", await self._start_url(panel)
            self.counters["save_errors"] += 1
            return "ذخیره نشد؛ کمی بعد دوباره امتحان کنید", None

    async def _start_url(self, panel):
        from telegram_out import TgError
        if self._username is None:
            try:
                self._username = ((await panel._send(panel.bot.me)) or {}).get("username") or None
            except TgError:
                return None
        return f"https://t.me/{self._username}?start=save" if self._username else None

    async def _flag(self, panel, user, chat_obj, mid):
        key, rec = self._rec(chat_obj.get("id"), mid)
        f = rec.setdefault("f", {})
        vh = self._vh(key, user["id"])
        if vh in f:
            return "قبلاً گزارش داده‌اید؛ ممنون 🙏"
        if len(f) < self.max_voters:
            f[vh] = 1
        self.counters["flags"] += 1
        self.state.dirty = True
        if len(f) >= self.flag_threshold and not rec.get("a"):
            rec["a"] = 1                                          # هر پست حداکثر یک هشدار
            await self._alert_admins(panel, chat_obj, mid, len(f))
        return "🚩 گزارش شما ثبت شد؛ ممنون"

    async def _alert_admins(self, panel, chat_obj, mid, n):
        from telegram_out import TgError
        link = post_link(chat_obj, mid)
        text = f"🚩 {n} خواننده این پست را گزارش کرده‌اند.\n{link or '(لینک پست در دسترس نیست)'}\nبررسی کن؛ اقدامی خودکار انجام نشده است."
        sent = 0
        for admin in sorted(panel.admins):
            try:
                await panel._send(panel.bot.send, admin, text)
                sent += 1
            except TgError:
                pass
        self.counters["flag_alerts"] += 1 if sent else 0

    async def run(self, panel):
        """هر edit_gap ثانیه یک پستِ دارای تغییر را ویرایش می‌کند (سقف نرخ تلگرام)."""
        from telegram_out import TgError
        while not self._stop:
            if not self.pending:
                await asyncio.sleep(1)
                continue
            (chat, mid), kinds = self.pending.popitem(last=False)
            rec = self.store.get(f"{chat}:{mid}")
            try:
                await panel._send(panel.bot.edit_markup, chat, mid, self.markup((rec or {}).get("c"), kinds=kinds))
                self.counters["edits"] += 1
            except TgError as exc:
                if exc.retry_after:
                    self.pending[(chat, mid)] = kinds             # بعداً دوباره
                    await asyncio.sleep(min(exc.retry_after, 60))
                else:
                    self.counters["edit_errors"] += 1             # «message is not modified»/پیام پاک‌شده: نادیده
            await asyncio.sleep(self.edit_gap)

    def stop(self):
        self._stop = True

    def status(self):
        keys = ("votes", "edits", "edit_errors", "answer_errors", "ignored", "stats_views", "saves", "save_prompts", "save_errors", "flags", "flag_alerts")
        return {"react": self.react, "links": bool(self.bale_url or self.share_url), "tools": [n for n, on in (("stats", self.stats), ("save", self.save), ("flag", self.flag)) if on],
                "by_topic": self.by_topic, "tracked_posts": len(self.store), "pending": len(self.pending), **{k: self.counters[k] for k in keys}}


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
        react=False, stats=settings.TG_BTN_STATS, save=settings.TG_BTN_SAVE, flag=settings.TG_BTN_FLAG,
        by_topic=settings.TG_REACT_BY_TOPIC, flag_threshold=settings.TG_FLAG_THRESHOLD, colors=getattr(settings, "TG_BTN_COLORS", False),
        secret=os.environ.get("TG_API_HASH", ""))
# btn-colors:v1
