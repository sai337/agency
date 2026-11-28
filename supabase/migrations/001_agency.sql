-- Agency store (tables prefixed agency_ so they can share a project with other apps): stories, events (handoffs + heartbeats), evals, signals, lessons.
-- Writes: service role only (watchers in Actions, Claude shifts through the Supabase connector).
-- Reads: only the signed-in GitHub user sai337 (the live dashboard). Nothing is public.

create table if not exists agency_stories (
  id text primary key,
  repo text not null,
  status text not null,
  stage text,
  owner text,
  doc jsonb not null,
  updated_at timestamptz not null default now()
);

create table if not exists agency_events (
  id bigserial primary key,
  ts timestamptz not null default now(),
  type text not null,              -- story-created | handoff | progress | rework | escalate | heartbeat | release | lesson
  story_id text,
  repo text,
  from_agent text,
  to_agent text,
  stage text,
  message text,
  data jsonb default '{}'::jsonb
);
create index if not exists agency_events_ts on agency_events (ts desc);

create table if not exists agency_evals (
  id bigserial primary key,
  ts timestamptz not null default now(),
  story_id text not null,
  repo text,
  agent text not null default 'judge',
  attempt int not null default 1,
  score numeric not null,
  decision text not null,          -- pass | fail
  threshold numeric,
  failed_must_pass jsonb default '[]'::jsonb,
  weakest jsonb default '[]'::jsonb
);

create table if not exists agency_signals (
  key text primary key,            -- sha256(source|item) prefix: the 5-minute watchers never duplicate
  ts timestamptz not null default now(),
  source text not null,
  kind text not null,              -- new-model | engine-release | cloud-infra | watcher-error
  title text not null,
  url text,
  for_repo text,
  data jsonb default '{}'::jsonb,
  status text not null default 'new'   -- new | triaged | story | ignored
);

create table if not exists agency_lessons (
  id bigserial primary key,
  ts timestamptz not null default now(),
  agent text not null,
  story_id text,
  lesson text not null
);

-- Row level security: on everywhere; one read policy per table for the owner's GitHub login.
do $$
declare t text;
begin
  foreach t in array array['agency_stories','agency_events','agency_evals','agency_signals','agency_lessons'] loop
    execute format('alter table %I enable row level security', t);
    execute format('drop policy if exists owner_read on %I', t);
    execute format($p$create policy owner_read on %I for select to authenticated
                     using ((auth.jwt() -> 'user_metadata' ->> 'user_name') = 'sai337')$p$, t);
  end loop;
end $$;

-- Live updates for the dashboard.
do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    begin alter publication supabase_realtime add table agency_events, agency_stories, agency_evals, agency_signals; exception when duplicate_object then null; end;
  end if;
end $$;
