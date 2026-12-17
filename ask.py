"""دستور /ask در پنل تلگرام: پرسش مستقیم از مدل‌ها، فقط برای TG_ADMIN_IDS.

- از همان سرویس‌های فعالِ ai.AI (کلید، مدل و آدرسِ موجود) استفاده می‌کند؛ کلید تازه‌ای لازم نیست.
- minimax / nemotron / stepfun / inkling از API انویدیا؛ mistral از API خود Mistral و اگر فعال نبود از انویدیا.
- وضعیت سرویس‌های خبر (قفل ۴۲۹، آمار، نوبت) تغییر نمی‌کند؛ فقط سهمیه‌ی روزانه و سقف مشترک NVIDIA شمرده می‌شود.
- متن پرسش و پاسخ ذخیره یا لاگ نمی‌شود.
"""
import asyncio
import concurrent.futures
import html
import os
import re
import time

import ai

NAMES = ("minimax", "nemotron", "mistral", "stepfun", "inkling", "groq", "gemini")
USAGE = "فرمت: <code>/ask &lt;مدل&gt; سؤال</code>\nمدل‌ها: " + "، ".join(NAMES + ("all",))
MAX_TOKENS = 1500
TIMEOUT = 60
CHUNK = 3500
# استخر جدا تا پرسش‌های کند، نخ‌های ارسال خبر را اشغال نکنند
_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=len(NAMES), thread_name_prefix="ask")


def admin_ids():
    raw = os.environ.get("TG_ADMIN_IDS", "").replace(";", ",").split(",")
    return {int(x) for x in raw if x.strip().isdigit()}


def parse(text):
    """«/ask model سؤال» → (model, question) یا None."""
    parts = (text or "").split(None, 2)
    if len(parts) < 3:
        return None
    name, question = parts[1].lower(), parts[2].strip()
    if (name not in NAMES and name != "all") or not question:
        return None
    return name, question


def _match(name, providers):
    """سرویسِ فعالِ مربوط به این نام، یا None."""
    if name in ("groq", "gemini", "mistral"):
        for p in providers:
            if p.name == name:
                return p
        if name != "mistral":
            return None
    words = {"stepfun": ("stepfun", "step-"), "mistral": ("mistral-", "mixtral")}.get(name, (name,))
    found = []
    for p in providers:
        if getattr(p, "family", None) != "nvidia":
            continue
        model = (p.model or "").lower()
        if name == "nemotron" and model.startswith("mistralai/"):
            continue
        if any(w in model for w in words):
            found.append(p)
    rank = lambda p: next((i for i, w in enumerate(p.prefer) if w in p.model.lower()), len(p.prefer))
    return min(found, key=rank) if found else None


def _reserve(p, state):
    """سهمیه را (در نخ اصلی) بررسی و ثبت می‌کند. خروجی: متن خطا یا None."""
    if time.monotonic() < p._blocked_until:
        return "موقتاً محدود شده (429)؛ کمی بعد دوباره تلاش کن"
    budget = getattr(p, "budget", None)
    if budget is not None and not budget.ok():
        return "سقف دقیقه‌ای NVIDIA پر است"
    cap = getattr(p, "rpm_cap", None)
    if cap and p.used() >= cap:                       # AI_RPM_<NAME>: دستیار گروه هم از همان پنجره‌ی مشترکِ فیلتر خبر مصرف می‌کند
        return "سقف دقیقه‌ای این سرویس پر است"
    pool = getattr(p, "pool", None)
    if pool is not None:
        ai.keypool.bind(state)
        if pool.current(p.scope, p.cap) is None:
            return "سهمیه‌ی روزانه تمام شده"
    rec = state.data.setdefault("ai", {})
    if rec.get("day") == time.strftime("%Y-%m-%d", time.gmtime()):
        if pool is None and rec.get(p.name, 0) >= p.limit:
            return "سهمیه‌ی روزانه تمام شده"
        rec[p.name] = rec.get(p.name, 0) + 1
        state.dirty = True
    if budget is not None:
        budget.stamp()
    if hasattr(p, "_note_call"):
        p._note_call()
    return None


