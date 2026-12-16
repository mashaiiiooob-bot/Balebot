"""RemoteLedger: ادعای اتمیک مشترک بین ران‌ها. سرور HTTP تقلیدِ قرارداد Edge Function balebot-ledger است.
بک‌اند: حافظه (همیشه) و Postgres واقعی با supabase/ledger.sql (اگر LEDGER_TEST_PG یا psycopg2+سرور محلی در دسترس باشد)."""
import asyncio, json, os, sys, tempfile, threading, time, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import outbox
from bale_client import BaleError
from state import State

KEY = "secret-key"
HEX = re.compile(r"^[0-9a-f]{16,64}$")


class MemBackend:
    """همان معنای bl_claim/bl_done/bl_release (برای اجرا بدون Postgres)."""
    def __init__(self): self.t = {}; self.lock = threading.Lock(); self.now = time.time
    def claim(self, k, ref, sent_ttl, sending_ttl):
        with self.lock:
            r = self.t.get(k); n = self.now()
            if r and not ((r["s"] == "sent" and n - r["at"] > sent_ttl) or (r["s"] == "sending" and n - r["at"] > sending_ttl)):
                return False
            self.t[k] = {"s": "sending", "ref": ref, "at": n}; return True
    def done(self, k, ref):
        with self.lock:
            r = self.t.get(k)
            if r and r["ref"] == ref and r["s"] == "sending": r.update(s="sent", at=self.now()); return True
            return False
    def release(self, k, ref):
        with self.lock:
            r = self.t.get(k)
            if r and r["ref"] == ref and r["s"] == "sending": del self.t[k]; return True
            return False


class PgBackend:
    def __init__(self, dsn):
        import psycopg2
        self.dsn, self.pg = dsn, psycopg2
        c = self._c(); c.cursor().execute("truncate bl_ledger")
    def _c(self):
        c = self.pg.connect(**self.dsn); c.autocommit = True; return c
    def _q(self, sql, *a):
        c = self._c()
        try:
            cur = c.cursor(); cur.execute(sql, a); return cur.fetchone()[0]
        finally: c.close()
    def claim(self, k, ref, st, sg): return self._q("select bl_claim(%s,%s,%s,%s)", k, ref, st, sg)
    def done(self, k, ref): return self._q("select bl_done(%s,%s)", k, ref)
    def release(self, k, ref): return self._q("select bl_release(%s,%s)", k, ref)


def serve(backend):
    st = {"fail": 0, "calls": [], "latency": 0.0, "status": 200}
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])) or b"{}")
            st["calls"].append(body.get("op"))
            if self.headers.get("x-ingest-key") != KEY: return self._r(401, "unauthorized")
            if st["latency"]: time.sleep(st["latency"])
            if st["fail"] > 0: st["fail"] -= 1; return self._r(500, "error")
            if st["status"] != 200: return self._r(st["status"], "x")
            if not isinstance(body.get("key"), str) or not HEX.match(body["key"]): return self._r(400, "bad request")
            op, k, ref = body.get("op"), body["key"], str(body.get("ref", ""))[:64]
            if op == "claim": v = backend.claim(k, ref, int(body.get("sent_ttl", 86400)), int(body.get("sending_ttl", 1800)))
            elif op == "done": v = backend.done(k, ref)
            elif op == "release": v = backend.release(k, ref)
            else: return self._r(400, "bad request")
            self._r(200, json.dumps({"data": v}))
        def _r(self, code, text):
            self.send_response(code); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(text.encode())
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/", st


