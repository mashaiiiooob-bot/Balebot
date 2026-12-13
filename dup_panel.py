"""نمای پنل مدیریت پیام‌ها (تلگرام): آمار، تکراری‌ها، خبرهای تکمیلی، ردشده‌ها، تاریخچه، دلیل تصمیم و بازیابی.

به tg_panel.Panel.page وصل می‌شود (هوک «# [dup_manager]»): کلیدهای dm / dmx / dmr به page() همین ماژول می‌روند.
همه‌ی داده از state (متادیتای پایدار) خوانده می‌شود؛ متن پیام در state نیست. اگر مدیر زنده (panel.dup_mgr) در دسترس باشد،
متن کوتاه‌شده‌ی چند تصمیم اخیر (فقط در RAM همین اجرا) هم برای ادمین نشان داده می‌شود. خروجی HTML است (parse_mode پنل).
"""
import html
import os
import time

import dup_manager as dm

KINDS = ("dm", "dmx", "dmr", "dmc")
SHOW = 6

_OUT = {"sent": "ارسال شد", "failed": "ارسال ناموفق", "restored": "بازیابی و ارسال شد", "restore_unconfirmed": "بازیابی: نتیجه نامشخص"}
_DEC = {dm.NEW: "مستقل", dm.DUPLICATE: "تکرار", dm.UPDATE: "تکمیلی", dm.REVIEW: "مشکوک"}
_ST = {dm.PASS: "✅ عبور", dm.REJECT: "⛔ رد", dm.SKIPPED: "⏭ اجرا نشد", dm.ERROR: "⚠️ خطا"}
_STAGE = {"classify": "قوانین", "semantic": "معنایی", "analyst": "تحلیل‌گر", "ai": "هوش مصنوعی", "dupmgr": "مدیر تکراری",
          "gate": "دروازه", "ratecap": "سقف ساعتی", "deliver": "ارسال"}
_WHY = {"strong_evidence": "شاهد قوی", "exact_text": "متن یکسان", "llm_confirmed": "تأیید تحلیل‌گر و نظر دوم", "lexical_high": "شباهت واژگانی بالا",
        "semantic_and_lexical": "شباهت معنایی و واژگانی", "new_numbers": "عدد تازه", "new_places": "مکان تازه",
        "correction_or_followup": "اصلاحیه/پیگیری", "ai_unavailable": "خطا/ناتوانی AI (تردید)", "llm_only": "فقط نظر LLM (کافی نیست)",
        "semantic_only": "فقط شباهت معنایی (کافی نیست)", "evidence_not_strong": "شاهد قوی نیست", "no_lexical_match": "همتای واژگانی ندارد",
        "no_related_message": "خبر مستقل", "related_event_new_info": "همان رویداد با اطلاعات تازه", "conflict": "تضاد عدد/مکان"}


def esc(s):
    return html.escape(str(s), quote=False)


def btn(text, data):
    assert len(data.encode()) <= 64, data     # محدودیت callback_data در تلگرام
    return {"text": text, "callback_data": data}


def _nav(extra=None):
    return list(extra or []) + [btn("🏠 منو", "m"), btn("🔄", "rf")]


def _log(state):
    return list(state.data.get("dm_log", []))


def _queued(state):
    return {x.get("id") for x in state.data.get("dm_restore", []) if isinstance(x, dict)}


def _ago(ts, now):
    m = max(0, int((now - ts) / 60))
    return f"{m} دقیقه پیش" if m < 120 else f"{m // 60} ساعت پیش"


def _out(r, queued=()):
    o = r.get("out", "")
    if r["id"] in queued:
        return "در صف بازیابی"
    return "رد شد: " + o.split(":", 1)[1] if o.startswith("rejected:") else _OUT.get(o, o)


def restorable(r, queued=()):
    return r.get("out") == "rejected:duplicate" and not r.get("restored") and r.get("id") not in queued


def _trace(r):
    rows = []
    for part in str(r.get("trace", "")).split(">"):
        name, _, rest = part.partition(":")
        status, _, why = rest.partition(":")
        if name:
            rows.append((name, status, why))
    return rows


