-- حافظه‌ی گروه‌ها. در SQL Editor اجرا شود. دسترسی فقط با service_role (از داخل Edge Function).
create table if not exists public.bg_groups (chat_id bigint primary key, title text, created_at timestamptz default now(), summarized_to bigint not null default 0);
create table if not exists public.bg_messages (
  id bigserial primary key,
  chat_id bigint not null references public.bg_groups on delete cascade,
  message_id bigint not null, sender text, body text not null, at timestamptz not null,
  unique (chat_id, message_id));
alter table public.bg_messages add column if not exists user_id bigint;
alter table public.bg_messages add column if not exists reply_to bigint;
create index if not exists bg_messages_user on public.bg_messages (chat_id, user_id, id);
create index if not exists bg_messages_chat on public.bg_messages (chat_id, id);
create table if not exists public.bg_summaries (
  id bigserial primary key,
  chat_id bigint not null references public.bg_groups on delete cascade,
  body text not null, created_at timestamptz default now());
create table if not exists public.bg_tasks (
  id bigserial primary key,
  chat_id bigint not null references public.bg_groups on delete cascade,
  user_id bigint not null, reply_to bigint, task text not null,
  due_at timestamptz not null, status text not null default 'pending',
  attempts int not null default 0, updated_at timestamptz default now());
create index if not exists bg_tasks_due on public.bg_tasks (status, due_at);
alter table public.bg_groups enable row level security;
alter table public.bg_messages enable row level security;
alter table public.bg_summaries enable row level security;
alter table public.bg_tasks enable row level security;