def run_suite(name, backend):
    srv, url, st = serve(backend)
    K = lambda i: f"{i:020x}"

    def mk(key=KEY, **kw):
        return outbox.RemoteLedger(State(tempfile.mkdtemp() + "/s.json"), url, key, durable=False, **kw)

    async def ok(): return None
    def boom(exc):
        async def f(): raise exc
        return f

    # ۱) دو «ران» هم‌پوشان (دو state جدا، هیچ حافظه‌ی مشترکی جز سرور) روی یک محتوا: فقط یکی می‌فرستد
    sent = []
    async def sender(tag): sent.append(tag)
    async def race(ledger, tag):
        try: await outbox.send_once(ledger, K(1), tag, lambda: sender(tag)); return "sent"
        except outbox.AlreadyDelivered: return "dup"
    A, B = mk(), mk()
    async def both(): return await asyncio.gather(race(A, "runA:5"), race(B, "runB:5"))
    res = asyncio.run(both())
    assert sorted(res) == ["dup", "sent"] and len(sent) == 1, (res, sent)

    # ۲) ران B بعداً (state تازه، بدون کش محلی) هم رد می‌شود؛ A فقط ردیف را sent کرده
    assert asyncio.run(race(mk(), "runC:9")) == "dup"

    # ۳) خطای قطعی → release روی سرور → ران دیگر می‌تواند بفرستد؛ خطای نامشخص → ردیف می‌ماند
    L = mk(); e = BaleError("Bale HTTP 404 on sendMessage", delivered=False)
    try: asyncio.run(outbox.send_once(L, K(2), "x:1", boom(e))); raise SystemExit("must raise")
    except BaleError: pass
    assert asyncio.run(mk().aclaim(K(2), "other:1")) is True                       # آزاد شده بود
    L = mk(); e = BaleError("Bale network error on sendMessage: ReadTimeout", delivered=None)
    try: asyncio.run(outbox.send_once(L, K(3), "x:2", boom(e))); raise SystemExit("must raise")
    except outbox.Unconfirmed: pass
    assert asyncio.run(mk().aclaim(K(3), "other:2")) is False                      # مانع تکرار ران دیگر

    # ۴) مرگ ران بعد از ادعا و پیش از ارسال/done: ران بعدی (state جدید) نباید بفرستد
    L = mk(); assert asyncio.run(L.aclaim(K(4), "dead:1")) is True                 # «می‌میرد»
    assert asyncio.run(mk().aclaim(K(4), "next:1")) is False

    # ۵) پایداری از سرور: ادعای موفق → flush نیازی به push گیت ندارد
    pushes = []
    L = outbox.RemoteLedger(State(tempfile.mkdtemp() + "/s.json"), url, KEY, durable=True, pusher=lambda: pushes.append(1) or True)
    assert asyncio.run(L.aclaim(K(5), "f:1")) is True; asyncio.run(L.flush()); assert pushes == []

    # ۶) تنزل ملایم: سرور خراب → ادعای محلی + push گیت، ارسال متوقف نمی‌شود؛ بعد از ۳ خطا مدار-شکن (بدون معطلی)
    st["fail"] = 999
    pushes.clear()
    L = outbox.RemoteLedger(State(tempfile.mkdtemp() + "/s.json"), url, KEY, durable=True, pusher=lambda: pushes.append(1) or True)
    async def deg():
        out = []
        for i in range(6): out.append(await L.aclaim(K(60 + i), f"d:{i}")); await L.flush()
        return out
    assert asyncio.run(deg()) == [True] * 6 and len(pushes) == 6                  # هر شش پیام می‌رود، با پایداری گیت
    assert L.c["remote_down"] == 6 and L._rskip_until > time.monotonic()
    n_calls = len(st["calls"]); asyncio.run(L.aclaim(K(70), "d:9")); assert len(st["calls"]) == n_calls   # مدار-شکن باز: بدون تماس
    # محتوای ادعاشده‌ی محلی در حالت تنزل هم از تکرار در همان ران جلوگیری می‌کند
    assert asyncio.run(L.aclaim(K(60), "d:dup")) is False
    st["fail"] = 0

    # ۷) کلید غلط (۴۰۱) = «در دسترس نیست» → تنزل، نه خطا/توقف
    L = mk(key="wrong"); assert asyncio.run(L.aclaim(K(8), "w:1")) is True and L.c["remote_down"] == 1

    # ۸) تایم‌اوت سرور (ممکن است ردیف ثبت شده باشد) → تنزل؛ و بعداً release/done با همان ref بی‌خطر است
    st["latency"] = 0.5
    L = mk(timeout=(1, 0.1))
    assert asyncio.run(L.aclaim(K(9), "t:1")) is True and L.c["remote_down"] == 1
    st["latency"] = 0.0; time.sleep(0.6)
    asyncio.run(L.adone(K(9)))                                                      # بی‌خطا حتی اگر سرور ردیف را ساخته/نساخته باشد

    # ۹) ورودی نامعتبر (متن به‌جای هش) هرگز به SQL نمی‌رسد
    L = mk(); assert L._call("claim", "متن پیام فارسی", "x") is None and "claim" in st["calls"]

    # ۱۰) done: ردیف sent می‌شود و دیگر قابل release نیست
    L = mk(); assert asyncio.run(L.aclaim(K(10), "o:1")); asyncio.run(L.adone(K(10)))
    assert backend.release(K(10), "o:1") is False and asyncio.run(mk().aclaim(K(10), "z:1")) is False

    srv.shutdown()
    print(f"remote suite OK [{name}]")


run_suite("memory", MemBackend())

# Postgres واقعی (اختیاری)
try:
    dsn = json.loads(os.environ["LEDGER_TEST_PG"]) if os.environ.get("LEDGER_TEST_PG") else dict(host="127.0.0.1", dbname="t", user="postgres", password="pw")
    run_suite("postgres", PgBackend(dsn))
except ImportError:
    print("SKIP postgres (psycopg2 not installed)")
except Exception as exc:                               # noqa: BLE001
    if type(exc).__name__ in ("OperationalError",):
        print("SKIP postgres (no server)")
    else:
        raise
print("ALL OK")
