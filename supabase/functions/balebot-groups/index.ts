// Edge Function حافظه‌ی گروه. Verify JWT خاموش؛ Secret به نام GROUPS_KEY = همان SUPABASE_INGEST_KEY
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);

function ok(r: { data: any; error: any }) {
  if (r.error) throw r.error;
  return r.data;
}

const ops: Record<string, (p: any) => Promise<unknown>> = {
  groups: async () => ok(await db.from("bg_groups").select("chat_id")),
  enable: async (p) => ok(await db.from("bg_groups").upsert({ chat_id: p.chat_id, title: p.title })),
  // حذف گروه = حذف همه‌ی حافظه و کارهایش (cascade)
  disable: async (p) => ok(await db.from("bg_groups").delete().eq("chat_id", p.chat_id)),
  add_msg: async (p) => ok(await db.from("bg_messages").upsert(
    { chat_id: p.chat_id, message_id: p.message_id, sender: p.sender, body: p.body, at: p.at,
      user_id: p.user_id ?? null, reply_to: p.reply_to ?? null },
    { onConflict: "chat_id,message_id" })),
  context: async (p) => {
    const recent = ok(await db.from("bg_messages").select("sender,body,at,user_id").eq("chat_id", p.chat_id).order("id", { ascending: false }).limit(200));
    // پیام‌های همین کاربر و جواب‌هایی که ربات به او داده (user_id جواب ربات = مخاطب)
    const mine = ok(await db.from("bg_messages").select("sender,body,at,user_id").eq("chat_id", p.chat_id).eq("user_id", p.user_id ?? 0)
      .order("id", { ascending: false }).limit(120));
    // رشته‌ی ریپلای: از پیام فعلی به عقب
    const thread: unknown[] = [];
    let next = p.reply_to;
    for (let i = 0; next && i < 12; i++) {
      const row: any = ok(await db.from("bg_messages").select("sender,body,at,reply_to,user_id").eq("chat_id", p.chat_id).eq("message_id", next).maybeSingle());
      if (!row) break;
      thread.unshift(row);
      next = row.reply_to;
    }
    const summaries = ok(await db.from("bg_summaries").select("body,created_at").eq("chat_id", p.chat_id).order("created_at", { ascending: false }).limit(500));
    const terms = (p.terms ?? []).map((t: string) => t.replace(/[^\p{L}\p{N}\u200c]/gu, "")).filter((t: string) => t.length > 2).slice(0, 6);
    let found: unknown[] = [];
    if (terms.length) {
      found = ok(await db.from("bg_messages").select("sender,body,at,user_id").eq("chat_id", p.chat_id)
        .or(terms.map((t: string) => `body.ilike.%${t}%`).join(",")).order("id", { ascending: false }).limit(30));
    }
    return { recent: recent.reverse(), mine: mine.reverse(), thread, summaries: summaries.reverse(), found: found.reverse() };
  },
  unsummarized: async (p) => {
    const g = ok(await db.from("bg_groups").select("summarized_to").eq("chat_id", p.chat_id).maybeSingle());
    if (!g) return [];
    return ok(await db.from("bg_messages").select("id,sender,body,at").eq("chat_id", p.chat_id).gt("id", g.summarized_to).order("id").limit(150));
  },
  add_summary: async (p) => {
    ok(await db.from("bg_summaries").insert({ chat_id: p.chat_id, body: p.body }));
    return ok(await db.from("bg_groups").update({ summarized_to: p.upto }).eq("chat_id", p.chat_id));
  },
  summaries: async (p) => ok(await db.from("bg_summaries").select("id,body,created_at").eq("chat_id", p.chat_id).order("created_at").limit(500)),
  merge_summaries: async (p) => {
    // اول خلاصه‌ی ادغام‌شده ثبت می‌شود، بعد قدیمی‌ها حذف؛ خطا = چیزی گم نمی‌شود
    ok(await db.from("bg_summaries").insert({ chat_id: p.chat_id, body: p.body, created_at: p.created_at }));
    return ok(await db.from("bg_summaries").delete().eq("chat_id", p.chat_id).in("id", p.ids));
  },
  add_task: async (p) => ok(await db.from("bg_tasks").insert(
    { chat_id: p.chat_id, user_id: p.user_id, reply_to: p.reply_to, task: p.task, due_at: p.due_at }).select("id").single()),
  list_tasks: async (p) => ok(await db.from("bg_tasks").select("id,task,due_at,user_id").eq("chat_id", p.chat_id).eq("status", "pending").order("due_at").limit(30)),
  cancel_task: async (p) => {
    let q = db.from("bg_tasks").update({ status: "cancelled" }).eq("id", p.id).eq("chat_id", p.chat_id).eq("status", "pending");
    if (!p.is_admin) q = q.eq("user_id", p.user_id);
    return ok(await q.select("id")).length;
  },
  claim_due: async () => {
    const now = new Date().toISOString();
    const stale = new Date(Date.now() - 600_000).toISOString();
    // اجرای قطع‌شده بعد از ۱۰ دقیقه دوباره در صف قرار می‌گیرد
    ok(await db.from("bg_tasks").update({ status: "pending" }).eq("status", "running").lt("updated_at", stale));
    const due = ok(await db.from("bg_tasks").select("id").eq("status", "pending").lte("due_at", now).order("due_at").limit(3));
    if (!due.length) return [];
    return ok(await db.from("bg_tasks").update({ status: "running", updated_at: now })
      .in("id", due.map((d: any) => d.id)).eq("status", "pending").select("*"));
  },
  finish_task: async (p) => {
    if (p.ok) return ok(await db.from("bg_tasks").update({ status: "done" }).eq("id", p.id));
    const attempts = p.attempts + 1;
    return ok(await db.from("bg_tasks").update({
      attempts, status: attempts >= 8 ? "failed" : "pending",
      due_at: new Date(Date.now() + attempts * 900_000).toISOString(),
    }).eq("id", p.id));
  },
};

// مقایسه‌ی ثابت‌زمان کلید (هش SHA-256 هر دو طرف، سپس XOR) تا طول/محتوای کلید از زمان پاسخ لو نرود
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
  const key = Deno.env.get("GROUPS_KEY");
  const got = req.headers.get("x-ingest-key");
  if (!key || !got || !(await sameKey(got, key))) return new Response("unauthorized", { status: 401 });
  if (req.method !== "POST") return new Response("method not allowed", { status: 405 });
  let p: any;
  try {
    p = await req.json();
  } catch {
    return new Response("bad request", { status: 400 });
  }
  if (!p || typeof p !== "object" || typeof p.op !== "string" || !Object.hasOwn(ops, p.op)) {
    return new Response("bad op", { status: 400 });
  }
  try {
    return Response.json({ data: (await ops[p.op](p)) ?? null });
  } catch (e) {
    // فقط کد/نوع خطا لاگ می‌شود، نه متن کامل (ممکن است داده‌ی پیام‌ها را داشته باشد)؛ به کلاینت پیام عمومی می‌رسد
    console.error("groups op failed:", p.op, (e as any)?.code ?? (e as Error)?.name ?? "unknown");
    return new Response("error", { status: 500 });
  }
});
