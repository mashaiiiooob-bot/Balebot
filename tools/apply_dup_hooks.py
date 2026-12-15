#!/usr/bin/env python3
"""اتصال Duplicate Manager به poll.py، state.py، tg_panel.py و workflow (فقط افزودن خطوط علامت‌دار؛ هیچ خطی بازنویسی نمی‌شود).

    python tools/apply_dup_hooks.py [--check|--revert|--repair] [مسیر پوشه‌ی مخزن]

کدهای خروج: 0 = موفق و تأییدشده | 1 = خطا (لنگر پیدا نشد/ماژول‌ها نیستند/تأیید پس از نوشتن شکست خورد؛ فایل‌ها به حالت اول برگشتند)
            | 2 = نصب ناقص/نیمه‌کاره یا دستکاری‌شده تشخیص داده شد (بدون --repair چیزی نوشته نمی‌شود).

ایمنی:
- هر فایل در یکی از سه وضعیت است: absent (هوکی نیست) | complete (دقیقاً همان خروجیِ نصاب) | partial (هر چیز دیگر: ناقص، دستکاری‌شده، لنگر گم‌شده).
  complete یعنی «متن فعلی == نصاب(متن بدون خطوط علامت‌دار)» — یعنی یک خط کم/زیاد/جابه‌جا هم partial حساب می‌شود.
- موفقیت فقط بعد از «نوشتن، خواندن دوباره و تأیید همه‌ی فایل‌ها + compile پایتون» اعلام می‌شود؛ وگرنه همه‌ی فایل‌ها به نسخه‌ی اول برمی‌گردند.
- نوشتن اتمی (فایل موقت + replace)، پایان‌خط LF/CRLF و بایت‌های فایل حفظ می‌شود. اجرای دوباره بی‌اثر است.
- --revert فقط خطوط علامت‌دار «# [dup_manager]» را برمی‌دارد (روی نصب ناقص هم کار می‌کند) و دوباره اجرا بی‌اثر است.
- --repair = برگرداندن کامل + نصب دوباره، به‌صورت یک عملیات اتمی.
"""
import ast
import os
import re
import shutil
import sys
from pathlib import Path

TAG = "# [dup_manager]"
REVIEW = ('reason = DUPMGR.review(reason, sig, text, state, key, msg, analysed=analysed, sem_top=SEM["top"], '
          'sem_hi=SEM["cal"].thresholds()[1], recent=RECENT, stats=STATS, trace=_dm)')

# بلوک افزوده‌شده‌ی poll.py (قبل از «async def run():»): ثبت دلیل SKIPPED + بازیابی از پنل. (تورفتگی نسبی، متن)
_BLOCK = [
    (0, "def _dm_env():"),
    (4, '"""وضعیت مراحل هوش مصنوعی برای ثبت دلیل SKIPPED (فقط خواندن)."""'),
    (4, 'emb = SEM.get("emb")'),
    (4, 'on = AIC is not None and AIC.mode != "off"'),
    (4, 'return {"sem_on": SEM["mode"] != "off" and emb is not None and bool(getattr(emb, "provider", None)),'),
    (12, '"analyst_on": bool(ANALYST["on"]), "ai_on": on, "gate_on": on and AIC.gate != "off"}'),
    (0, ""),
    (0, ""),
    (0, "async def dm_restore_tick(client, bale, state, entities, tmpdir, scrub):"),
    (4, '"""بازیابی «تکراریِ ردشده» (درخواست از پنل): پیام از خود تلگرام دوباره خوانده می‌شود (متن در state نیست) و فقط یک بار به بله می‌رود."""'),
    (4, 'if not state.data.get("dm_restore") or state.data.get("paused") or time.monotonic() < OUTAGE["until"]:'),
    (8, "return"),
    (4, "ents = {key_for(e)[:12]: e for e in entities}"),
    (0, ""),
    (4, "async def fetch(src, mid):"),
    (8, "e = ents.get(src)"),
    (8, "if e is None:"),
    (12, "return None"),
    (8, "m = await client.get_messages(e, ids=mid)"),
    (8, "return (e, m) if m else None"),
    (0, ""),
    (4, "async def send(src, pair):"),
    (8, "e, m = pair"),
    (8, 'own = [getattr(e, "username", None)] + [getattr(u, "username", None) for u in (getattr(e, "usernames", None) or [])]'),
    (8, "text_only = any(settings.confuse(u) in settings.get_text_only() for u in own if u)"),
    (8, 'text = clean_message(m.message or "", getattr(m, "entities", None), [getattr(e, "title", None), getattr(e, "username", None), *scrub], settings.BLOCKLIST)'),
    (8, "if not text.strip():"),
    (12, 'raise LookupError("empty after cleaning")'),
    (8, "await forward(bale, m, text, tmpdir, text_only)   # استثنا = ارسال نشده/نامعلوم؛ فقط بازگشت عادی یعنی موفق"),
    (8, "state.add_seen(signature(text), time.time())"),
    (8, "SENT_TS.append(time.time())"),
    (0, ""),
    (4, "try:"),
    (8, "n = await DUPMGR.process_restores(state, fetch, send)"),
    (8, "if n:"),
    (12, 'STATS["dm_restored"] = STATS.get("dm_restored", 0) + n'),
    (12, 'log.info("Restored %d message(s) wrongly rejected as duplicate", n)'),
    (4, "except Exception as exc:  # noqa: BLE001  بازیابی هرگز مسیر اصلی را مختل نمی‌کند"),
    (8, 'log.warning("Restore failed: %s", type(exc).__name__)'),
    (0, ""),
    (0, ""),
]

