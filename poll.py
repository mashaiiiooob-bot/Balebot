"""بررسی دوره‌ای کانال‌های تلگرام و ارسال خبرها به بله (برای GitHub Actions)."""
import asyncio
import random
from collections import deque
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import requests
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon import utils
from telethon.tl.functions.messages import CheckChatInviteRequest, GetPeerDialogsRequest
from telethon.tl.types import Channel, ChatInviteAlready, InputDialogPeer, InputPeerChannel

import settings
from bale_client import BaleClient
from cleaner import clean_message
from news_filter import is_news, is_ad, has_dropword, is_contest, looks_promotional
from profanity import has_profanity
from dedupe import signature, is_duplicate, is_duplicate_v1, compare as dedupe_compare, context as dedupe_context
import ai as ai_mod
import semantic
from promo import promo_loop
from state import State
import outbox
from telegram_out import FanoutBale, TelegramLane
import tg_panel
import groups
import api_keys
import keypool
import supa_sink
import tail_learn
import story_memory
import volume
import council
import admin_brain
import dup_manager # [dup_manager]
import presentation
import render
import card
import tg_ai
import digest
import reactions

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("balebot")

# شمارنده‌های بی‌نام (فقط عدد) برای عیب‌یابی؛ در status.json نوشته می‌شود
STATS = {"seen": 0, "no_text": 0, "emptied_by_cleaner": 0, "ad": 0, "dropword": 0, "profanity": 0, "not_news": 0, "contest": 0, "duplicate": 0, "sent": 0, "failed": 0,
         "ai_banned": 0, "ai_ad": 0, "gate_calls": 0, "gate_errors": 0, "sh_gate_banned": 0, "sh_gate_ad": 0,
         "analyst_calls": 0, "analyst_errors": 0, "analyst_rescued": 0, "analyst_veto_confirmed": 0, "analyst_veto_overruled": 0, "sem_calls": 0, "sem_errors": 0, "sem_dup": 0, "sem_new": 0, "sem_llm": 0, "sem_rescued": 0, "sem_caught": 0, "sem_vetoed": 0, "dup_v1_only": 0, "dup_v2_only": 0, "low_importance": 0, "not_newsworthy": 0, "council_hints": 0, "table_runs": 0, "table_members": 0, "table_split": 0, "table_fallback": 0, "council_solo_confirm": 0, "rate_cap": 0, "story_followup": 0, "story_followup_shadow": 0, "story_unchecked": 0, "story_unchecked_shadow": 0, "deferred": 0, "defer_sent": 0, "defer_expired": 0, "defer_dropped": 0, "defer_dup": 0, "defer_failed": 0, "sh_gate_low": 0, "imp_1": 0, "imp_2": 0, "imp_3": 0, "imp_4": 0, "imp_5": 0, "bale_outage": 0, "too_old": 0, "ai_calls": 0, "ai_errors": 0, "ai_skipped": 0, "ai_rescued": 0, "ai_caught": 0,
         "brain_errors": 0, "brain_shadow_would_dup": 0, "sh_dup_ai_dup": 0, "sh_dup_ai_new": 0, "sh_new_ai_dup": 0, "sh_new_ai_new": 0, "ledger_dup": 0, "delivery_unknown": 0,
         "norm_rate": 0, "norm_burst": 0, "norm_shadow_rate": 0, "norm_shadow_burst": 0, "norm_held": 0, "norm_held_sent": 0}
AIC = None
DIGEST_STORE = digest.Digest()   # مرور دوره‌ای خبرهای مهم (فقط RAM؛ digest.py)
NORM = volume.from_settings(settings)          # نرمال‌ساز حجم (volume.py)؛ NORM_MODE=off ⇒ هیچ اثری ندارد
HELD_STORE = digest.Digest(cap=120)            # خبرهای ردشده توسط نرمال‌ساز؛ به‌جای حذف، در «مرور فشرده» می‌آیند (فقط RAM)
NORM_LAST = {"s": None, "info": None}          # امتیاز/وضعیتِ آخرین تصمیم (برای نگه‌داشتن در مرور و عیب‌یابی)
ANALYST = {"on": False}   # تحلیل کامل در یک بار خواندن (جایگزین پرسش‌های جدای دروازه/تکراری)
SEM = {"olds": [], "c": None, "emb": None, "mem": semantic.Memory(), "cal": semantic.Calibrator(), "mode": "off", "vec": None, "top": None}   # معنایی (فقط RAM + کالیبراسیون)
SENT_TS = deque(maxlen=300)   # زمان ارسال‌های اخیر (برای سقف ساعتی)
SINK = supa_sink.from_env()      # آمار/رویدادها به Supabase (بدون env غیرفعال)؛ هرگز ارسال را مختل نمی‌کند
BRAIN = admin_brain.from_env()    # ادمین هوشمند: حافظه‌ی چندروزه (ADMIN_BRAIN=off|shadow|on؛ پیش‌فرض off)
DUPMGR = dup_manager.from_env() # [dup_manager]
LEDGER = outbox.NullLedger()     # دفتر تحویل (outbox.py): دروازه‌ی قطعیِ «محتوای یکسان» + ادعای ارسال؛ در run() فعال می‌شود
GATE_IMP = {"v": None}        # اهمیتِ پیامِ در حال بررسی (از دروازه)
STORY_META = {"n": 0, "fu": "", "of": 0, "topic": "", "sum": ""}   # «ماجرا»ی پیامِ در حال بررسی: n = پست‌های ارسال‌شده‌ی هم‌ماجرا، fu/of = قضاوت تحلیل‌گر (برای هر پیام صفر می‌شود)

MEM = None            # حافظه‌ی زنده‌ی اخبار (story_memory.py)؛ MEMORY_MODE=off ⇒ None و هیچ اثری ندارد (در run() ساخته می‌شود)
MEM_CTX = {}          # سنجشِ حافظه برای پیامِ در حال بررسی (مثل STORY_META هر پیام ریست می‌شود)
STATS.update({"mem_assessed": 0, "mem_same": 0, "mem_related": 0, "mem_new": 0, "mem_recorded": 0, "mem_errors": 0, "mem_olds_fallback": 0,
              "mem_rescued": 0, "mem_notes": 0, "mem_note_rejected": 0, "mem_shadow_droppable": 0, "mem_support": 0,
              "mem_k_development": 0, "mem_k_confirmation": 0, "mem_k_context": 0, "mem_k_repeat": 0, "mem_k_correction": 0})
# ---- قطعی/خطای سراسری Bale: پیام‌ها رد نمی‌شوند؛ ربات صبر می‌کند و دوباره تلاش می‌کند ----
OUTAGE = {"until": 0.0, "step": 0, "since": 0.0, "diag_at": 0.0}
SERVICE_ERR = re.compile(r"Bale HTTP (?:401|403|404|408|429|5\d\d)|Bale network error")
# ---- مقایسه‌ی عوامل: قوانین (مرجع) در برابر هر سرویس هوش مصنوعی؛ فقط عدد، بدون متن ----
BENCH = {}          # نام -> tp/fp/fn/tn/skipped/err
BENCH_PAIR = {}     # "a|b" -> [موافق, کل]
BENCH_DAY = {"day": "", "n": 0}
LAT_E2E = deque(maxlen=500)  # تأخیر واقعی انتشار در تلگرام تا رسیدن به بله (ms)
_BG = set()
RECENT = []  # فقط در حافظه (متن پاک‌شده‌ی پیام‌های ارسالی اخیر)؛ هرگز ذخیره یا منتشر نمی‌شود
BASE_STATUS = {}
STARTED = time.time()


INVITE_RE = re.compile(r"(?:t\.me|telegram\.me)/(?:joinchat/|\+)([\w-]+)", re.I)


def source_label(entity):
    title = getattr(entity, "title", None)
    username = getattr(entity, "username", None)
    return title or (f"@{username}" if username else str(getattr(entity, "id", "Telegram")))


def key_for(entity):
    # HMAC با راز خصوصی: از روی state عمومی نمی‌توان فهمید یک کانال جزو منابع هست یا نه
    secret = (os.environ.get("TG_API_HASH", "") + "|balebot-key").encode()
    return hmac.new(secret, str(entity.id).encode(), hashlib.sha256).hexdigest()[:16]


def collect_names(entities):
    """عنوان و یوزرنیم همه‌ی منابع؛ چون یک کانال اغلب پایین‌نویس کانال‌های دیگر را هم در متن می‌گذارد."""
    names = []
    for e in entities:
        names.append(getattr(e, "title", None))
        names.append(getattr(e, "username", None))
        for u in getattr(e, "usernames", None) or []:
            names.append(getattr(u, "username", None))
    return [n for n in names if n]


def build_caption(text):
    parts = []
    if text:
        parts.append(text.strip())
    parts.append(settings.SIGNATURE)
    return "\n\n".join(parts)


def media_kind(message):
    mime = getattr(message.file, "mime_type", "") or ""
    if mime.startswith("image/"):
        return "photo"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    return "document"


def sanitize_media(path, kind):
    """نام اصلی فایل را خنثی می‌کند و (در صورت وجود ffmpeg) متادیتای ویدیو/صدا را پاک می‌کند."""
    ext = os.path.splitext(path)[1].lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext):
        ext = ""
    neutral = os.path.join(os.path.dirname(path), "media" + ext)
    os.replace(path, neutral)
    if kind in ("video", "audio") and shutil.which("ffmpeg"):
        out = os.path.join(os.path.dirname(path), "clean" + ext)
        try:
            r = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", neutral,
                 "-map", "0", "-map_metadata", "-1", "-c", "copy", out],
                timeout=120, capture_output=True,
            )
            if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
                os.replace(out, neutral)
        except Exception:
            pass
        finally:
            if os.path.exists(out):
                os.remove(out)
    return neutral


# ---- زنجیره‌ی «ماجرا» (STORY_REPLY): ادامه‌ی یک ماجرا به پستِ قبلیِ همان ماجرا ریپلای می‌شود ----
PUBLISHED = {}          # کلید محتوا -> {"bale": شناسه‌ی پیام در بله, "ref": شناسه‌ی داخلی برای تلگرام, "t": زمان}؛ فقط RAM


def _story_key(text):
    """همان کلیدِ ۲۰۰ نویسه‌ی اولِ متنِ پاک‌شده که حافظه‌ی معنایی هم ماجرا را با آن می‌شناسد (فاصله‌ها یکدست)."""
    return " ".join((text or "").split())[:200]


def _parent_key(res, olds):
    """story_of تحلیل‌گر = شماره‌ی (۱..N) یکی از «خبرهای قبلی» (olds) → کلید آن خبر؛ بدون ماجرا = ''."""
    k = res.get("story_of") or 0
    return _story_key(olds[k - 1]) if isinstance(k, int) and not isinstance(k, bool) and 0 < k <= len(olds) else ""


def _story_plan(deco, text):
    """None = بدون ریپلای (خاموش یا deco نیست). وگرنه: send (به FanoutBale/BaleClient)، ref (شناسه‌ی همین پست)، note (برچسب متن)."""
    if not settings.STORY_REPLY or not deco:
        return None
    ref = hashlib.sha1(_story_key(text).encode("utf-8")).hexdigest()[:16]
    send, note = {"ref": ref}, ""
    parent = PUBLISHED.get(deco.get("parent") or "")
    if parent and time.time() - parent["t"] <= settings.STORY_REPLY_MAX_H * 3600:
        if parent.get("bale"):
            send["bale"] = parent["bale"]
        if parent.get("ref"):
            send["tg_ref"] = parent["ref"]
        if len(send) > 1:
            hhmm = presentation.tehran_now(datetime.fromtimestamp(parent["t"], timezone.utc)).strftime("%H:%M")
            note = "↩️ ادامه‌ی خبر ساعت " + render.fa_digits(hhmm)
    return {"send": send, "ref": ref, "note": note}


def _story_record(text, res, plan):
    """بعد از ارسال موفق: شناسه‌ی پیامِ بله را نگه می‌داریم تا ادامه‌های بعدی به آن ریپلای شوند."""
    if not plan:
        return
    mid = res.get("message_id") if isinstance(res, dict) else None
    PUBLISHED[_story_key(text)] = {"bale": mid, "ref": plan["ref"], "t": time.time()}
    while len(PUBLISHED) > 300:
        PUBLISHED.pop(next(iter(PUBLISHED)))


def _decorated(text, deco):
    """ظاهر پیام (presentation.py): فقط روی متنِ در حال ارسال؛ ضدتکرار/دفتر تحویل همان متن پاک‌شده را می‌بینند."""
    if deco is None or not (settings.BADGE or settings.STORY_LABEL or settings.TOPIC_TAGS or settings.TLDR_MIN_CHARS):
        return text
    return presentation.decorate(text, deco, badge_on=settings.BADGE, story_on=settings.STORY_LABEL,
                                 topic_on=settings.TOPIC_TAGS, tldr_min=settings.TLDR_MIN_CHARS)


def _quiet_kw(deco):
    """ساعت سکوت (QUIET_HOURS، وقت تهران): خبرِ کم‌اهمیت‌تر از QUIET_MAX_IMP بی‌صدا می‌رود. خاموش = هیچ پارامتر اضافه‌ای نمی‌رود."""
    if deco is not None and settings.QUIET_HOURS and presentation.is_quiet(datetime.now(timezone.utc), settings.QUIET_HOURS, deco.get("imp"), settings.QUIET_MAX_IMP):
        return {"silent": True}
    return {}