def _line(r, now, queued=()):
    d = r.get("dm") or {}
    sh = " (shadow)" if r.get("shadow") and d else ""
    return f"• <code>{esc(r['id'])}</code> | {_DEC.get(d.get('decision'), '—')}{sh} | {esc(_out(r, queued))} | {_ago(r['ts'], now)}"


def _count(rows, pred):
    return sum(1 for r in rows if pred(r))


def overview(state, now=None, totals=None, info=None):
    """آمار کلی مدیریت پیام‌ها از رکوردهای اخیر (+ جمع از ابتدا اگر totals بدهند)."""
    rows, t = _log(state), (totals or {})
    dec = lambda x: _count(rows, lambda r: (r.get("dm") or {}).get("decision") == x)
    rej = lambda r: str(r.get("out", "")).startswith("rejected:")
    errs = sum(1 for r in rows for _, st, _w in _trace(r) if st == dm.ERROR)
    would = _count(rows, lambda r: r.get("shadow") and (r.get("dm") or {}).get("prev") == "duplicate" and r["dm"]["decision"] != dm.DUPLICATE)
    saved = _count(rows, lambda r: (r.get("dm") or {}).get("applied") and (r["dm"].get("prev") == "duplicate") and r["dm"]["decision"] != dm.DUPLICATE)
    head = f"<b>🧾 مدیریت پیام‌ها</b> (آخرین {len(rows)} پیام ثبت‌شده)"
    if info:
        head += f"\nحالت: <b>{esc(info.get('mode'))}</b>" + (f" | سیاست: {esc(info.get('policy'))}" if info.get("policy") else "")
    lines = [head,
             f"مستقل: {dec(dm.NEW)} | تکرار: {dec(dm.DUPLICATE)} | تکمیلی: {dec(dm.UPDATE)} | مشکوک: {dec(dm.REVIEW)}",
             f"ارسال‌شده: {_count(rows, lambda r: r.get('out') in ('sent', 'restored'))} | ردشده: {_count(rows, rej)} "
             f"(تکراری: {_count(rows, lambda r: r.get('out') == 'rejected:duplicate')}) | ناموفق: {_count(rows, lambda r: r.get('out') == 'failed')}",
             f"بازیابی‌شده: {_count(rows, lambda r: r.get('restored'))} | در صف بازیابی: {len(_queued(state))} | نتیجه‌ی نامشخص: {_count(rows, lambda r: r.get('out') == 'restore_unconfirmed')}",
             f"نجات‌یافته توسط مدیر (اعمال‌شده): {saved} | فقط پیشنهاد (shadow): {would}",
             f"خطای مراحل در این رکوردها: {errs}"]
    if any(k.startswith("dm_") for k in t):
        lines.append("جمع از ابتدای ثبت — مستقل: %d | تکرار: %d | تکمیلی: %d | مشکوک: %d | نجات‌یافته: %d | پیشنهاد shadow: %d" % (
            t.get("dm_new", 0), t.get("dm_duplicate", 0), t.get("dm_update", 0), t.get("dm_review", 0), t.get("dm_rescued", 0), t.get("dm_would_rescue", 0)))
    return "\n".join(lines)


def _rows_page(state, title, pred, limit, now, empty="موردی نیست."):
    rows = [r for r in reversed(_log(state)) if pred(r)][:limit]
    q = _queued(state)
    text = title + "\n" + ("\n".join(_line(r, now, q) for r in rows) if rows else empty)
    kb = []
    for r in rows:
        row = [btn(f"🔎 {r['id'].split(':', 1)[-1]}", "dmx:" + r["id"])]
        if restorable(r, q):
            row.append(btn("♻️ بازیابی", "dmr:" + r["id"]))
        kb.append(row)
    return text, kb


def updates(state, limit=SHOW, now=None):
    return _rows_page(state, "<b>🔄 خبرهای تکمیلی/اصلاحیه</b>", lambda r: (r.get("dm") or {}).get("decision") == dm.UPDATE, limit, now or time.time())


def duplicates(state, limit=SHOW, now=None):
    return _rows_page(state, "<b>♻️ تکراری‌های ردشده</b> (قابل بازیابی)", lambda r: r.get("out") in ("rejected:duplicate", "restored", "restore_unconfirmed"), limit, now or time.time())


