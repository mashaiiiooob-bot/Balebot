// Edge Function دفتر تحویل مشترک. Verify JWT خاموش؛ Secret به نام LEDGER_KEY = همان LEDGER_KEY در GitHub.
// فقط سه عملیات: claim | done | release (منطق در توابع SQL اتمیک supabase/ledger.sql است؛ این‌جا فقط احراز هویت و اعتبارسنجی ورودی).
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);

const KEY_RE = /^[0-9a-f]{16,64}$/;            // هش hex؛ هر چیز دیگر (متن پیام!) رد می‌شود
const clampInt = (v: unknown, lo: number, hi: number, d: number) => {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, Math.trunc(n))) : d;
};

async function rpc(fn: string, args: Record<string, unknown>): Promise<boolean> {
  const r = await db.rpc(fn, args);
  if (r.error) throw r.error;
  return r.data === true;
}

const ops: Record<string, (p: any) => Promise<boolean>> = {
  claim: (p) => rpc("bl_claim", {
    p_key: p.key, p_ref: String(p.ref ?? "").slice(0, 64),
    p_sent_ttl: clampInt(p.sent_ttl, 60, 7 * 86400, 86400),
    p_sending_ttl: clampInt(p.sending_ttl, 60, 86400, 1800),
  }),
  done: (p) => rpc("bl_done", { p_key: p.key, p_ref: String(p.ref ?? "").slice(0, 64) }),
  release: (p) => rpc("bl_release", { p_key: p.key, p_ref: String(p.ref ?? "").slice(0, 64) }),
};

// مقایسه‌ی ثابت‌زمان کلید (هش SHA-256 هر دو طرف، سپس XOR)
const enc = new TextEncoder();
async function sameKey(a: string, b: string): Promise<boolean> {
  const [x, y] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(a)),
    crypto.subtle.digest("SHA-256", enc.encode(b)),
  ]);
  const xa = new Uint8Array(x), ya = new Uint8Array(y);
  let diff = 0;
  for (let i = 0; i < xa.length; i++) diff |= xa[i] ^ ya[i];
  return diff === 0;
}

Deno.serve(async (req) => {
  const key = Deno.env.get("LEDGER_KEY");
  const got = req.headers.get("x-ingest-key");
  if (!key || !got || !(await sameKey(got, key))) return new Response("unauthorized", { status: 401 });
  if (req.method !== "POST") return new Response("method not allowed", { status: 405 });
  let p: any;
  try {
    p = await req.json();
  } catch {
    return new Response("bad request", { status: 400 });
  }
  if (!p || typeof p !== "object" || typeof p.op !== "string" || !Object.hasOwn(ops, p.op) ||
      typeof p.key !== "string" || !KEY_RE.test(p.key)) {
    return new Response("bad request", { status: 400 });
  }
  try {
    return Response.json({ data: await ops[p.op](p) });
  } catch (e) {
    console.error("ledger op failed:", p.op, (e as any)?.code ?? (e as Error)?.name ?? "unknown");
    return new Response("error", { status: 500 });
  }
});