def _tg_kw(bale, deco):
    """موضوع پست برای انتخاب مجموعه‌ی واکنش در تلگرام؛ فقط وقتی کلاینت همان FanoutBale است (BaleClient این kwarg را نمی‌شناسد)."""
    if deco is not None and deco.get("topic") and settings.TG_REACTIONS and settings.TG_REACT_BY_TOPIC and isinstance(bale, FanoutBale):
        return {"tg_topic": deco["topic"]}
    return {}


async def forward(bale, message, text, tmpdir, text_only=False, deco=None):
    shown = await tg_ai.proofread(getattr(message, "client", None), text)   # فقط متنِ نمایشی؛ ضدتکرار همان text را می‌بیند
    caption = build_caption(_decorated(shown, deco))
    qkw = {**_quiet_kw(deco), **_tg_kw(bale, deco)}
    _story = _story_plan(deco, text)                  # STORY_REPLY خاموش = None
    if _story:
        deco = {**deco, "reply_note": _story["note"]}
    _rich = render.for_poll(shown, deco, settings)     # RICH_MODE خاموش = None (رفتار قبلی)
    if _rich:
        caption, qkw = _rich["plain"], {**qkw, "rich": _rich["extra"]}
    if _story:
        qkw = {**qkw, "story": _story["send"]}
    media_path = None
    try:
        size = getattr(message.file, "size", 0) or 0
        if message.media and not text_only and size <= settings.MAX_FILE_MB * 1024 * 1024:
            media_path = await message.download_media(file=tmpdir)
            if media_path:
                media_path = await asyncio.to_thread(sanitize_media, media_path, media_kind(message))
        _ckind = None
        if _rich and _rich.get("card") and not media_path:      # خبر فوریِ بدون مدیا: کارت تصویریِ برند‌شده (نبود Pillow/فونت = متن)
            media_path = await asyncio.to_thread(card.make, tmpdir, **_rich["card"])
            _ckind = "photo" if media_path else None
        if media_path:
            _res = await asyncio.to_thread(
                bale.send_media, settings.BALE_DESTINATION, media_path, caption, _ckind or media_kind(message), **qkw
            )
        else:
            _res = await asyncio.to_thread(bale.send_text, settings.BALE_DESTINATION, caption, **qkw)
        _story_record(text, _res, _story)
    finally:
        if media_path and os.path.exists(media_path):
            try:
                os.remove(media_path)
            except OSError:
                pass


def ledger_key(msg, text, text_only=False):
    """کلید قطعیِ محتوا: متن نرمال‌شده + (اگر مدیا فرستاده می‌شود) نوع و اندازه‌ی فایل."""
    kind, size = "", 0
    try:
        if getattr(msg, "media", None) and not text_only:
            kind, size = media_kind(msg), (getattr(msg.file, "size", 0) or 0)
    except Exception:                                   # noqa: BLE001
        pass
    return LEDGER.key(text, kind, size)


async def forward_once(bale, msg, text, tmpdir, text_only, lkey, ref):
    """forward() با ضمانت «حداکثر یک‌بار»: ادعای ثبت‌شده (و پایدار) پیش از ارسال؛ خطای نامشخص دوباره فرستاده نمی‌شود."""
    deco = presentation.snapshot(GATE_IMP["v"], STORY_META)
    deco["title"] = STORY_META.get("title", "")
    deco["ctx"] = STORY_META.get("ctx", "")                       # یادداشتِ زمینه‌ی حافظه (MEMORY_NOTE)؛ خالی = بدون اثر
    deco["parent"] = STORY_META.get("parent", "")                  # تیتر AI (RICH_TITLE=ai)؛ خالی = بدون تأثیر      # پیش از اولین await: globalها بین پیام‌ها عوض می‌شوند
    async def _go():
        await forward(bale, msg, text, tmpdir, text_only, deco=deco)
    await outbox.send_once(LEDGER, lkey, ref, _go)
    if settings.DIGEST:
        DIGEST_STORE.add(deco, text)                             # فقط پس از ارسال موفق (Skip/خطا از send_once بالا می‌آید)


def skip_kind(exc):
    return "ledger_dup" if isinstance(exc, outbox.AlreadyDelivered) else "delivery_unknown"


async def alert(bale, state, code, text):
    """هشدار خطا به چت خصوصی مدیر در بله (حداکثر یک بار در ۲۴ ساعت برای هر نوع خطا)."""
    chat = settings.BALE_ADMIN_CHAT
    now = time.time()
    if not chat or not state.alert_due(code, now):
        return
    try:
        await asyncio.to_thread(bale.send_text, chat, "⚠️ Balebot: " + text)
        state.mark_alert(code, now)
        state.save()
    except Exception:
        log.warning("Admin alert could not be sent")


def ping_healthcheck():
    try:
        requests.get(settings.HEALTHCHECK_URL, timeout=10)
    except Exception:
        pass  # آدرس هرگز چاپ نمی‌شود


async def fetch_new(client, entity, last_id):
    if last_id:
        return [m async for m in client.iter_messages(entity, min_id=last_id, reverse=True, limit=100)]
    return None


def ai_candidates(sig, now, state=None):
    """نامزدهای مقایسه برای هوش مصنوعی: فقط پیام‌های اخیرِ «بدون تضاد مکان/عدد/جزئیات» که واژه‌ی اختصاصیِ مشترک دارند
    (شباهت فقط بر پایه‌ی واژه‌های رایج کافی نیست). خروجی: [(wo_min, wj, entry)] به ترتیب شباهت."""
    ctx = dedupe_context(state.recent_seen(now)) if state is not None else ({}, 0)
    out = []
    for e in RECENT:
        if now - e["t"] > 21600:
            continue
        c = dedupe_compare(sig, {"w": e["w"], "n": e["n"], "p": e.get("p", ())}, ctx)
        if c["conflict"] or c["mismatch"] or c["n_inter"] < 3 or c["distinct_inter"] < 1:
            continue
        out.append((c["wo_min"], c["wj"], e))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return out[:3]


async def apply_semantic(reason, sig, text, state):
    """تصمیم معنایی. خروجی: (reason, decided). decided=False یعنی نظری نداد (به روش واژگانی/AI برگرد)."""
    SEM["vec"], SEM["top"] = None, None
    SEM["olds"], SEM["c"] = [], None
    SEM["rules"] = reason                    # نظر قوانین برای شورا
    emb = SEM["emb"]
    if SEM["mode"] == "off" or emb is None or not emb.provider or reason not in (None, "duplicate"):
        return reason, False
    STATS["sem_calls"] += 1
    vecs = await asyncio.to_thread(emb.embed, [text])
    if not vecs:
        STATS["sem_errors"] += 1
        return reason, False
    vec = vecs[0]
    SEM["vec"] = vec
    now = time.time()
    mem = SEM["mem"]
    ctx = dedupe_context(state.recent_seen(now))
    cands = mem.top(vec, sig, now, dedupe_compare, ctx)
    warm = mem.warm()
    db = None
    if BRAIN.enabled:                           # حافظه‌ی چندروزه (Supabase): بعد از ریستارت هم فراموش نمی‌شود
        db = await asyncio.to_thread(BRAIN.match, vec, getattr(emb, "model", None), sig, now, dedupe_compare, ctx)
        if db is None:
            STATS["brain_errors"] += 1          # خطا/توقف: همان روش فعلی (fail-open)
        elif BRAIN.live:
            cands = admin_brain.merge(cands, db)
            warm = warm or BRAIN.warm
        elif db and (not cands or db[0][0] > cands[0][0]) and db[0][0] >= SEM["cal"].thresholds()[1]:
            STATS["brain_shadow_would_dup"] += 1    # حالت shadow: فقط اندازه‌گیری؛ تصمیم عوض نمی‌شود
    if cands:
        SEM["top"] = (cands[0][0], cands[0][1].get("id"))
    if settings.STORY_MODE != "off":            # اندازه‌ی «ماجرا»: پست‌های ارسال‌شده‌ی اخیر که (زنجیره‌ای، بدون تضاد مکان/عدد) به این پیام وصل‌اند
        win = settings.STORY_WINDOW_H * 3600
        comp = mem.linked(vec, sig, now, dedupe_compare, ctx, settings.STORY_SIM, win)
        counted = {e["text"][:200] for e in comp}
        extra = [e for c0, e in (db or []) if c0 >= settings.STORY_SIM and now - e["t"] <= win and e["text"][:200] not in counted]   # حافظه‌ی DB: بعد از ریستارت هم می‌ماند
        STORY_META["n"] = len(comp) + len(extra)
    lo, hi = SEM["cal"].thresholds()
    if cands and cands[0][0] > lo:
        SEM["olds"], SEM["c"] = [x[1]["text"] for x in cands], cands[0][0]   # همتاها برای تحلیل‌گر
    if not cands:
        # هیچ همتای بدون تضاد در حافظه نیست. اگر روش واژگانی «تکراری» گفته بود و حافظه گرم نیست، به او اعتماد می‌کنیم.
        if reason == "duplicate" and not warm:
            return reason, False
        if reason == "duplicate":
            STATS["sem_vetoed"] += 1    # همتا فقط به‌خاطر تضاد مکان/عدد کنار رفت: واقعه‌ی دیگر
            STATS["sem_rescued"] += 1
        return None, not ANALYST["on"]
    c, entry = cands[0]
    if c >= hi and not entry.get("old"):         # نامزدِ قدیمی (بیش از ۱۲ ساعت) فقط «راهنما» است؛ حذف خودکار نمی‌شود، تحلیل‌گر/LLM تصمیم می‌گیرد
        verdict = True
    elif ANALYST["on"]:
        # شباهت متوسط/پایین: تحلیل‌گرِ متن کاملِ LLM تصمیم می‌گیرد. تکراریِ واژگانیِ بدون همتای نزدیک (c ≤ t_low) نجات می‌یابد.
        if reason == "duplicate" and c <= lo and warm:
            STATS["sem_rescued"] += 1
            return None, False
        return reason, False
    elif c <= lo:
        verdict = False
    else:
        if AIC is None or AIC.mode == "off" or not AIC.allow(state):
            return reason, False                # مبهم و LLM در دسترس نیست: تصمیم روش واژگانی
        STATS["sem_llm"] += 1
        res = await asyncio.to_thread(AIC.judge_duplicate, text, [x[1]["text"] for x in cands], state)
        if res is None:
            return reason, False
        verdict = res
        SEM["cal"].add(c, verdict)              # برچسب خودکار برای کالیبراسیون
    STATS["sem_dup" if verdict else "sem_new"] += 1
    if verdict:
        if reason is None:
            STATS["sem_caught"] += 1
        return "duplicate", True
    if reason == "duplicate":
        STATS["sem_rescued"] += 1
    return None, True


def brain_remember(key, msg, text, sig, outcome, reason):
    """ثبت «همه‌ی» پیام‌های ورودی (متن پاک‌شده از نام/لینک منبع + امضا + تصمیم) برای بررسی. هرگز خطا نمی‌دهد.
    ردهای زودهنگام (ad/dropword/...) مرحله‌ی معنایی را رد نکرده‌اند؛ بردار/امتیاز/اهمیتِ آن‌ها بازمانده‌ی پیام قبلی است و ثبت نمی‌شود."""
    memory_remember(key, text, outcome)
    try:
        if not BRAIN.enabled or not (text or "").strip():
            return
        early = reason in admin_brain.EARLY_REASONS
        top = None if early else SEM["top"]
        sg = sig or signature(text)
        if settings.STORY_MODE != "off" and not early:
            sg = dict(sg, story={"n": STORY_META["n"], "fu": STORY_META["fu"], "of": STORY_META["of"]})
        BRAIN.remember(key[:12], msg.id, text, sg, None if early else SEM["vec"],
                       None if early else getattr(SEM["emb"], "model", None), outcome, reason,
                       dup_of=(top[1] if reason == "duplicate" and top else None), score=(top[0] if top else None),
                       importance=(None if early else GATE_IMP["v"]))
    except Exception:                           # noqa: BLE001
        pass


def analysis_verdict(res):
    """از روی تحلیل کامل: None = ارسال؛ وگرنه کدِ دلیلِ حذف."""
    if res["banned"]:
        return "ai_banned"
    if res["ad"]:
        return "ai_ad"
    if res["same_event_as"] > 0 and not res["adds_new_info"]:
        return "duplicate"
    if settings.DROP_NOT_NEWSWORTHY and res.get("newsworthy") is False:
        return "not_newsworthy"
    if settings.MIN_IMPORTANCE and res["importance"] < settings.MIN_IMPORTANCE:
        return "low_importance"
    return None


def story_followup(res):
    """ادامه‌ی بی‌اطلاعاتِ همان ماجرا: تکرار یا تفسیر، نه «تحولِ» واقعاً تازه. اهمیت ۵ همیشه می‌رود."""
    return bool((res.get("story_of") or 0) > 0 and res.get("follow_up") in ("repeat", "commentary") and res["importance"] < 5)