def rejected(state, limit=SHOW, now=None):
    return _rows_page(state, "<b>🚫 پیام‌های ردشده</b>", lambda r: str(r.get("out", "")).startswith("rejected:"), limit, now or time.time())


def history(state, limit=SHOW, now=None):
    return _rows_page(state, "<b>🕘 تاریخچه‌ی پردازش</b>", lambda r: True, limit, now or time.time())


def explain(state, rec_id, mgr=None):
    """دلیل تصمیم و وضعیت هر مرحله‌ی یک پیام (HTML)."""
    r = next((x for x in _log(state) if x.get("id") == rec_id), None)
    if not r:
        return "رکورد پیدا نشد."
    d = r.get("dm") or {}
    lines = [f"<b>پیام</b> <code>{esc(r['id'])}</code>", f"نتیجه: {esc(_out(r, _queued(state)))}" + (f" ({esc(r['restore_error'])})" if r.get("restore_error") else ""), "<b>مراحل</b>"]
    for name, st, why in _trace(r):
        lines.append(f"{_ST.get(st, esc(st))} — {_STAGE.get(name, esc(name))}" + (f": {esc(why)}" if why else ""))
    if d:
        why = "، ".join(_WHY.get(x, str(x)) for x in d.get("reasons", []))
        lines += [f"\nتصمیم مدیر تکراری: <b>{_DEC.get(d.get('decision'), '—')}</b> (اطمینان {int(d.get('conf', 0) * 100)}٪) — {esc(why)}",
                  f"شباهت واژگانی: {d.get('sim')} | معنایی: {d.get('sem')} | عدد جدید: {d.get('new_nums')} | مکان جدید: {d.get('new_places')} | نشانه‌ی اصلاحیه: {d.get('markers')}",
                  f"تأیید LLM (با نظر دوم): {'بله' if d.get('confirmed') else 'خیر'} | خطا/ناتوانی AI: {'بله' if d.get('ai_trouble') else 'خیر'}",
                  "اعمال روی انتشار: " + ("بله" if d.get("applied") else "خیر (shadow)")]
    live = next((x for x in (mgr.recent(200) if mgr is not None else []) if str(x.get("src")) == r.get("src") and x.get("msg_id") == r.get("mid")), None)
    if live:
        lines.append("\n<i>متن (فقط در حافظه‌ی همین اجرا؛ در state ذخیره نمی‌شود)</i>\n" + esc(live["new_text"][:300]) +
                     (("\n— مشابه قبلی: " + esc(live["old_text"][:300])) if live.get("old_text") else ""))
    return "\n".join(lines)