# (regex لنگر [تطبیق کامل خط]، قبل/بعد، [(تورفتگی نسبی، متن)]) — تورفتگی نسبت به خط لنگر
POLL = [
    (r"import admin_brain\s*", "after", [(0, "import dup_manager")]),
    (r"BRAIN = admin_brain\.from_env\(\)\s*(#.*)?", "after", [(0, "DUPMGR = dup_manager.from_env()")]),
    (r"async def run\(\):\s*", "before", _BLOCK),
    (r"\s*reason, sig = \(\"too_old\", None\) if too_old else classify\(raw, text, state\)\s*", "before", [(0, "_dm = DUPMGR.begin(key, msg, STATS)")]),
    (r"\s*reason, sig = \(\"too_old\", None\) if too_old else classify\(raw, text, state\)\s*", "after", [(0, '_dm.step("classify", reason)')]),
    (r"\s*reason, decided = await apply_semantic\(reason, sig, text, state\)\s*", "after",
     [(0, '_dm.step("semantic", reason, env=_dm_env(), decided=decided)')]),
    (r"\s*reason, analysed = await apply_analyst_and_gate\(text, sig, state, olds, prior=reason\)\s*", "after",
     [(0, '_dm.step("analyst_gate", reason, env=_dm_env(), analysed=analysed)')]),
    (r"\s*reason = await apply_ai\(reason, sig, text, state\)\s*", "after", [(0, '_dm.step("ai", reason, env=_dm_env())')]),
    (r"\s*reason = await apply_gate\(text, state\)\s*", "after", [(0, '_dm.step("gate", reason, env=_dm_env())')]),
    (r"\s*if reason is None and settings\.STORY_MODE != \"off\" and GATE_IMP\[\"v\"\] is None and STORY_META\[\"n\"\] >= settings\.STORY_UNCHECKED_MIN:\s*", "before",
     [(0, 'if reason in (None, "duplicate"):'), (4, REVIEW), (4, '_dm.step("dupmgr", reason)')]),
    (r"\s*reason = rate_limit_reason\(GATE_IMP\[\"v\"\], time\.time\(\)\)\s*", "after", [(0, '_dm.step("ratecap", reason)')]),
    (r"\s*STATS\[reason\] \+= 1\s*", "after", [(0, "_dm.finish(state, reason)")]),
    (r"\s*STATS\[\"sent\"\] \+= 1\s*", "after", [(0, "_dm.finish(state, None)")]),
    (r"\s*STATS\[\"failed\"\] \+= 1\s*", "after", [(0, '_dm.finish(state, "failed")')]),
    (r"\s*panel\.on_collect = SINK\.channel_and_posts\s*(#.*)?", "after", [(0, "panel.dup_mgr = DUPMGR")]),
    (r"\s*totals = snapshot_metrics\(state\)\s*", "before", [(0, "await dm_restore_tick(client, bale, state, entities, tmpdir, scrub)")]),
    (r"\s*BASE_STATUS\[\"brain\"\] = BRAIN\.status_info\(\)\s*", "after_outdent", [(0, 'BASE_STATUS["dupmgr"] = DUPMGR.status_info()')]),
]
STATE = [
    (r"from pathlib import Path\s*", "after", [(0, "import dup_manager")]),
    (r"\s*\"paused\": False, \"tgstats\": \[\], \"panel_offset\": 0, \"panel_last\": \{\}, \"ai\": \{\}, \"defer_q\": \[\]\}\s*", "before", [(0, '"dm_log": [], "dm_restore": [],')]),
    (r"\s*self\.data\[\"defer_q\"\] = loaded\.get\(\"defer_q\", \[\]\)\s*", "after", [(0, "dup_manager.load_into(self.data, loaded)")]),
]
PANEL = [
    (r"import tg_stats\s*", "after", [(0, "import dup_panel")]),
    (r"\s*kind = parts\[0\]\s*", "after", [(0, "if kind in dup_panel.KINDS:"), (4, "return dup_panel.page(self, parts)")]),
    (r"\s*return text, kb\s*", "before", [(0, 'kb.insert(len(kb) - 1, [btn("🧾 مدیریت پیام‌ها", "dm")])')]),
]
WORKFLOW = [
    (r"\s*PROFANITY_MIN_LEVEL: \$\{\{ vars\.PROFANITY_MIN_LEVEL \}\}\s*", "after",
     [(0, "DUP_MANAGER: ${{ vars.DUP_MANAGER }}"), (0, "DUP_POLICY: ${{ vars.DUP_POLICY }}")]),
]
FILES = {"poll.py": POLL, "state.py": STATE, "tg_panel.py": PANEL, ".github/workflows/poll.yml": WORKFLOW}
MODULES = ("dup_manager.py", "dup_panel.py")   # فایل‌هایی که هوک‌ها import می‌کنند؛ نبودنشان = راه‌اندازی خراب