def memory_reset():
    MEM_CTX.clear()
    STORY_META["ctx"] = ""


def memory_assess(text):
    """سنجشِ محلی و سریعِ خبر در برابر ماجراهای ذخیره‌شده (بدون AI/شبکه). هرگز خطا نمی‌دهد؛ خطا = پردازشِ عادی."""
    if MEM is None:
        return
    try:
        a = MEM.assess(text, time.time())
        MEM_CTX.update(a=a, text=text, sig=a.signal())
        STATS["mem_assessed"] += 1
        STATS["mem_" + ("same" if a.relation == "same" else ("related" if a.relation == "related" else "new"))] += 1
        if a.relation == "same":
            if a.kind in story_memory.SOURCE_KINDS:
                STATS["mem_k_" + a.kind] += 1
            if a.droppable:
                STATS["mem_shadow_droppable" if settings.MEMORY_MODE != "on" else "mem_support"] += 1
    except Exception:                               # noqa: BLE001
        STATS["mem_errors"] += 1
        MEM_CTX.clear()


def memory_olds(olds):
    """وقتی هیچ «خبر قبلی» برای تحلیل‌گر نیست (بعد از ریستارت RAM خالی است) و حافظه ماجرا را می‌شناسد، آخرین پستِ همان ماجرا نامزد می‌شود."""
    if MEM is None or settings.MEMORY_MODE != "on" or olds or not MEM_CTX.get("a"):
        return olds
    try:
        t = MEM.related_text(MEM_CTX["a"])
    except Exception:                               # noqa: BLE001
        return olds
    if t:
        STATS["mem_olds_fallback"] += 1
        return [t]
    return olds


def memory_after(res, text, verdict, olds):
    """بعد از تحلیل‌گر: (۱) اصلاح/تناقضِ قطعی هرگز به‌عنوان تکرار حذف نمی‌شود؛ (۲) یادداشتِ زمینه‌ی اعتبارسنجی‌شده. خروجی: verdict."""
    a = MEM_CTX.get("a")
    if MEM is None or settings.MEMORY_MODE != "on" or a is None or a.relation != "same":
        return verdict
    try:
        if verdict in ("duplicate", "story_followup") and a.kind == "correction" and a.conf >= 0.7:
            STATS["mem_rescued"] += 1
            return None
        note = res.get("note") if settings.MEMORY_NOTE else ""
        if note and verdict is None:
            n = MEM.validate_note(note, text, a, olds[0] if olds else "")
            if n and not has_dropword(n, settings.DROP_WORDS) and not has_profanity(n, settings.PROFANITY_MIN_LEVEL):
                STORY_META["ctx"] = n
                STATS["mem_notes"] += 1
            else:
                STATS["mem_note_rejected"] += 1
    except Exception:                               # noqa: BLE001
        STATS["mem_errors"] += 1
    return verdict


def memory_remember(key, text, outcome, topic=""):
    """ثبت خبرِ «ارسال‌شده» در حافظه (هر دو مسیر ارسال از brain_remember می‌گذرند). هرگز خطا نمی‌دهد."""
    if MEM is None or outcome != "sent" or not (text or "").strip():
        return
    try:
        a = MEM_CTX.get("a") if MEM_CTX.get("text") == text else None
        if MEM.record(text, time.time(), key[:8], topic or STORY_META.get("topic", ""), assessment=a):
            STATS["mem_recorded"] += 1
    except Exception:                               # noqa: BLE001
        STATS["mem_errors"] += 1


def _council_ops(olds):
    """نظر همه‌ی لایه‌ها برای همین پیام (فقط عدد/برچسب)."""
    if not settings.COUNCIL:
        return []
    try:
        lo, hi = SEM["cal"].thresholds()[:2]
        now = time.time()
        return council.gather(rules=SEM.get("rules"), sem_c=(SEM["c"] if olds and list(olds) == list(SEM.get("olds") or []) else None), thr=(lo, hi),
                              story_n=STORY_META.get("n", 0), sent_hour=sum(1 for t in SENT_TS if now - t < 3600),
                              max_hour=settings.MAX_PER_HOUR, min_imp=settings.MIN_IMPORTANCE,
                              memory=(MEM_CTX.get("sig") if settings.MEMORY_MODE == "on" else None))
    except Exception:                                   # noqa: BLE001  شورا هرگز مسیر اصلی را مختل نمی‌کند
        return []


def _analyze(text, olds, state, exclude=(), ops=()):
    """AIC.analyze با «سیگنال‌های سیستم» (فقط اگر AI پشتیبانی کند)؛ نظر دوم هم همان سیگنال‌ها را می‌بیند."""
    args = [text, olds, settings.DROP_WORDS, state] + ([exclude] if exclude else [])
    hints = council.render(ops) if ops else ""
    if hints and getattr(AIC, "supports_hints", False):
        STATS["council_hints"] = STATS.get("council_hints", 0) + 1
        return AIC.analyze(*args, hints=hints)
    return AIC.analyze(*args)


def _veto(verdict, second, olds, ops):
    """veto_confirmed + شمارنده‌ی «تأییدِ مستقل» (وقتی نظر دوم نیست و لایه‌ی دیگری تأیید کرده)."""
    ok = veto_confirmed(verdict, second, _solo_sim(olds), council.support(ops) if ops else 0)
    if ok and second is None and verdict in ("duplicate", "story_followup"):
        STATS["council_solo_confirm"] = STATS.get("council_solo_confirm", 0) + 1
    return ok


def _member_verdict(res):
    """رأی یک عضو میز از روی تحلیلش: None = ارسال؛ وگرنه کد دلیل حذف (ادامه‌ی ماجرا فقط وقتی STORY_MODE=on)."""
    v = analysis_verdict(res)
    if v is None and story_followup(res) and settings.STORY_MODE == "on":
        v = "story_followup"
    return v


async def _analyze_or_table(text, olds, state, ops):
    """(res, first, tbl): اگر میز گرد تشکیل شد (≥ ROUNDTABLE_MIN پاسخ‌دهنده) tbl = نتیجه‌ی رأی‌گیری؛ وگرنه مسیر قدیمی (تک‌مدل) و tbl=None."""
    if settings.ROUNDTABLE and getattr(AIC, "supports_table", False):
        hints = council.render(ops) if ops else ""
        members = await asyncio.to_thread(AIC.analyze_table, text, olds, settings.DROP_WORDS, state, hints, settings.ROUNDTABLE_SIZE, settings.ROUNDTABLE_TIMEOUT, settings.ROUNDTABLE_GRACE)
        if len(members) >= settings.ROUNDTABLE_MIN:
            tbl = council.table(members, _member_verdict)
            STATS["table_runs"] = STATS.get("table_runs", 0) + 1
            STATS["table_members"] = STATS.get("table_members", 0) + tbl["n"]
            if tbl["split"]:
                STATS["table_split"] = STATS.get("table_split", 0) + 1      # بعضی حذف می‌خواستند ولی اکثریتِ قاطع نبود ⇒ ارسال
            return tbl["res"], tbl["names"][0], tbl
        STATS["table_fallback"] = STATS.get("table_fallback", 0) + 1
        if len(members) == 1:                                               # همان یک پاسخ، «نظر اول» می‌شود (نظر دوم از مدل دیگر)
            return members[0][1], members[0][0], None
    res, first = await asyncio.to_thread(_analyze, text, olds, state, (), ops)
    return res, first, None


def _solo_sim(olds):
    """شباهتِ معنایی‌ای که برای همین فهرستِ olds محاسبه شده (وگرنه None)."""
    return SEM["c"] if (SEM.get("c") is not None and olds and list(olds) == list(SEM.get("olds") or [])) else None


def veto_confirmed(verdict, second, sem_c=None, support=0):
    """نظر دوم: حذف فقط با توافق. اگر نظر دوم در دسترس نباشد: ممنوع/تبلیغ/کم‌اهمیت پذیرفته می‌شود، ولی «تکراری» فقط وقتی که
    شباهتِ معنایی (embedding) هم آن را تأیید کند (sem_c ≥ DUP_SOLO_SIM): دو سیگنالِ مستقل = تأیید. وگرنه پیام تازه حذف نمی‌شود."""
    if second is None:
        if verdict in ("duplicate", "story_followup"):
            return (sem_c is not None and sem_c >= settings.DUP_SOLO_SIM) or support >= 1
        return True
    if verdict == "not_newsworthy":
        return second.get("newsworthy") is False
    if verdict == "story_followup":
        return story_followup(second)
    if verdict == "ai_banned":
        return second["banned"]
    if verdict == "ai_ad":
        return second["ad"]
    if verdict == "duplicate":
        return second["same_event_as"] > 0 and not second["adds_new_info"]
    return bool(settings.MIN_IMPORTANCE) and second["importance"] < settings.MIN_IMPORTANCE


async def apply_analyst(reason, sig, text, state):
    """متن کامل پیام را (با نزدیک‌ترین خبرهای قبلی) یک بار تحلیل می‌کند و تصمیم می‌گیرد. خروجی: (reason, decided)."""
    GATE_IMP["v"] = None
    if not ANALYST["on"] or AIC is None or AIC.mode == "off" or AIC.gate == "off" or reason not in (None, "duplicate"):
        return reason, False
    for _ in range(4):                       # سرویس‌ها شلوغ‌اند: چند ثانیه صبر، نه ارسال بدون بررسی
        if AIC.can_analyze(state):
            break
        await asyncio.sleep(2)
    else:
        STATS["ai_skipped"] += 1
        return reason, False
    olds = list(SEM["olds"]) or ([c[2]["text"] for c in ai_candidates(sig, time.time(), state)] if reason == "duplicate" else [])
    ops = _council_ops(olds)
    res, first, tbl = await _analyze_or_table(text, olds, state, ops)
    if res is None:
        STATS["analyst_errors"] += 1
        return reason, False
    STATS["analyst_calls"] += 1
    STATS[f"imp_{res['importance']}"] += 1
    GATE_IMP["v"] = res["importance"]
    STORY_META["of"], STORY_META["fu"] = res.get("story_of", 0), res.get("follow_up", "")
    STORY_META["topic"], STORY_META["sum"], STORY_META["title"] = res.get("topic", ""), res.get("summary", ""), res.get("title", ""); STORY_META["parent"] = _parent_key(res, olds)
    if SEM["c"] is not None and olds and olds == SEM["olds"]:
        SEM["cal"].add(SEM["c"], res["same_event_as"] > 0 and not res["adds_new_info"])   # برچسب خودکار برای آستانه‌ها
    verdict = analysis_verdict(res)
    if verdict is None and story_followup(res):
        if settings.STORY_MODE == "on":
            verdict = "story_followup"          # تکرار/تفسیرِ همان ماجرا (با تأیید نظر دوم حذف می‌شود)
        elif settings.STORY_MODE == "shadow":
            STATS["story_followup_shadow"] += 1
    if tbl is not None:
        verdict = tbl["verdict"]                # رأی اکثریتِ قاطعِ میز گرد (None = ارسال)
    if verdict is None:
        if reason == "duplicate":
            STATS["analyst_rescued"] += 1
        return None, True
    if tbl is not None:                         # اکثریت خودش تأییدِ مستقل است؛ نظر دوم لازم نیست
        STATS["analyst_veto_confirmed"] += 1
        return verdict, True
    second = None
    if AIC.can_analyze(state, (first,)):
        second, _ = await asyncio.to_thread(_analyze, text, olds, state, (first,), ops)
    if _veto(verdict, second, olds, ops):
        STATS["analyst_veto_confirmed"] += 1
        return verdict, True
    STATS["analyst_veto_overruled"] += 1
    return None, True


AUDIT_REASONS = ("not_news", "dropword", "ad", "profanity", "contest")
AUDIT_DAY = {"day": "", "n": 0}


def audit_wanted(reason):
    """نمونه‌ای از پیام‌های ردشده‌ی قوانین را هم هوش مصنوعی می‌خواند، تا اشتباه‌ات قوانین (پیام خوبِ ردشده) سنجیده شود."""
    if not ANALYST["on"] or AIC is None or AIC.mode == "off" or reason not in AUDIT_REASONS or settings.AUDIT_PER_DAY <= 0:
        return False
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if AUDIT_DAY["day"] != day:
        AUDIT_DAY.update({"day": day, "n": 0})
    if AUDIT_DAY["n"] >= settings.AUDIT_PER_DAY or random.random() > 0.12:
        return False
    AUDIT_DAY["n"] += 1
    return True


async def audit_task(text, reason, state):
    try:
        if not AIC.can_analyze(state):
            return
        res, _ = await asyncio.to_thread(AIC.analyze, text, [], settings.DROP_WORDS, state)
        if res is None:
            return
        STATS[f"audit_{reason}_n"] = STATS.get(f"audit_{reason}_n", 0) + 1
        good = res["newsworthy"] and not res["banned"] and not res["ad"] and res["importance"] >= max(1, settings.MIN_IMPORTANCE)
        if good:
            STATS[f"audit_{reason}_good"] = STATS.get(f"audit_{reason}_good", 0) + 1   # قوانین رد کردند ولی هوش مصنوعی می‌فرستاد
    except Exception:
        pass