def council_page(panel):
    """صفحه‌ی «شورا»: تنظیمات فعلیِ لایه‌ها، سرویس‌های AI (مدل‌های NVIDIA و ...) و آمارِ همکاری‌شان. فقط خواندنی؛ فقط عدد/برچسب."""
    import settings
    try:
        snap = panel.project_fn() or {}
    except Exception:  # noqa: BLE001
        snap = {}
    t = snap.get("totals") or {}
    mode = lambda k, dflt: (os.environ.get(k, "").strip().lower() or dflt)
    provs = snap.get("ai_providers") or []
    good = [p["name"] for p in provs if p.get("ok")]
    bad = [p["name"] for p in provs if not p.get("ok")]
    lines = ["<b>🧠 شورای ضدتکرار</b> (نظر همه‌ی لایه‌ها)",
             f"AI: <b>{esc(mode('AI_MODE', 'on'))}</b> | دروازه: <b>{esc(mode('AI_GATE', 'on'))}</b> | ماجرا: <b>{esc(settings.STORY_MODE)}</b> | "
             f"تحلیل‌گر: <b>{esc(mode('ANALYST_MODE', 'on'))}</b> | شورا: <b>{'on' if settings.COUNCIL else 'off'}</b>",
             f"معنایی: <b>{esc(mode('SEMANTIC_MODE', 'on'))}</b> | موتور واژگانی: <b>{esc(settings.DEDUPE_ENGINE)}</b> | حافظه‌ی چندروزه: <b>{esc(mode('ADMIN_BRAIN', 'off'))}</b> | "
             f"مدیر تکراری: <b>{esc(mode('DUP_MANAGER', 'shadow'))}</b>",
             f"سیاست: حداقل اهمیت {settings.MIN_IMPORTANCE} | سقف ساعتی {settings.MAX_PER_HOUR} | حذف بی‌ربط: {'بله' if settings.DROP_NOT_NEWSWORTHY else 'خیر'} | "
             f"تأیید مستقل ≥ {settings.DUP_SOLO_SIM}",
             f"سرویس‌های AI سالم ({len(good)}): " + (esc("، ".join(good)) if good else "—") + (f"\nناسالم: {esc('، '.join(bad))}" if bad else ""),
             f"تحلیل‌ها: {t.get('analyst_calls', 0)} | با سیگنال شورا: {t.get('council_hints', 0)} | حذف تأییدشده: {t.get('analyst_veto_confirmed', 0)} | "
             f"ردشده توسط نظر دوم: {t.get('analyst_veto_overruled', 0)}",
             f"تأیید مستقل (بدون نظر دوم): {t.get('council_solo_confirm', 0)} | تکراری: {t.get('duplicate', 0)} | ادامه‌ی ماجرا: {t.get('story_followup', 0)} | "
             f"بی‌ربط: {t.get('not_newsworthy', 0)} | کم‌اهمیت: {t.get('low_importance', 0)}",
             f"میز گرد ({'on' if settings.ROUNDTABLE else 'off'}، اعضا: {'همه' if not settings.ROUNDTABLE_SIZE else settings.ROUNDTABLE_SIZE}): تشکیل‌شده {t.get('table_runs', 0)} | "
             f"میانگین اعضا {round(t.get('table_members', 0) / t.get('table_runs', 1), 1) if t.get('table_runs') else 0} | بدون اکثریت قاطع (ارسال): {t.get('table_split', 0)} | "
             f"برگشت به تک‌مدل: {t.get('table_fallback', 0)}"]
    return "\n".join(lines)


def page(panel, parts):
    """(text, keyboard) برای کلیدهای dm / dm:<u|d|j|h> / dmx:<id> / dmr:<id>."""
    state, now = panel.state, panel.clock()
    kind = parts[0]
    rid = ":".join(parts[1:])
    if kind == "dmx":
        r = next((x for x in _log(state) if x.get("id") == rid), None)
        kb = [[btn("♻️ بازیابی", "dmr:" + rid)]] if r and restorable(r, _queued(state)) else []
        return explain(state, rid, getattr(panel, "dup_mgr", None)), kb + [_nav([btn("↩️ تاریخچه", "dm:h")])]
    if kind == "dmc":
        return council_page(panel), [_nav([btn("📊 مدیریت پیام‌ها", "dm")])]
    if kind == "dmr":
        ok, msg = dm.request_restore(state, rid)
        if ok and getattr(panel, "wake", None):
            panel.wake()
        return ("♻️ " if ok else "⚠️ ") + esc(msg), [_nav([btn("↩️ تکراری‌ها", "dm:d")])]
    sub = parts[1] if len(parts) > 1 else ""
    if sub in ("u", "d", "j", "h"):
        text, kb = {"u": updates, "d": duplicates, "j": rejected, "h": history}[sub](state, now=now)
        return text, kb + [_nav([btn("📊 آمار", "dm")])]
    try:
        totals = (panel.project_fn() or {}).get("totals") or {}
    except Exception:  # noqa: BLE001
        totals = {}
    mgr = getattr(panel, "dup_mgr", None)
    info = mgr.status_info() if mgr is not None else None
    kb = [[btn("♻️ تکراری‌های ردشده", "dm:d"), btn("🔄 تکمیلی‌ها", "dm:u")],
          [btn("🚫 همه‌ی ردشده‌ها", "dm:j"), btn("🕘 تاریخچه و دلایل", "dm:h")],
          [btn("🧠 شورا", "dmc")]]
    return overview(state, now, totals, info), kb + [_nav()]