class HookError(Exception):
    pass


def ind(line):
    return re.match(r"[ \t]*", line).group(0)


def plan(lines, table, name):
    edits = {}
    for pat, where, new in table:
        hits = [i for i, ln in enumerate(lines) if re.fullmatch(pat, ln.rstrip("\r\n"))]
        if len(hits) != 1:
            raise HookError(f"{name}: لنگر «{pat}» {len(hits)} بار پیدا شد (باید یک بار باشد)")
        i = hits[0]
        base = ind(lines[i])
        if where == "after_outdent":  # خط داخل «if BRAIN.enabled:» است؛ خط جدید در سطح خود if قرار می‌گیرد
            if i == 0 or not re.fullmatch(r"\s*if BRAIN\.enabled:\s*", lines[i - 1].rstrip("\r\n")):
                raise HookError(f"{name}: ساختار بلوک status تغییر کرده است")
            base, where = ind(lines[i - 1]), "after"
        edits.setdefault(i, {"before": [], "after": []})[where].append((base, new))
    return edits


def _emit(base, new, nl):
    return [(f"{base}{' ' * r}{t} {TAG}{nl}" if t else f"{base}{TAG}{nl}") for r, t in new]


def render(lines, edits, nl):
    out = []
    for i, ln in enumerate(lines):
        e = edits.get(i)
        if e:
            for base, new in e["before"]:
                out += _emit(base, new, nl)
        out.append(ln if ln.endswith(("\n", "\r")) else ln + nl)
        if e:
            for base, new in e["after"]:
                out += _emit(base, new, nl)
    return "".join(out)


def strip(text):
    """متن بدون خطوط علامت‌دار (= حالت قبل از نصب)."""
    return "".join(ln for ln in text.splitlines(keepends=True) if TAG not in ln)


def install_text(clean, table, name):
    nl = "\r\n" if "\r\n" in clean else "\n"
    lines = clean.splitlines(keepends=True)
    return render(lines, plan(lines, table, name), nl)


def classify(text, table, name):
    """(وضعیت، متن بدون هوک، متن مورد انتظار پس از نصب یا None، پیام خطا). وضعیت: absent | complete | partial."""
    clean = strip(text)
    try:
        expected = install_text(clean, table, name)
    except HookError as exc:
        return ("partial" if clean != text else "broken"), clean, None, str(exc)
    if clean == text:
        return "absent", clean, expected, ""
    return ("complete" if expected == text else "partial"), clean, expected, ""


def scope_errors(text, name="poll.py"):
    """هر استفاده از «_dm» باید داخل تابعی باشد که خودش (یا تابع بیرونی‌اش) _dm را تعریف/پارامتر دارد؛ وگرنه در زمان اجرا NameError می‌شود
    (مثلاً وقتی بخشی از process_source به تابع دیگری منتقل شده باشد) و ارسالِ موفق «شکست» حساب می‌شود."""
    errs = []

    def defines(fn):
        a = fn.args
        names = {x.arg for x in a.args + a.kwonlyargs + a.posonlyargs} | {x.arg for x in (a.vararg, a.kwarg) if x}
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and n.id == "_dm" and isinstance(n.ctx, ast.Store):
                names.add("_dm")
        return "_dm" in names

    def visit(node, ok, where):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(ch, ok or defines(ch), ch.name)
            else:
                if isinstance(ch, ast.Name) and ch.id == "_dm" and isinstance(ch.ctx, ast.Load) and not ok:
                    errs.append(f"{name}:{ch.lineno} «_dm» در تابع «{where}» تعریف نشده")
                visit(ch, ok, where)

    visit(ast.parse(text), False, "<module>")
    return errs