async def apply_ai(reason, sig, text, state):
    """فقط موارد مرزی به هوش مصنوعی می‌رسد. حالت shadow: ثبت می‌کند ولی تصمیم را عوض نمی‌کند."""
    if AIC is None or AIC.mode == "off" or reason not in (None, "duplicate"):
        return reason
    cands = ai_candidates(sig, time.time(), state)
    if not cands:
        return reason
    ov, jc, _ = cands[0]
    if (ov >= 0.9 and jc >= 0.7) or ov < 0.5:
        return reason  # یا قطعاً تکراری، یا آشکارا متفاوت
    if not AIC.allow(state):
        STATS["ai_skipped"] += 1
        return reason
    STATS["ai_calls"] += 1
    verdict = await asyncio.to_thread(AIC.judge_duplicate, text, [c[2]["text"] for c in cands], state)
    if verdict is None:
        STATS["ai_errors"] += 1
        return reason
    rule_dup = reason == "duplicate"
    STATS[f"sh_{'dup' if rule_dup else 'new'}_ai_{'dup' if verdict else 'new'}"] += 1
    if AIC.mode != "on":
        return reason
    if rule_dup and not verdict:
        STATS["ai_rescued"] += 1
        return None
    if not rule_dup and verdict:
        STATS["ai_caught"] += 1
        return "duplicate"
    return reason


async def sem_backfill(client, chat):
    """بعد از ریستارت: آخرین پست‌های خودِ کانال را می‌خوانیم و دوباره embed می‌کنیم (متنی در ریپو ذخیره نمی‌شود)."""
    try:
        posts = []
        async for m in client.iter_messages(chat, limit=120):
            body = " ".join((m.message or "").split()).split("✍")[0].strip()
            if len(body) >= 12 and getattr(m, "date", None):
                posts.append((m.date.timestamp(), body))
        posts.sort()
        vecs = await asyncio.to_thread(SEM["emb"].embed, [b for _, b in posts]) if posts else None
        if vecs:
            for (ts, body), v in zip(posts, vecs):
                SEM["mem"].add(v, body, signature(body), now=ts)
            log.info("Semantic memory warmed with %d posts", len(vecs))
        else:
            STATS["sem_errors"] += 1
    except Exception as exc:
        STATS["sem_errors"] += 1
        log.warning("Semantic backfill failed: %s", type(exc).__name__)


def sem_info():
    emb = SEM["emb"]
    lo, hi = SEM["cal"].thresholds()
    return {"mode": SEM["mode"], "provider": getattr(emb, "provider", None), "model": getattr(emb, "model", None),
            "dims": getattr(emb, "dims", None), "probe": getattr(emb, "probe", None), "memory": len(SEM["mem"].items),
            "t_low": lo, "t_high": hi, "calibration_pairs": SEM["cal"].total(),
            "calibration": {k: v for k, v in sorted(SEM["cal"].b.items())}}


# DEFER_Q is now persisted in state.data["defer_q"] for survival across restarts
# In-memory reference for convenience (initialized empty, replaced with state data in run())
DEFER_Q = []


def _serialize_deferred_item(item, msg):
    """Serialize a deferred queue item for storage (msg object not serializable)."""
    return {
        "imp": item["imp"],
        "t": item["t"],
        "key": item["key"],
        "msg_id": msg.id,
        "msg_date": msg.date.timestamp() if getattr(msg, "date", None) else None,
        "raw": item["raw"],
        "text": item["text"],
        "sig": item["sig"],
        "text_only": item["text_only"],
    }


def _deserialize_deferred_item(item, client, tmpdir):
    """Deserialize a deferred queue item by fetching the message from Telegram."""
    # We'll fetch the message lazily when sending
    return {
        "imp": item["imp"],
        "t": item["t"],
        "key": item["key"],
        "msg_id": item["msg_id"],
        "msg_date": item.get("msg_date"),
        "raw": item["raw"],
        "text": item["text"],
        "sig": item["sig"],
        "text_only": item["text_only"],
        "tmpdir": tmpdir,
        "_client": client,  # Reference to fetch message
    }


def defer_enqueue(key, msg, raw, text, sig, text_only, tmpdir, imp, now=None):
    """پیام مهمِ رد‌شده به‌خاطر سقف را نگه می‌دارد. True = در صف ماند (حذف نشد)."""
    if settings.DEFER_MODE != "on" or settings.MAX_PER_HOUR <= 0 or imp is None or imp < settings.DEFER_MIN_IMP:
        return False
    item = {"imp": imp, "t": now or time.time(), "key": key, "msg": msg, "raw": raw, "text": text, "sig": sig or signature(text),
            "text_only": text_only, "tmpdir": tmpdir}
    DEFER_Q.append(item)
    if len(DEFER_Q) > settings.DEFER_MAX_QUEUE:
        DEFER_Q.sort(key=lambda it: (it["imp"], it["t"]))
        victim = DEFER_Q.pop(0)
        if victim is not item:
            defer_reject(victim, "defer_dropped")
            return True
        return False
    return True


def defer_reject(item, stat):
    STATS[stat] += 1
    msg_id = item.get("msg_id") or getattr(item.get("msg"), "id", 0)
    SINK.event(item["key"][:12], msg_id, "rejected", "rate_cap", item["imp"])


async def send_deferred(bale, state, it, client):
    """ارسال پیامِ صف‌مانده با همان مسیر امن معمول؛ قبلش دوباره تکراری‌بودن (نسبت به خبرهایی که در این فاصله رفته‌اند) سنجیده می‌شود."""
    key = it["key"]
    text = it["text"]
    msg_id = it["msg_id"]
    # Fetch message from Telegram (may have been deleted)
    try:
        msg = await client.get_messages(int(key.split(":")[0]) if ":" in key else None, ids=msg_id)
        if not msg:
            # Message no longer available
            STATS["defer_failed"] += 1
            SINK.event(key[:12], msg_id, "failed", "message_not_found")
            return
    except Exception:
        # Can't fetch message
        STATS["defer_failed"] += 1
        SINK.event(key[:12], msg_id, "failed", "fetch_failed")
        return

    reason, sig = classify(it["raw"], text, state)
    sig = sig or it["sig"]
    GATE_IMP["v"] = it["imp"]
    STORY_META.update(n=0, fu="", of=0, topic="", sum="", title="", parent="")
    memory_reset()
    if reason is None:
        reason, _ = await apply_semantic(None, sig, text, state)
    if reason:
        STATS["defer_dup"] += 1
        SINK.event(key[:12], msg.id, "rejected", reason, it["imp"])
        brain_remember(key, msg, text, sig, "rejected", reason)
        return
    try:
        await forward_once(bale, msg, text, it["tmpdir"], it["text_only"], ledger_key(msg, text, it["text_only"]), f"dq:{msg_id}")
    except outbox.Skip as exc:
        STATS[skip_kind(exc)] += 1
        return
    except Exception as exc:                    # noqa: BLE001  (شکست در ارسال صف: دیگر تلاش نمی‌شود؛ خبر در حال کهنه‌شدن است)
        STATS["defer_failed"] += 1
        SINK.event(key[:12], msg.id, "failed", _http_code(exc) or type(exc).__name__)
        return
    STATS["defer_sent"] += 1
    record_sent(state, key, key[:6], msg, text, sig)


async def drain_deferred(bale, state, client, tmpdir):
    """هر دور: منقضی‌ها حذف؛ تا وقتی ظرفیت ساعتی هست، مهم‌ترین پیامِ صف (هم‌اهمیت: تازه‌ترین) ارسال می‌شود."""
    if not DEFER_Q:
        return
    now = time.time()
    # Remove expired items
    for it in [i for i in DEFER_Q if now - i["t"] > settings.DEFER_MAX_MIN * 60]:
        DEFER_Q.remove(it)
        defer_reject(it, "defer_expired")
    if time.monotonic() < OUTAGE["until"] or state.data.get("paused"):
        return
    # Process the queue - handle both in-memory (msg object) and serialized (msg_id) formats
    while DEFER_Q:
        best = max(DEFER_Q, key=lambda i: (i["imp"], i["t"]))
        if rate_limit_reason(best["imp"], time.time()):
            return                              # هنوز ظرفیت نیست
        DEFER_Q.remove(best)
        if "msg" in best:
            # In-memory format with msg object - use directly
            msg = best["msg"]
            key = best["key"]
            text = best["text"]
            reason, sig = classify(best["raw"], text, state)
            sig = sig or best["sig"]
            GATE_IMP["v"] = best["imp"]
            STORY_META.update(n=0, fu="", of=0, topic="", sum="", title="", parent="")
            memory_reset()
            if reason is None:
                reason, _ = await apply_semantic(None, sig, text, state)
            if reason:
                STATS["defer_dup"] += 1
                SINK.event(key[:12], msg.id, "rejected", reason, best["imp"])
                brain_remember(key, msg, text, sig, "rejected", reason)
                continue
            try:
                await forward_once(bale, msg, text, best["tmpdir"], best["text_only"], ledger_key(msg, text, best["text_only"]), f"dq:{msg.id}")
            except outbox.Skip as exc:
                STATS[skip_kind(exc)] += 1
                continue
            except Exception as exc:                    # noqa: BLE001
                STATS["defer_failed"] += 1
                SINK.event(key[:12], msg.id, "failed", _http_code(exc) or type(exc).__name__)
                continue
            STATS["defer_sent"] += 1
            record_sent(state, key, key[:6], msg, text, sig)
        else:
            # Serialized format with msg_id - fetch from Telegram
            await send_deferred(bale, state, best, client)
    # Persist queue to state (serialize any remaining in-memory items)
    to_persist = []
    for it in DEFER_Q:
        if "msg" in it:
            to_persist.append(_serialize_deferred_item(it, it["msg"]))
        else:
            to_persist.append(it)
    state.data["defer_q"] = to_persist
    state.dirty = True


def norm_gate(key, msg, now=None):
    """نرمال‌ساز حجم (volume.py). فقط برای پیامی صدا زده می‌شود که همه‌ی مراحل دیگر «ارسال» گفته‌اند.
    خروجی: None | 'norm_rate' | 'norm_burst'. حالت shadow فقط می‌شمارد. هر خطا ⇒ None (fail-open؛ ارسال هرگز متوقف نمی‌شود)."""
    if settings.NORM_MODE == "off":
        return None
    now = now or time.time()
    try:
        nov, top = None, SEM.get("top")
        if top:
            lo, hi = SEM["cal"].thresholds()[:2]
            if hi > lo:
                nov = max(0.0, min(1.0, (hi - top[0]) / (hi - lo)))     # ۱ = تازه (≤ آستانه‌ی پایین)، ۰ = نزدیک به تکراری (≥ آستانه‌ی بالا)
        imp, fu, src = GATE_IMP["v"], STORY_META.get("fu", ""), key[:6]
        s = NORM.score(imp, nov, STORY_META.get("n", 0), fu, src, f"{key}:{getattr(msg, 'id', 0)}", now)
        reason, info = NORM.decide(imp, s, src, now, SENT_TS, fu)
    except Exception:                                   # noqa: BLE001
        return None
    NORM_LAST["s"], NORM_LAST["info"] = s, info
    if reason and settings.NORM_MODE == "shadow":
        STATS["norm_shadow_" + reason[5:]] += 1         # norm_shadow_rate / norm_shadow_burst: اگر روشن بود رد می‌شد
        return None
    return reason


def norm_hold(text):
    """پیامِ ردشده‌ی نرمال‌ساز حذف نمی‌شود: خلاصه‌ی یک‌جمله‌ای (بدون منبع) به مرور فشرده می‌رود."""
    if not settings.NORM_HOLD:
        return
    HELD_STORE.add({"sum": STORY_META.get("sum") or "", "imp": GATE_IMP["v"], "topic": STORY_META.get("topic", ""), "score": NORM_LAST.get("s")}, text)
    STATS["norm_held"] += 1


async def held_tick(bale, state):
    """مرور فشرده‌ی نگه‌داشته‌شده‌ها: هر NORM_HOLD_EVERY_H ساعت (و ≥ NORM_HOLD_MIN مورد) یک پیام؛ اگر خبر فوری در صف باشد
    حداقل NORM_HOLD_URGENT_MIN دقیقه پس از مرور قبلی. خبرهای فوری هرگز با سقفِ تعداد بریده نمی‌شوند."""
    if settings.NORM_MODE != "on" or not settings.NORM_HOLD or not HELD_STORE.items:
        return
    if time.monotonic() < OUTAGE["until"] or state.data.get("paused"):
        return
    now = time.time()
    fresh = [i for i in HELD_STORE.items if now - i["t"] <= 6 * 3600]
    urgent = [i for i in fresh if i.get("imp") == 5]
    gap = now - state.data["alerts"].get("held_last", 0)
    due = (urgent and gap >= settings.NORM_HOLD_URGENT_MIN * 60) or (len(fresh) >= settings.NORM_HOLD_MIN and gap >= settings.NORM_HOLD_EVERY_H * 3600)
    if not due:
        return
    items = HELD_STORE.pick(now, 6, max(settings.NORM_HOLD_TOP, len(urgent)))[:25]
    if not items:
        return
    text = digest.build(items, 6, settings.SIGNATURE, title="🗂 خبرهای دیگرِ این ساعت‌ها")
    try:
        await asyncio.to_thread(bale.send_text, settings.BALE_DESTINATION, text)
    except Exception as exc:                                     # noqa: BLE001
        if getattr(exc, "delivered", False) is False:
            log.warning("Held digest send failed (%s); will retry", type(exc).__name__)
            return
        log.warning("Held digest delivery unconfirmed; not re-sending")
    state.mark_alert("held_last", now)
    state.save()
    HELD_STORE.clear_before(now + 1)
    SENT_TS.append(now)
    STATS["norm_held_sent"] += 1


