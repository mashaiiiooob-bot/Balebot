-- دفتر تحویل مشترک (outbox.py → RemoteLedger). در SQL Editor اجرا شود؛ دسترسی فقط با service_role (از داخل Edge Function balebot-ledger).
-- فقط هش نمکی محتوا ذخیره می‌شود؛ متن پیام هرگز.
create table if not exists public.bl_ledger (
  key   text primary key,                       -- هش نمکی محتوا (hex)
  state text not null check (state in ('sending', 'sent')),
  ref   text not null default '',               -- «منبع:شناسه‌ی پیام» فقط برای عیب‌یابی
  at    timestamptz not null default now()
);
create index if not exists bl_ledger_at on public.bl_ledger (at);
alter table public.bl_ledger enable row level security;   -- بدون policy: anon/authenticated هیچ دسترسی‌ای ندارند

-- ادعای اتمیک. true = تو صاحب ارسال هستی؛ false = قبلاً کسی ادعا کرده/فرستاده.
-- ردیف منقضی (sent: p_sent_ttl ثانیه، sending: p_sending_ttl ثانیه) قابل تصاحب است:
--   sending کوتاه‌تر است تا ردیفِ جامانده از آزادسازیِ ناموفق خودبه‌خود باز شود، ولی هنوز آن‌قدر بلند که ریستارتِ ران
--   (چند دقیقه) نتواند پیامِ وسط‌ارسال را دوباره بفرستد.
create or replace function public.bl_claim(p_key text, p_ref text, p_sent_ttl int default 86400, p_sending_ttl int default 1800)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare n int;
begin
  insert into public.bl_ledger as l (key, state, ref, at)
  values (p_key, 'sending', coalesce(p_ref, ''), now())
  on conflict (key) do update
    set state = 'sending', ref = excluded.ref, at = now()
    where (l.state = 'sent'    and l.at < now() - make_interval(secs => p_sent_ttl))
       or (l.state = 'sending' and l.at < now() - make_interval(secs => p_sending_ttl));
  get diagnostics n = row_count;
  if random() < 0.01 then                       -- پاک‌سازی تنبل؛ بدون نیاز به pg_cron
    delete from public.bl_ledger where at < now() - make_interval(secs => greatest(p_sent_ttl, 86400) * 3);
  end if;
  return n > 0;
end $$;

-- «ارسال شد». فقط صاحب ادعا (ref یکسان) می‌تواند؛ بی‌اثر بودنش خطا نیست.
create or replace function public.bl_done(p_key text, p_ref text)
returns boolean
language sql
security definer
set search_path = public
as $$
  with u as (update public.bl_ledger set state = 'sent', at = now()
             where key = p_key and ref = coalesce(p_ref, '') and state = 'sending' returning 1)
  select exists (select 1 from u);
$$;

-- آزادسازی: فقط وقتی «قطعاً نرسید». فقط صاحب ادعا، فقط ردیف sending.
create or replace function public.bl_release(p_key text, p_ref text)
returns boolean
language sql
security definer
set search_path = public
as $$
  with d as (delete from public.bl_ledger
             where key = p_key and ref = coalesce(p_ref, '') and state = 'sending' returning 1)
  select exists (select 1 from d);
$$;

revoke all on function public.bl_claim(text, text, int, int) from public, anon, authenticated;
revoke all on function public.bl_done(text, text) from public, anon, authenticated;
revoke all on function public.bl_release(text, text) from public, anon, authenticated;
grant execute on function public.bl_claim(text, text, int, int) to service_role;
grant execute on function public.bl_done(text, text) to service_role;
grant execute on function public.bl_release(text, text) to service_role;