def _verify_text(name, text, table):
    if name.endswith(".py"):
        compile(text, name, "exec")
    if name == "poll.py" and scope_errors(text, name):
        raise HookError("؛ ".join(scope_errors(text, name)[:3]) + " — ساختار poll.py با لنگرها سازگار نیست")
    st, _, _, err = classify(text, table, name)
    if st != "complete":
        raise HookError(f"{name}: تأیید ناموفق ({st}) {err}")


def _atomic_write(path, text):
    tmp = path.with_name(path.name + ".dm_tmp")
    tmp.write_bytes(text.encode("utf-8"))
    shutil.copymode(path, tmp)
    os.replace(tmp, path)


def _write_all(root, targets, originals):
    done = []
    try:
        for name, new in targets.items():
            _atomic_write(root / name, new)
            done.append(name)
    except Exception:
        for name in done:                                   # برگرداندن همه به نسخه‌ی اول
            _atomic_write(root / name, originals[name])
        raise
    finally:
        for name in targets:
            tmp = (root / name).with_name(Path(name).name + ".dm_tmp")
            if tmp.exists():
                tmp.unlink()


def main(argv):
    flags = [a for a in argv if a.startswith("--")]
    root = Path(next((a for a in argv if not a.startswith("--")), "."))
    try:
        originals = {n: (root / n).read_bytes().decode("utf-8") for n in FILES}
    except (OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: خواندن فایل‌ها ممکن نشد: {type(exc).__name__}: {exc}")
        return 1
    info = {n: classify(originals[n], FILES[n], n) for n in FILES}
    states = {n: v[0] for n, v in info.items()}

    if "--revert" in flags:
        todo = {n: info[n][1] for n in FILES if states[n] != "absent"}
        if not todo:
            print("nothing to revert (هیچ هوکی نصب نیست)")
            return 0
        try:
            for n, t in todo.items():
                if n.endswith(".py"):
                    compile(t, n, "exec")
            _write_all(root, todo, originals)
            left = [n for n in todo if TAG in (root / n).read_bytes().decode("utf-8")]
            if left:
                raise HookError("خط علامت‌دار باقی ماند: " + ", ".join(left))
        except Exception as exc:  # noqa: BLE001
            _write_all(root, originals, originals)
            print(f"ERROR: بازگردانی ناموفق؛ فایل‌ها به حالت قبل برگشتند ({type(exc).__name__}: {exc})")
            return 1
        print("hooks removed from:", ", ".join(todo))
        return 0

    if "--check" in flags or "--status" in flags:
        for n in FILES:
            print(f"{n}: {states[n]}" + (f"  [{info[n][3]}]" if info[n][3] else ""))
        if "broken" in states.values():
            return 1
        if len(set(states.values())) == 1 and next(iter(states.values())) in ("absent", "complete"):
            return 0
        print("نصب ناقص/نیمه‌کاره: با --repair (یا --revert) درست کنید.")
        return 2

    missing = [m for m in MODULES if not (root / m).exists()]
    if missing:
        print("ERROR: ماژول‌های لازم نیستند (اول پچ را اعمال کنید):", ", ".join(missing))
        return 1
    if "broken" in states.values():
        for n, v in info.items():
            if v[0] == "broken":
                print(f"ERROR: {v[3]}. هیچ فایلی تغییر نکرد.")
        return 1
    if set(states.values()) == {"complete"}:
        print("already applied (verified)")
        return 0
    if (set(states.values()) != {"absent"}) and "--repair" not in flags:
        print("ERROR: نصب ناقص/نیمه‌کاره یا دستکاری‌شده است:", ", ".join(f"{n}={s}" for n, s in states.items()),
              "— هیچ فایلی تغییر نکرد. برای اصلاح: --repair (یا --revert).")
        return 2
    targets = {}
    try:
        for n in FILES:
            clean = info[n][1]
            targets[n] = install_text(clean, FILES[n], n)
            if strip(targets[n]) != clean:
                raise HookError(f"{n}: بررسی رفت‌وبرگشت (نصب→برگرداندن) ناموفق")
            _verify_text(n, targets[n], FILES[n])
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}. هیچ فایلی تغییر نکرد.")
        return 1
    changed = {n: t for n, t in targets.items() if t != originals[n]}
    try:
        _write_all(root, changed, originals)
        for n in FILES:                                     # تأیید نهایی از روی دیسک
            _verify_text(n, (root / n).read_bytes().decode("utf-8"), FILES[n])
    except Exception as exc:  # noqa: BLE001
        _write_all(root, {n: originals[n] for n in FILES if (root / n).read_bytes().decode("utf-8") != originals[n]}, originals)
        print(f"ERROR: نصب تأیید نشد و همه‌چیز به حالت اول برگشت ({type(exc).__name__}: {exc})")
        return 1
    print("applied and verified:", ", ".join(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