def rate_limit_reason(imp, now):
    """سقف نرم ساعتی برای حفاظت از بله (۴۲۹) و کم‌کردن حجم: بالاتر از سقف فقط اهمیت ۵ (یا نامشخص نه)؛ دو برابر سقف هیچ."""
    cap = settings.MAX_PER_HOUR
    if not cap:
        return None
    recent = sum(1 for t in SENT_TS if now - t < 3600)
    if recent >= 2 * cap or (recent >= cap and imp != 5):
        return "rate_cap"
    return None


async def apply_gate(text, state):
    """دروازه‌ی نهایی: فقط می‌تواند پیامِ آماده‌ی ارسال را «رد» کند؛ هرگز چیزی را که قانون‌ها رد کرده‌اند آزاد نمی‌کند."""
    GATE_IMP["v"] = None
    if AIC is None or AIC.mode == "off" or AIC.gate == "off":
        return None
    for _ in range(4):                      # سرویس‌ها شلوخ‌اند: چند ثانیه صبر می‌کنیم، نه ارسال بدون بررسی
        if AIC.allow(state):
            break
        await asyncio.sleep(2)
    else:
        STATS["ai_skipped"] += 1
        return None
    STATS["gate_calls"] += 1
    res = await asyncio.to_thread(AIC.judge_gate, text, settings.DROP_WORDS, state)
    if res is None:
        STATS["gate_errors"] += 1
        return None
    banned, ad, *rest = res
    imp = rest[0] if rest else None
    GATE_IMP["v"] = imp
    if imp:
        STATS[f"imp_{imp}"] += 1
    if banned or ad:
        STATS["sh_gate_banned" if banned else "sh_gate_ad"] += 1
        if AIC.gate == "on":
            return "ai_banned" if banned else "ai_ad"
    if imp is not None and settings.MIN_IMPORTANCE and imp < settings.MIN_IMPORTANCE:
        STATS["sh_gate_low"] += 1
        if AIC.gate == "on":
            return "low_importance"
    return None


async def apply_analyst_and_gate(text, sig, state, olds, prior=None):
    """اجرای همزمان تحلیل‌گر (analyst) و دروازه (gate) برای کاهش تأخیر.
    هر دو banned/ad/importance را چک می‌کنند؛ سخت‌گیرانه‌ترین نتیجه برمی‌گرداند.
    prior = حکم قبلیِ قوانین/معنایی (None یا "duplicate"). اگر AI تصمیمی نگیرد (خاموش/خطا/شلوغ) همین حکم حفظ می‌شود؛
    قبلاً در این حالت حکم «تکراری» پاک می‌شد و پیام تکراری ارسال می‌شد.
    خروجی: (reason, analysed) — reason=None یعنی ارسال شود."""
    GATE_IMP["v"] = None

    analyst_enabled = ANALYST["on"] and AIC is not None and AIC.mode != "off" and AIC.gate != "off"
    gate_enabled = AIC is not None and AIC.mode != "off" and AIC.gate != "off"

    if not analyst_enabled and not gate_enabled:
        return prior, False

    table_on = bool(analyst_enabled and settings.ROUNDTABLE and getattr(AIC, "table_ready", None)
                    and AIC.table_ready(state, settings.ROUNDTABLE_SIZE, settings.ROUNDTABLE_MIN))
    if table_on:
        gate_enabled = False      # میز گرد همان کار دروازه (ممنوعه/تبلیغ/اهمیت) را با چند رأی انجام می‌دهد؛ درخواستِ جدا لازم نیست

    # صبر برای در دسترس بودن سرویس (یک‌بار برای هر دو)
    for _ in range(4):
        if AIC.allow(state):
            break
        await asyncio.sleep(2)
    else:
        STATS["ai_skipped"] += 1
        return prior, False

    async def run_analyst():
        if not analyst_enabled:
            return None, False
        ops = _council_ops(olds)
        res, first, tbl = await _analyze_or_table(text, olds, state, ops)
        if res is None:
            STATS["analyst_errors"] += 1
            return None, False
        STATS["analyst_calls"] += 1
        STATS[f"imp_{res['importance']}"] += 1
        GATE_IMP["v"] = res["importance"]
        STORY_META["of"], STORY_META["fu"] = res.get("story_of", 0), res.get("follow_up", "")
        STORY_META["topic"], STORY_META["sum"], STORY_META["title"] = res.get("topic", ""), res.get("summary", ""), res.get("title", ""); STORY_META["parent"] = _parent_key(res, olds)
        if SEM["c"] is not None and olds and olds == SEM["olds"]:
            SEM["cal"].add(SEM["c"], res["same_event_as"] > 0 and not res["adds_new_info"])
        verdict = analysis_verdict(res)
        if verdict is None and story_followup(res):
            if settings.STORY_MODE == "on":
                verdict = "story_followup"
            elif settings.STORY_MODE == "shadow":
                STATS["story_followup_shadow"] += 1
        if tbl is not None:
            verdict = tbl["verdict"]            # رأی اکثریتِ قاطعِ میز گرد (None = ارسال)
        verdict = memory_after(res, text, verdict, olds)
        if verdict is None:
            if res.get("same_event_as", 0) > 0 and not res.get("adds_new_info", True):
                STATS["analyst_rescued"] += 1
            return None, True
        if tbl is not None:                     # اکثریت خودش تأییدِ مستقل است؛ نظر دوم لازم نیست
            STATS["analyst_veto_confirmed"] += 1
            return verdict, True
        # نظر دوم برای تأیید veto
        second = None
        if AIC.can_analyze(state, (first,)):
            second, _ = await asyncio.to_thread(_analyze, text, olds, state, (first,), ops)
        if _veto(verdict, second, olds, ops):
            STATS["analyst_veto_confirmed"] += 1
            return verdict, True
        STATS["analyst_veto_overruled"] += 1
        return None, True

    async def run_gate():
        if not gate_enabled:
            return None
        STATS["gate_calls"] += 1
        res = await asyncio.to_thread(AIC.judge_gate, text, settings.DROP_WORDS, state)
        if res is None:
            STATS["gate_errors"] += 1
            return None
        banned, ad, *rest = res
        imp = rest[0] if rest else None
        # فقط GATE_IMP را اگر analyst ست نکرده باشد آپدیت کن
        if GATE_IMP["v"] is None:
            GATE_IMP["v"] = imp
        if imp:
            STATS[f"imp_{imp}"] += 1
        if banned or ad:
            STATS["sh_gate_banned" if banned else "sh_gate_ad"] += 1
            if AIC.gate == "on":
                return "ai_banned" if banned else "ai_ad"
        if imp is not None and settings.MIN_IMPORTANCE and imp < settings.MIN_IMPORTANCE:
            STATS["sh_gate_low"] += 1
            if AIC.gate == "on":
                return "low_importance"
        return None

    analyst_task = asyncio.create_task(run_analyst())
    gate_task = asyncio.create_task(run_gate())

    analyst_verdict, analysed = await analyst_task
    gate_verdict = await gate_task

    # ادغام نتایج: سخت‌گیرانه‌ترین برد (reject برنده است)
    if analyst_verdict is not None:
        return analyst_verdict, analysed
    if gate_verdict is not None:
        return gate_verdict, analysed
    return (None if analysed else prior), analysed   # تحلیل‌گر تصمیم نگرفت ⇒ حکم قبلی (مثلاً duplicate) می‌ماند


def bench_update(results, positive):
    """positive=True: قوانین پیام را حتماً ممنوع/تبلیغ می‌دانند؛ False: پیام سالمِ ارسال‌شده."""
    pred = {}
    for name, r in results.items():
        b = BENCH.setdefault(name, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "err": 0})
        if r is None:
            b["err"] += 1
            continue
        flagged = bool(r[0] or r[1])
        pred[name] = flagged
        b[("tp" if flagged else "fn") if positive else ("fp" if flagged else "tn")] += 1
    names = sorted(pred)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            rec = BENCH_PAIR.setdefault(f"{names[i]}|{names[j]}", [0, 0])
            rec[1] += 1
            rec[0] += pred[names[i]] == pred[names[j]]


def bench_wanted():
    if AIC is None or AIC.mode == "off" or settings.BENCH_PER_DAY <= 0:
        return False
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if BENCH_DAY["day"] != day:
        BENCH_DAY.update({"day": day, "n": 0})
    if BENCH_DAY["n"] >= settings.BENCH_PER_DAY or random.random() > settings.BENCH_RATE:
        return False
    BENCH_DAY["n"] += 1
    return True


async def bench_task(text, positive, state):
    try:
        res = await asyncio.to_thread(AIC.bench_gate, text, settings.DROP_WORDS, state)
        if res:
            bench_update(res, positive)
    except Exception:
        pass


STATS_BASE = {}      # آمار جمع‌شده‌ی اجراهای قبلی (از state)
SINCE = {"t": 0}


CAL_STORE = {"legacy": None, "all": {}}     # کالیبراسیونِ ذخیره‌شده: قالب قدیمی + مدل‌به‌مدل


def cal_snapshot():
    """کالیبراسیون همه‌ی مدل‌ها برای ذخیره؛ مدلِ فعلی با داده‌ی زنده، بقیه همان‌طور که بارگذاری شدند."""
    allc = dict(CAL_STORE["all"])
    model = getattr(SEM["emb"], "model", None)
    if model:
        allc[model] = SEM["cal"].b
    return allc


def restore_metrics(state):
    """آمار مقایسه بین اجراها (هر ~۵٫۵ ساعت) حفظ می‌شود: BENCH، توافق‌ها، تأخیرها و شمارنده‌ی سرویس‌ها."""
    m = state.data.get("metrics") or {}
    for k, v in (m.get("bench") or {}).items():
        BENCH[k] = dict(v)
    for k, v in (m.get("pair") or {}).items():
        BENCH_PAIR[k] = list(v)
    LAT_E2E.extend(m.get("e2e") or [])
    STATS_BASE.update({k: v for k, v in (m.get("stats") or {}).items() if isinstance(v, int)})
    SENT_TS.extend(m.get("sent_ts") or [])
    NORM.load(m.get("norm"))
    SINCE["t"] = m.get("since") or time.time()
    SEM["cal"] = semantic.Calibrator(m.get("sem_cal"))
    CAL_STORE["legacy"], CAL_STORE["all"] = m.get("sem_cal"), {k: v for k, v in (m.get("sem_cal_by_model") or {}).items() if isinstance(v, dict)}
    if AIC:
        for p in AIC.providers + AIC.failed:
            rec = (m.get("prov") or {}).get(p.name)
            if rec:
                p.calls, p.okc, p.errc = rec.get("calls", 0), rec.get("ok", 0), rec.get("err", 0)
                p.lat.extend(rec.get("lat") or [])


def snapshot_metrics(state):
    tot = dict(STATS_BASE)
    for k, v in STATS.items():
        if isinstance(v, int):
            tot[k] = tot.get(k, 0) + v
    state.data["metrics"] = {
        "since": SINCE["t"] or time.time(), "sem_cal": SEM["cal"].b, "sem_cal_by_model": cal_snapshot(), "sent_ts": [round(t) for t in list(SENT_TS)[-200:]], "norm": NORM.dump(), "bench": BENCH, "pair": BENCH_PAIR, "e2e": list(LAT_E2E)[-300:], "stats": tot,
        "prov": {p.name: {"calls": p.calls, "ok": p.okc, "err": p.errc, "lat": [round(x) for x in list(p.lat)[-100:]]}
                 for p in ((AIC.providers + AIC.failed) if AIC else [])},
    }
    state.dirty = True
    return tot


def compare_report():
    lat = sorted(LAT_E2E)
    q = lambda f: round(lat[min(len(lat) - 1, int(len(lat) * f))] / 1000, 1) if lat else None
    out = {"github_e2e_sec": {"n": len(lat), "p50": q(0.5), "p95": q(0.95)},
           "providers": AIC.perf() if AIC else {}, "vs_rules": {}, "agreement": {}}
    for name, b in BENCH.items():
        pos, neg = b["tp"] + b["fn"], b["fp"] + b["tn"]
        out["vs_rules"][name] = {**b, "recall": round(b["tp"] / pos, 2) if pos else None,
                                 "false_alarm": round(b["fp"] / neg, 2) if neg else None}
    for k, (agree, tot) in BENCH_PAIR.items():
        out["agreement"][k] = {"agree": agree, "of": tot, "rate": round(agree / tot, 2) if tot else None}
    return out


def _http_code(exc):
    m = re.search(r"HTTP (\d{3})", str(exc))
    return f"http_{m.group(1)}" if m else type(exc).__name__