def _call(p, question, timeout=TIMEOUT):
    """درخواست متن آزاد به API همان سرویس. خروجی: (ok, متن)."""
    if p.name == "gemini":
        body = {"contents": [{"role": "user", "parts": [{"text": question}]}],
                "generationConfig": {"maxOutputTokens": MAX_TOKENS}}
    else:
        body = {"model": p.model, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": question}]}
        if "gpt-oss" in (p.model or ""):
            body["reasoning_effort"] = "low"

    def send():
        if p.name == "gemini":
            backend, model = p.route()
            if backend == "gl":
                status, data = ai._post(f"{ai.GL}/models/{model}:generateContent", body, {"x-goog-api-key": p.key}, timeout=timeout)
            else:
                status, data = ai._post(f"{ai.VX}/{model}:generateContent?key={p.key}", body, timeout=timeout)
        else:
            base, token = p.auth()
            status, data = ai._post(f"{base}/chat/completions", body, {"Authorization": f"Bearer {token}"}, timeout=timeout)
        p._data = data
        return status, data

    status, data = p.rotate(send)
    if status == 429 and hasattr(p, "_block_after_429"):      # سرویس سقف را اعلام کرد: قفلِ کوتاه برای همه‌ی مسیرها (خبر، گروه، /ask)؛ قبلاً فقط خطا برمی‌گشت
        try:
            p._note(data)
            p._block_after_429()
        except Exception:                                     # noqa: BLE001
            pass
    if status != 200:
        return False, f"خطای API ({'شبکه/مهلت' if not status else 'HTTP %d' % status})"
    try:
        if p.name == "gemini":
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
        else:                                   # reasoning_content عمداً نشان داده نمی‌شود
            text = data["choices"][0]["message"].get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError):
        return False, "پاسخ نامعتبر از API"
    text = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S).strip()
    return (True, text) if text else (False, "پاسخ خالی")


def messages(name, model, ok, text):
    """پیام(های) HTML؛ پاسخ بلند چند تکه می‌شود."""
    head = f"<b>{'🤖' if ok else '⚠️'} {name}</b>" + (f" <code>{html.escape(model, quote=False)}</code>" if model else "")
    chunks, cur = [], ""
    for line in text.splitlines(True):
        for i in range(0, len(line), 500):
            piece = html.escape(line[i:i + 500], quote=False)
            if cur and len(cur) + len(piece) > CHUNK:
                chunks.append(cur)
                cur = ""
            cur += piece
    chunks.append(cur)
    return [f"{head}\n{c}" for c in chunks]


async def run(text, aic, state, send):
    """send(html) تابع async ارسال به همان گفت‌وگوی ادمین است."""
    parsed = parse(text)
    if not parsed:
        await send(USAGE)
        return
    choice, question = parsed
    providers = list(aic.providers) if aic else []
    jobs, off = [], []
    for name in (NAMES if choice == "all" else (choice,)):
        p = _match(name, providers)
        if p is None:
            off.append(name)
        else:
            jobs.append((name, p))
    if off:
        await send("⏸ مدل غیرفعال: " + "، ".join(off))
    if not jobs:
        return
    await send("⏳ در حال پرسیدن از: " + "، ".join(n for n, _ in jobs))
    loop = asyncio.get_running_loop()

    async def one(name, p):
        try:
            err = _reserve(p, state)
            ok, answer = (False, err) if err else await loop.run_in_executor(_POOL, _call, p, question)
        except Exception as exc:                      # noqa: BLE001  خطای یک مدل بقیه را متوقف نمی‌کند
            ok, answer = False, type(exc).__name__
        for m in messages(name, p.model, ok, answer):
            try:
                await send(m)
            except Exception:                         # noqa: BLE001
                return

    await asyncio.gather(*(one(n, p) for n, p in jobs))