def apply_reset(state):
    """RESET_TOKEN جدید = «شروع تازه»: پیام‌های جامانده رد می‌شوند و هر منبع از «اکنون» ادامه می‌دهد (مثلاً بعد از عوض‌کردن کانال مقصد).
    هر مقدار فقط یک بار اعمال می‌شود (در state ثبت می‌شود)، پس ریستارت‌های بعدی چیزی را پاک نمی‌کنند."""
    tok = os.environ.get("RESET_TOKEN", "").strip()
    if not tok or state.data.get("reset_token") == tok:
        return False
    state.data["checkpoints"].clear()
    state.data["fails"].clear()
    state.data.get("ledger", {}).clear()           # «شروع تازه» (مثلاً مقصد عوض شده): محتوای قبلاً-ارسال‌شده به مقصد قبلی نباید جلوی مقصد جدید را بگیرد
    state.data["reset_token"] = tok
    state.dirty = True
    state.save()
    log.info("Fresh start requested: backlog skipped, every source continues from now")
    return True


def bale_diag(bale, chat):
    """تشخیص علت: توکن (getMe) یا مقصد (getChat)؛ فقط کد وضعیت، بدون هیچ داده‌ی حساس."""
    out = {}
    for name, call in (("getMe", lambda: bale.get_me()), ("getChat", lambda: bale.get_chat(chat))):
        try:
            call(); out[name] = "ok"
        except Exception as exc:
            out[name] = _http_code(exc)
    return out


def classify(raw, text, state):
    """None = ارسال شود (همراه امضای محتوا)؛ وگرنه دلیلِ ارسال‌نشدن."""
    if not raw.strip():
        return "no_text", None
    if not text.strip():
        return "emptied_by_cleaner", None
    if is_ad(raw) or is_ad(text):
        return "ad", None
    if is_contest(raw) or is_contest(text):
        return "contest", None
    if looks_promotional(text):                       # تبلیغِ واضح (چند نشانه‌ی تبلیغاتی)؛ فقط روی متن پاک‌سازی‌شده
        return "ad", None
    if has_dropword(raw, settings.DROP_WORDS) or has_dropword(text, settings.DROP_WORDS):  # متن خام هم چک می‌شود (اسم‌هایی که پاک‌سازی حذف می‌کند)
        return "dropword", None
    if has_profanity(raw, settings.PROFANITY_MIN_LEVEL):
        return "profanity", None
    if not is_news(text):
        if not (settings.NEWS_GATE == "ai" and AIC is not None and AIC.mode == "on" and AIC.gate != "off"):
            return "not_news", None
        STATS["news_gate_to_ai"] = STATS.get("news_gate_to_ai", 0) + 1     # بدون کلمه‌ی خبری: رد نمی‌شود؛ AI (و میز گرد) درباره‌ی ربط و چرت‌بودنش قضاوت می‌کند
    sig = signature(text)
    now = time.time()
    entries = state.recent_seen(now)
    v2 = is_duplicate(sig, entries, now)
    v1 = is_duplicate_v1(sig, entries, now)
    if v1 and not v2:
        STATS["dup_v1_only"] += 1      # نسخه‌ی قدیمی «تکراری» می‌گفت، نسخه‌ی جدید نه (پیام نجات‌یافته)
    elif v2 and not v1:
        STATS["dup_v2_only"] += 1
    if (v1 if settings.DEDUPE_ENGINE == "v1" else v2):
        return "duplicate", None
    return None, sig


def project_snapshot(state, n_sources, n_failed, tg_lane):
    """وضعیت پروژه برای پنل تلگرام (فقط خواندنی؛ هیچ شمارنده‌ای تغییر نمی‌کند)."""
    tot = dict(STATS_BASE)
    for k, v in STATS.items():
        if isinstance(v, int):
            tot[k] = tot.get(k, 0) + v
    return {"totals": tot, "run": dict(STATS), "uptime_min": int((time.time() - STARTED) / 60),
            "sources": {"count": n_sources, "failed": n_failed}, "paused": bool(state.data.get("paused")),
            "bale": {"diag": BASE_STATUS.get("bale_diag"), "outage_active": time.monotonic() < OUTAGE["until"]},
            "tg_lane": tg_lane.status() if tg_lane else None,
            "ai_providers": ([{"name": p.name, "ok": True} for p in AIC.providers] + [{"name": p.name, "ok": False} for p in AIC.failed]) if AIC else []}


def record_sent(state, key, tag, msg, text, sig):
    """حسابداریِ ارسال موفق برای مسیر صف اولویت (send_deferred).
    process_source همین کارها را «درون‌خطی» انجام می‌دهد، چون نصاب dup_manager به خطوط آن لنگر می‌اندازد؛ هم‌ارزیِ این دو مسیر را
    tests/test_defer.py می‌سنجد (ناهم‌خوانی = تست قرمز)."""
    state.add_seen(sig, time.time())
    RECENT.append({"w": set(sig["w"]), "n": set(sig["n"]), "p": set(sig.get("p", [])), "text": text[:700], "t": time.time()})
    del RECENT[:-40]
    STATS["sent"] = STATS["sent"] + 1   # عمداً «+= 1» نیست: لنگر نصاب dup_manager همان خط را در process_source باید «دقیقاً یک‌بار» پیدا کند
    SINK.event(key[:12], msg.id, "sent", None, GATE_IMP["v"])
    brain_remember(key, msg, text, sig, "sent", None)
    SENT_TS.append(time.time())
    if SEM["vec"] is not None:
        SEM["mem"].add(SEM["vec"], text, sig)
    if OUTAGE["since"]:
        log.info("Bale is back after %d s", int(time.time() - OUTAGE["since"]))
    OUTAGE.update({"until": 0.0, "step": 0, "since": 0.0})
    if getattr(msg, "date", None):
        LAT_E2E.append((datetime.now(timezone.utc) - msg.date).total_seconds() * 1000)
    log.info("Forwarded source=%s", tag)


async def process_source(client, bale, state, entity, tmpdir, scrub=()):
    if state.data.get("paused"):       # توقف ارسال از پنل تلگرام؛ checkpoint جلو نمی‌رود (پس از ادامه، پیام‌های مجاز ارسال می‌شوند)
        return
    own = [getattr(entity, "username", None)] + [getattr(u, "username", None) for u in (getattr(entity, "usernames", None) or [])]
    text_only = any(settings.confuse(u) in settings.get_text_only() for u in own if u)
    key = key_for(entity)
    tag = key[:6]  # نام کانال در لاگ عمومی چاپ نمی‌شود
    names = [getattr(entity, "title", None), getattr(entity, "username", None), *scrub]
    last = state.last_id(key)
    if time.monotonic() < OUTAGE["until"]:
        return  # Bale در دسترس نیست؛ پیام‌ها در تلگرام می‌مانند و بعد از وصل شدن ارسال می‌شوند

    if last:
        messages = await fetch_new(client, entity, last)
    elif settings.BACKFILL_LIMIT > 0:
        messages = list(reversed(await client.get_messages(entity, limit=settings.BACKFILL_LIMIT)))
    else:
        latest = await client.get_messages(entity, limit=1)
        if latest:
            state.set_last_id(key, latest[0].id)
            log.info("First run for source %s: starting from now", tag)
        return

    for msg in messages:
        if msg.id <= last:
            continue
        raw = msg.message or ""
        STORY_META.update(n=0, fu="", of=0, topic="", sum="", title="", parent="")
        memory_reset()
        text = clean_message(raw, getattr(msg, "entities", None), names, settings.BLOCKLIST)
        text, _tails = tail_learn.process(state, key, text)           # امضای تکراریِ همین منبع (یادگیری خودکار؛ فقط هش در state)
        if _tails:
            STATS["tail_learned_strip"] = STATS.get("tail_learned_strip", 0) + _tails
        STATS["seen"] += 1
        too_old = (getattr(msg, "date", None) is not None and settings.MAX_AGE_HOURS > 0 and
                   (datetime.now(timezone.utc) - msg.date).total_seconds() > settings.MAX_AGE_HOURS * 3600)
        _dm = DUPMGR.begin(key, msg, STATS) # [dup_manager]
        reason, sig = ("too_old", None) if too_old else classify(raw, text, state)
        _dm.step("classify", reason) # [dup_manager]
        lkey = ledger_key(msg, text, text_only)
        if reason in (None, "duplicate") and LEDGER.known(lkey):
            reason = "ledger_dup"        # همین محتوا قبلاً رفته یا ادعای ارسالش ثبت شده: رد قطعی؛ مراحل AI اصلاً اجرا نمی‌شوند
        analysed = False
        gated = False
        if reason in (None, "duplicate"):
            sig = sig or signature(text)
            memory_assess(text)
            reason, decided = await apply_semantic(reason, sig, text, state)
            _dm.step("semantic", reason, env=_dm_env(), decided=decided) # [dup_manager]
            if not decided:
                # اجرای همزمان analyst + gate برای کاهش تأخیر
                olds = list(SEM["olds"]) or ([c[2]["text"] for c in ai_candidates(sig, time.time(), state)] if reason == "duplicate" else [])
                olds = memory_olds(olds)
                gated = True                    # دروازه‌ی AI داخل apply_analyst_and_gate اجرا شد (موفق یا ناموفق)؛ دوباره صدا زده نمی‌شود
                reason, analysed = await apply_analyst_and_gate(text, sig, state, olds, prior=reason)
                _dm.step("analyst_gate", reason, env=_dm_env(), analysed=analysed) # [dup_manager]
                if not analysed:
                    reason = await apply_ai(reason, sig, text, state)
                    _dm.step("ai", reason, env=_dm_env()) # [dup_manager]
        # gate در apply_analyst_and_gate ادغام شده است؛ فقط وقتی آن بلوک اجرا نشد (تشخیص معنایی «قطعی» بود) اینجا جداگانه اجرا می‌شود
        if reason is None and not analysed and not gated:
            # تشخیص معنایی «قطعی» تصمیم گرفت و تحلیل‌گر/دروازه‌ی ادغام‌شده اصلاً اجرا نشد: فیلتر AI (تبلیغ/ممنوعه/اهمیت) باید همچنان اجرا شود.
            # (قبلاً بعد از بلوک dup_manager برای هر پیامِ «تحلیل‌نشده» اجرا می‌شد؛ ادغامِ gate داخل `if not decided` آن را برای اکثر پیام‌های جدید حذف کرده بود)
            reason = await apply_gate(text, state)
            _dm.step("gate", reason, env=_dm_env()) # [dup_manager]
        if reason in (None, "duplicate"): # [dup_manager]
            reason = DUPMGR.review(reason, sig, text, state, key, msg, analysed=analysed, sem_top=SEM["top"], sem_hi=SEM["cal"].thresholds()[1], recent=RECENT, stats=STATS, trace=_dm) # [dup_manager]
            _dm.step("dupmgr", reason) # [dup_manager]
        if reason is None and settings.STORY_MODE != "off" and GATE_IMP["v"] is None and STORY_META["n"] >= settings.STORY_UNCHECKED_MIN:
            # AI هیچ اهمیتی نداد (در دسترس نبود) و این ماجرا از قبل چند پست دارد: پیامِ بی‌بررسی به یک ماجرای شلوغ اضافه نمی‌شود
            if settings.STORY_MODE == "on":
                reason = "story_unchecked"
            else:
                STATS["story_unchecked_shadow"] += 1
        if reason is None:
            reason = norm_gate(key, msg) or rate_limit_reason(GATE_IMP["v"], time.time())   # نرمال‌ساز حجم، بعد سقف سخت قدیمی (پشتیبان)
            _dm.step("ratecap", reason) # [dup_manager]
        if audit_wanted(reason):
            t = asyncio.create_task(audit_task(text, reason, state)); _BG.add(t); t.add_done_callback(_BG.discard)
        bench_label = True if reason in ("dropword", "ad") else (False if reason is None else None)
        if bench_label is not None and bench_wanted():
            t = asyncio.create_task(bench_task(text, bench_label, state)); _BG.add(t); t.add_done_callback(_BG.discard)
        if reason:
            # rate_cap = دفعاتِ رسیدن به سقف (چه صف‌مانده چه حذف‌شده). خط بعد بدون توضیحِ انتهایی بماند: لنگر نصاب dup_manager تطبیق کامل خط است
            STATS[reason] += 1
            _dm.finish(state, reason) # [dup_manager]
            if reason in ("norm_rate", "norm_burst"):
                norm_hold(text)                 # حذف نمی‌شود؛ در مرور فشرده می‌آید
            if reason == "rate_cap" and defer_enqueue(key, msg, raw, text, sig, text_only, tmpdir, GATE_IMP["v"]):
                STATS["deferred"] += 1          # حذف نشد: در صف اولویت می‌ماند (DEFER_MODE=on)؛ رویداد نهایی بعداً ثبت می‌شود
            else:
                SINK.event(key[:12], msg.id, "rejected", reason, GATE_IMP["v"] if reason == "rate_cap" else None)
            brain_remember(key, msg, text, sig, "rejected", reason)
        else:
            try:
                await forward_once(bale, msg, text, tmpdir, text_only, lkey, f"{tag}:{msg.id}")
                state.add_seen(sig, time.time())
                RECENT.append({"w": set(sig["w"]), "n": set(sig["n"]), "p": set(sig.get("p", [])), "text": text[:700], "t": time.time()})
                del RECENT[:-40]
                STATS["sent"] += 1
                _dm.finish(state, None) # [dup_manager]
                SINK.event(key[:12], msg.id, "sent", None, GATE_IMP["v"])
                brain_remember(key, msg, text, sig, "sent", None)
                SENT_TS.append(time.time())
                if SEM["vec"] is not None:
                    SEM["mem"].add(SEM["vec"], text, sig)
                if OUTAGE["since"]:
                    log.info("Bale is back after %d s", int(time.time() - OUTAGE["since"]))
                OUTAGE.update({"until": 0.0, "step": 0, "since": 0.0})
                if getattr(msg, "date", None):
                    LAT_E2E.append((datetime.now(timezone.utc) - msg.date).total_seconds() * 1000)
                log.info("Forwarded source=%s", tag)
            except outbox.Skip as exc:
                # نه خطاست و نه ارسال: یا تکرارِ قطعی (ledger_dup) یا ارسالِ نامشخص (delivery_unknown). در هر دو «تمام‌شده» حساب می‌شود
                # و checkpoint جلو می‌رود؛ شکست/تلاش مجدد ثبت نمی‌شود (همان چیزی که تکراری می‌ساخت).
                kind = skip_kind(exc)
                STATS[kind] += 1
                _dm.finish(state, kind)
                SINK.event(key[:12], msg.id, "rejected", kind)
                brain_remember(key, msg, text, sig, "rejected", kind)
                if kind == "delivery_unknown":
                    log.warning("Delivery unconfirmed source=%s; not re-sending (LEDGER_AMBIGUOUS=%s)", tag, LEDGER.policy)
                    await alert(bale, state, "delivery_unknown", "a send ended with an unconfirmed result (timeout/disconnect) and was NOT re-sent to avoid a duplicate. Check the channel; see status.json delivery_unknown.")
            except FloodWaitError:
                raise
            except Exception as exc:
                STATS["failed"] += 1
                _dm.finish(state, "failed") # [dup_manager]
                _c = _http_code(exc)
                SINK.event(key[:12], msg.id, "failed", _c or type(exc).__name__)
                # فقط نوع خطا و پیام کوتاهِ خود Bale/شبکه (بدون متن پیام یا اطلاعات منبع)
                STATS["last_fail"] = (type(exc).__name__ + ": " + re.sub(r"\d{6,}|https?://\S+", "?", str(exc))[:80])
                state.add_fail(key, msg.id)
                fails = state.fail_count(key, msg.id)
                if SERVICE_ERR.search(str(exc)):
                    # خطای سراسری (توکن/مقصد/شبکه/سرور Bale): پیام را رد نکن؛ عقب‌نشینی نمایی و تلاش مجدد
                    STATS["bale_outage"] += 1
                    OUTAGE["since"] = OUTAGE["since"] or time.time()
                    OUTAGE["step"] = min(OUTAGE["step"] + 1, 5)
                    OUTAGE["until"] = time.monotonic() + min(30 * 2 ** (OUTAGE["step"] - 1), 300)
                    log.error("Bale unavailable (%s); retry in %ds, message kept", _http_code(exc), int(OUTAGE["until"] - time.monotonic()))
                    if time.monotonic() - OUTAGE["diag_at"] > 600:
                        OUTAGE["diag_at"] = time.monotonic()
                        BASE_STATUS["bale_diag"] = await asyncio.to_thread(bale_diag, bale, settings.BALE_DESTINATION)
                    await alert(bale, state, "bale_down", f"Bale is unavailable ({_http_code(exc)}); messages are kept and will be retried.")
                    state.save()
                    if fails < settings.MAX_FAILS_SERVICE:
                        return
                log.error("Forward failed source=%s (%d/%d): %s", tag, fails,
                          settings.MAX_FAILS, type(exc).__name__)
                state.save()
                if not SERVICE_ERR.search(str(exc)) and fails < settings.MAX_FAILS:
                    return  # checkpoint جلو نمی‌رود؛ دور بعد دوباره تلاش می‌شود
                await alert(bale, state, "skipped",
                            f"a message was skipped after {settings.MAX_FAILS} failed sends (source {tag}).")
        state.clear_fail(key, msg.id)
        state.set_last_id(key, msg.id)
        state.save()


async def digest_tick(bale, state):
    """در ساعت‌های DIGEST_HOURS (وقت تهران) یک‌بار «مرور خبرهای مهم» می‌فرستد؛ کمتر از DIGEST_MIN_ITEMS خبر = نمی‌فرستد (تا پایان همان ساعت دوباره می‌سنجد)."""
    if not settings.DIGEST or time.monotonic() < OUTAGE["until"] or state.data.get("paused"):
        return
    now_utc = datetime.now(timezone.utc)
    hours = digest.parse_hours(settings.DIGEST_HOURS)
    if not hours or not DIGEST_STORE.due_slot(now_utc, hours, state.data["alerts"].get("digest_last", 0)):
        return
    now = time.time()
    items = DIGEST_STORE.pick(now, settings.DIGEST_WINDOW_H, settings.DIGEST_TOP)
    if len(items) < settings.DIGEST_MIN_ITEMS:
        return
    text = digest.build(items, int(settings.DIGEST_WINDOW_H), settings.SIGNATURE)
    try:
        await asyncio.to_thread(bale.send_text, settings.BALE_DESTINATION, text)
    except Exception as exc:                                     # noqa: BLE001
        if getattr(exc, "delivered", False) is False:
            log.warning("Digest send failed (%s); will retry", type(exc).__name__)
            return                                               # قطعاً نرفته: دور بعد دوباره
        log.warning("Digest delivery unconfirmed; not re-sending")   # نامشخص: دوباره نمی‌فرستیم (تکراری نشود)
    state.mark_alert("digest_last", now)
    state.save()
    DIGEST_STORE.clear_before(now + 1)
    STATS["digest_sent"] = STATS.get("digest_sent", 0) + 1


def write_status(info):
    """وضعیت غیرحساس برای عیب‌یابی (نوع خطاها) در کنار state ذخیره می‌شود."""
    try:
        path = os.path.join(os.path.dirname(settings.STATE_FILE) or ".", "status.json")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(info, fh, ensure_ascii=False, indent=1, sort_keys=True)
    except OSError:
        pass


async def resolve_sources(client, state):
    sources = settings.get_sources()
    status = {"dialogs": "ok", "count": len(sources), "sources": {}}
    failed = []
    try:
        await client.get_dialogs()  # کش کردن موجودیت‌ها (کانال‌های عضو‌شده بدون درخواست resolve پیدا می‌شوند)
    except Exception as exc:
        status["dialogs"] = type(exc).__name__
        log.warning("get_dialogs failed: %s", type(exc).__name__)
    entities = []
    for index, source in enumerate(sources, 1):
        try:
            invite = INVITE_RE.search(source)
            if invite:
                res = await client(CheckChatInviteRequest(invite.group(1)))
                if not isinstance(res, ChatInviteAlready):
                    raise ValueError("not a member")
                entity = res.chat
            else:
                target = int(source) if re.fullmatch(r"-?\d+", source) else source
                entity = await client.get_entity(target)
                await asyncio.sleep(0.5)  # فاصله بین resolveها (جلوگیری از FloodWait)
            entities.append(entity)
            status["sources"][str(index)] = "ok"
            log.info("Source #%d ready", index)
        except FloodWaitError as exc:
            failed.append(index)
            status["sources"][str(index)] = f"FloodWait {exc.seconds}s"
            log.warning("Source #%d flood wait %ss; retry next run", index, exc.seconds)
        except Exception as exc:
            failed.append(index)
            # فقط نوع خطا ثبت می‌شود، نه متن آن (متن خطا ممکن است یوزرنیم منبع را داشته باشد)
            status["sources"][str(index)] = type(exc).__name__
            log.error("Could not resolve source #%d: %s", index, type(exc).__name__)
    # حذف منبع بر اساس یوزرنیم/عنوان (SOURCES_REMOVE)، حتی اگر در SOURCES به شکل دیگری آمده باشد
    terms = [settings.confuse(t) for t in settings.get_remove_terms()]
    add_terms = settings.get_add_terms()
    keep = []
    for e in entities:
        unames = [getattr(e, "username", None)] + [getattr(u, "username", None) for u in (getattr(e, "usernames", None) or [])]
        unames = [settings.confuse(u) for u in unames if u]
        title = settings.confuse(getattr(e, "title", None) or "")
        if any(u in add_terms for u in unames):
            keep.append(e)   # منبعی که صریحاً با SOURCES_ADD آمده، حذف نمی‌شود
            continue
        if any(u in terms for u in unames) or any(len(t) >= 6 and t in title for t in terms) \
                or any(len(t) >= 6 and t in u for t in terms for u in unames):
            continue
        keep.append(e)
    status["removed_by_rule"] = len(entities) - len(keep)
    entities = keep
    state.save()
    BASE_STATUS.update(status)
    write_status(status)
    return entities, failed


async def changed_entities(client, state, entities):
    """با یک درخواست، کانال‌هایی را که پیام جدید دارند پیدا می‌کند؛ در صورت خطا همه را برمی‌گرداند."""
    try:
        tops = {}
        for i in range(0, len(entities), 90):
            chunk = entities[i:i + 90]
            peers = [InputDialogPeer(await client.get_input_entity(e)) for e in chunk]
            res = await client(GetPeerDialogsRequest(peers=peers))
            for d in res.dialogs:
                tops[utils.get_peer_id(d.peer)] = d.top_message
        out = []
        for e in entities:
            top = tops.get(utils.get_peer_id(e))
            last = state.last_id(key_for(e))
            if top is None or not last or top > last:
                out.append(e)
        return out
    except Exception as exc:
        log.warning("Peer-dialog precheck failed (%s); polling all", type(exc).__name__)
        return entities


def _dm_env(): # [dup_manager]
    """وضعیت مراحل هوش مصنوعی برای ثبت دلیل SKIPPED (فقط خواندن).""" # [dup_manager]
    emb = SEM.get("emb") # [dup_manager]
    on = AIC is not None and AIC.mode != "off" # [dup_manager]
    return {"sem_on": SEM["mode"] != "off" and emb is not None and bool(getattr(emb, "provider", None)), # [dup_manager]
            "analyst_on": bool(ANALYST["on"]), "ai_on": on, "gate_on": on and AIC.gate != "off"} # [dup_manager]
# [dup_manager]
# [dup_manager]
async def dm_restore_tick(client, bale, state, entities, tmpdir, scrub): # [dup_manager]
    """بازیابی «تکراریِ ردشده» (درخواست از پنل): پیام از خود تلگرام دوباره خوانده می‌شود (متن در state نیست) و فقط یک بار به بله می‌رود.""" # [dup_manager]
    if not state.data.get("dm_restore") or state.data.get("paused") or time.monotonic() < OUTAGE["until"]: # [dup_manager]
        return # [dup_manager]
    ents = {key_for(e)[:12]: e for e in entities} # [dup_manager]
# [dup_manager]
    async def fetch(src, mid): # [dup_manager]
        e = ents.get(src) # [dup_manager]
        if e is None: # [dup_manager]
            return None # [dup_manager]
        m = await client.get_messages(e, ids=mid) # [dup_manager]
        return (e, m) if m else None # [dup_manager]
# [dup_manager]
    async def send(src, pair): # [dup_manager]
        e, m = pair # [dup_manager]
        own = [getattr(e, "username", None)] + [getattr(u, "username", None) for u in (getattr(e, "usernames", None) or [])] # [dup_manager]
        text_only = any(settings.confuse(u) in settings.get_text_only() for u in own if u) # [dup_manager]
        text = clean_message(m.message or "", getattr(m, "entities", None), [getattr(e, "title", None), getattr(e, "username", None), *scrub], settings.BLOCKLIST) # [dup_manager]
        if not text.strip(): # [dup_manager]
            raise LookupError("empty after cleaning") # [dup_manager]
        await forward(bale, m, text, tmpdir, text_only)   # استثنا = ارسال نشده/نامعلوم؛ فقط بازگشت عادی یعنی موفق # [dup_manager]
        state.add_seen(signature(text), time.time()) # [dup_manager]
        SENT_TS.append(time.time()) # [dup_manager]
# [dup_manager]
    try: # [dup_manager]
        n = await DUPMGR.process_restores(state, fetch, send) # [dup_manager]
        if n: # [dup_manager]
            STATS["dm_restored"] = STATS.get("dm_restored", 0) + n # [dup_manager]
            log.info("Restored %d message(s) wrongly rejected as duplicate", n) # [dup_manager]
    except Exception as exc:  # noqa: BLE001  بازیابی هرگز مسیر اصلی را مختل نمی‌کند # [dup_manager]
        log.warning("Restore failed: %s", type(exc).__name__) # [dup_manager]
# [dup_manager]
# [dup_manager]
async def run():
    required = ["TG_API_ID", "TG_API_HASH", "TG_SESSION", "BALE_BOT_TOKEN", "SOURCES"]
    missing = [n for n in required if not os.environ.get(n, "").strip()]
    if missing:
        log.error("Missing secrets: %s", ", ".join(missing))
        return 2

    client = TelegramClient(
        StringSession(os.environ["TG_SESSION"].strip()),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"].strip(),
    )
    bale = BaleClient(os.environ["BALE_BOT_TOKEN"].strip())
    state = State(settings.STATE_FILE)
    global LEDGER
    LEDGER = outbox.from_env(state)
    global MEM
    MEM = story_memory.from_env_settings(state, settings)          # MEMORY_MODE=off ⇒ None
    if MEM is not None:
        log.info("Story memory on (mode=%s, stories=%d)", MEM.mode, len(MEM.stories))
    log.info("Delivery ledger on (%s, policy=%s, durable=%s, entries=%d)", "shared" if getattr(LEDGER, "url", None) else "git-only", LEDGER.policy, LEDGER.durable, len(LEDGER.d))
    tg_lane = TelegramLane.from_env(state)       # مسیر دوم: ربات تلگرام → کانال تلگرام (اگر تنظیم شده باشد)
    tg_task = None
    if tg_lane:
        bale = FanoutBale(bale, tg_lane, settings.BALE_DESTINATION, settings.SIGNATURE, os.environ.get("TG_SIGNATURE", ""))
        tg_task = asyncio.create_task(tg_lane.run())
        tg_lane.buttons = reactions.from_env(state, settings, tg_lane.chat)   # دکمه‌های لینک؛ واکنش‌ها بعد از بالا آمدن پنل روشن می‌شوند
        log.info("Telegram lane enabled%s", " (buttons on)" if tg_lane.buttons else "")
    SINK.dest = "bale+tg" if tg_lane else "bale"
    sink_task = asyncio.create_task(SINK.run()) if SINK.enabled else None
    if sink_task:
        log.info("Supabase sink enabled")
    brain_task = asyncio.create_task(BRAIN.run()) if BRAIN.enabled else None
    if brain_task:
        log.info("Admin brain enabled (mode=%s)", BRAIN.mode)
    tmpdir = tempfile.mkdtemp(prefix="balebot_")
    deadline = time.monotonic() + settings.LOOP_SECONDS

    promo_stop, promo_task = asyncio.Event(), None
    await client.connect()
    try:
        if not await client.is_user_authorized():
            log.error("Telegram session is not authorized. Regenerate TG_SESSION.")
            await alert(bale, state, "session", "the Telegram session is invalid. Regenerate TG_SESSION (python generate_session.py) and update the secret.")
            return 3
        # Initialize deferred queue from persisted state
        global DEFER_Q
        persisted = state.data.get("defer_q", [])
        if persisted:
            DEFER_Q.extend(persisted)
            log.info("Restored %d deferred message(s) from state", len(persisted))
        entities, failed = await resolve_sources(client, state)
        if not entities:
            log.error("No source could be resolved.")
            await alert(bale, state, "nosources", "no source could be resolved. Check SOURCES and the Telegram membership.")
            return 4
        if failed:
            await alert(bale, state, "badsources",
                        f"{len(failed)} source(s) could not be resolved (positions in SOURCES: {', '.join(map(str, failed))}).")

        # رویداد تلگرام: به‌محض رسیدن پیام جدید حلقه بیدار می‌شود (تأخیر حدود ۱ ثانیه)
        wake = asyncio.Event()

        @client.on(events.NewMessage(chats=entities))
        async def _on_new_message(event):
            wake.set()

        global AIC
        keypool.bind(state)                               # سابقه‌ی سهمیه‌ی کلیدها پیش از آزمون اولیه
        AIC = ai_mod.AI(keys=api_keys.load(state))        # کلیدهای پنل (/api) اول مصرف می‌شوند، بعد متغیرهای محیطی
        await asyncio.to_thread(AIC.init)
        BASE_STATUS["ai"] = AIC.info()
        apply_reset(state)
        restore_metrics(state)
        SEM["mode"] = os.environ.get("SEMANTIC_MODE", "on").strip().lower() or "on"
        ANALYST["on"] = (os.environ.get("ANALYST_MODE", "on").strip().lower() or "on") != "off"
        if SEM["mode"] != "off":
            emb = semantic.Embedder()
            await asyncio.to_thread(emb.init)
            SEM["emb"] = emb
            SEM["cal"] = semantic.calibration_for(emb.model, CAL_STORE["legacy"], CAL_STORE["all"])
            if emb.provider and tg_lane:
                asyncio.create_task(sem_backfill(client, tg_lane.chat))
        BASE_STATUS["bale_diag"] = await asyncio.to_thread(bale_diag, bale, settings.BALE_DESTINATION)
        scrub = collect_names(entities)
        panel, panel_tasks = None, []
        try:
            panel = await tg_panel.build_panel(client, state, lambda: project_snapshot(state, len(entities), len(failed), tg_lane), wake=wake.set)
        except Exception as exc:                 # noqa: BLE001  خرابی پنل هرگز نباید ارسال را مختل کند
            log.warning("Telegram panel disabled: %s", type(exc).__name__)
        if panel:
            panel.on_collect = SINK.channel_and_posts      # عکس ساعتی کانال و آمار پست‌ها → Supabase
            panel.dup_mgr = DUPMGR # [dup_manager]
            panel.ai = AIC                                # برای /ask
            panel_tasks = [asyncio.create_task(panel.run()), asyncio.create_task(panel.snapshot_loop())]
            if tg_lane is not None and tg_lane.buttons is not None and settings.TG_REACTIONS:
                tg_lane.buttons.react = True                  # از این لحظه ضربه‌ها پاسخ داده می‌شوند (پنل getUpdates را می‌خواند)
                panel.reactions = tg_lane.buttons
                panel_tasks.append(asyncio.create_task(tg_lane.buttons.run(panel)))
                log.info("Reaction buttons enabled")
            log.info("Telegram panel enabled (%d admin(s))", len(panel.admins))
            panel.groups = groups.build(panel)         # دستیار گروه (اگر Supabase تنظیم شده باشد)
            if panel.groups:
                panel_tasks.append(asyncio.create_task(panel.groups.run()))
                log.info("Group assistant enabled")
                if tg_lane is not None:
                    tg_lane.on_published = panel.groups.cc.published      # نظر ربات زیر هر پستی که همین حالا منتشر شد
        if settings.PROMO_LOOP == "on":
            promo_task = asyncio.create_task(promo_loop(bale, state, promo_stop, settings.BALE_DESTINATION,
                                                        settings.PROMO_TEXT, settings.PROMO_INTERVAL, settings.PROMO_VISIBLE))
            log.info("Promo loop is ON (interval=%ss, visible=%ss)", settings.PROMO_INTERVAL, settings.PROMO_VISIBLE)
        last_ping = 0.0
        last_revive = time.monotonic()
        # Adaptive fallback poll: start at base interval, increase when sources are quiet
        poll_interval = settings.POLL_INTERVAL
        min_poll_interval = settings.POLL_INTERVAL
        max_poll_interval = getattr(settings, "MAX_POLL_INTERVAL", 300)  # 5 min max
        poll_backoff_factor = 1.5
        consecutive_empty = 0
        wake.set()  # دور اول: بررسی فوری برای جبران پیام‌های زمان خاموشی
        while True:
            wake.clear()
            any_new = False
            for entity in await changed_entities(client, state, entities):
                try:
                    await process_source(client, bale, state, entity, tmpdir, scrub)
                    any_new = True
                except FloodWaitError as exc:
                    log.warning("Telegram flood wait: %ss", exc.seconds)
                    if exc.seconds > max(0, deadline - time.monotonic()):
                        state.save()
                        return 0
                    await asyncio.sleep(exc.seconds + 1)
                except Exception as exc:
                    log.error("Source %s failed: %s", key_for(entity)[:6], type(exc).__name__)
            try:
                await drain_deferred(bale, state, client, tmpdir)
            except Exception as exc:            # noqa: BLE001
                log.error("Deferred drain failed: %s", type(exc).__name__)
            state.save()
            try:
                await digest_tick(bale, state)
                await held_tick(bale, state)
            except Exception as exc:            # noqa: BLE001  (دایجست هرگز نباید حلقه‌ی اصلی را بشکند)
                log.error("Digest tick failed: %s", type(exc).__name__)
            await dm_restore_tick(client, bale, state, entities, tmpdir, scrub) # [dup_manager]
            totals = snapshot_metrics(state)
            if tg_lane:
                BASE_STATUS["tg"] = tg_lane.status()
            BASE_STATUS["tail_learn"] = tail_learn.stats(state)
            if MEM is not None:
                BASE_STATUS["memory"] = MEM.stats()                          # فقط شمارنده (تعداد ماجرا/واقعیت)؛ بدون متن
            if tg_lane and tg_lane.buttons:
                BASE_STATUS["buttons"] = tg_lane.buttons.status()
            if panel:
                BASE_STATUS["panel"] = panel.status()
            if BRAIN.enabled:
                BASE_STATUS["brain"] = BRAIN.status_info()
            BASE_STATUS["dupmgr"] = DUPMGR.status_info() # [dup_manager]
            BASE_STATUS["ledger"] = LEDGER.stats()
            if SINK.enabled:
                BASE_STATUS["supabase"] = SINK.status_info()
                SINK.status(os.environ.get("GITHUB_RUN_ID"), int((time.time() - STARTED) / 60), STATS,
                            {"tg": tg_lane.status() if tg_lane else None, "paused": bool(state.data.get("paused"))})
            write_status({**BASE_STATUS, "stats": dict(STATS), "stats_total": totals, "sem": sem_info(), "bale_outage": ({"since_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(OUTAGE["since"])), "retry_in_s": max(0, int(OUTAGE["until"] - time.monotonic()))} if OUTAGE["since"] else None),
                          "since_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(SINCE["t"] or time.time())), "ai_stats": dict(AIC.stats) if AIC else {}, "compare": compare_report(), "uptime_min": int((time.time() - STARTED) / 60)})
            if AIC is not None and AIC.failed and time.monotonic() - last_revive >= 600:
                last_revive = time.monotonic()
                back = await asyncio.to_thread(AIC.revive)     # سرویسی که موقتاً (۵۰۳/۴۲۹) افتاده بود برمی‌گردد
                if back:
                    BASE_STATUS["ai"] = AIC.info()
                    log.info("AI provider(s) back: %s", ",".join(back))
            if settings.HEALTHCHECK_URL and time.monotonic() - last_ping >= 240:
                last_ping = time.monotonic()
                await asyncio.to_thread(ping_healthcheck)
            if time.monotonic() + poll_interval >= deadline:
                break
            # Adaptive fallback poll: increase interval when no new messages
            if any_new or wake.is_set():
                consecutive_empty = 0
                poll_interval = min_poll_interval
            else:
                consecutive_empty += 1
                poll_interval = min(max_poll_interval, int(poll_interval * poll_backoff_factor))
            # تا رویداد جدید بیاید منتظر می‌ماند؛ adaptive interval فقط پشتیبان است
            try:
                await asyncio.wait_for(wake.wait(), timeout=poll_interval)
            except asyncio.TimeoutError:
                pass
        return 0
    finally:
        try:
            promo_stop.set()
            if promo_task:
                await asyncio.wait_for(promo_task, timeout=20)  # پیامِ در حال نمایش پاک شود
        except Exception:
            pass
        if panel_tasks:
            panel.stop()
            for t_ in panel_tasks:
                t_.cancel()
        if sink_task:                            # ارسال نهایی صف Supabase (حداکثر ۱۵ ثانیه)
            SINK.stop()
            try:
                await asyncio.wait_for(asyncio.to_thread(SINK.flush_sync), timeout=15)
            except Exception:
                pass
            sink_task.cancel()
        if brain_task:                           # ارسال نهایی صف حافظه‌ی چندروزه (حداکثر ۱۵ ثانیه)
            BRAIN.stop()
            try:
                await asyncio.wait_for(asyncio.to_thread(BRAIN.flush_sync), timeout=15)
            except Exception:
                pass
            brain_task.cancel()
        if tg_lane:                              # صف تلگرام تا ۳۰ ثانیه فرصت می‌گیرد خالی شود؛ سپس tg_seen ذخیره می‌شود
            try:
                for _ in range(30):
                    if not tg_lane.status()["queued"]:
                        break
                    await asyncio.sleep(1)
                tg_lane.stop()
                await asyncio.wait_for(tg_task, timeout=10)
            except Exception:
                pass
        state.save()
        await client.disconnect()
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_bale():
    """یک پیام آزمایشی به مقصد بله می‌فرستد و نتیجه را در status.json می‌نویسد."""
    token = os.environ.get("BALE_BOT_TOKEN", "").strip()
    result = "ok"
    try:
        BaleClient(token).send_text(settings.BALE_DESTINATION, "✅ تست اتصال Balebot — این پیام آزمایشی است.")
    except Exception as exc:
        result = f"{type(exc).__name__}: {exc}"[:160]
    write_status({"bale_test": result})
    log.info("Bale test: %s", "ok" if result == "ok" else "failed")
    return 0 if result == "ok" else 5


if __name__ == "__main__":
    if "--test-bale" in sys.argv:
        sys.exit(test_bale())
    sys.exit(asyncio.run(run()))
# rich-render:v1
# story-thread:v1
