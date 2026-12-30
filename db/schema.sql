-- Tarnfield submission preparation · Postgres schema (Supabase)
-- Rule: every state change writes an audit_events row in the SAME transaction.

create extension if not exists pgcrypto;

create type case_state as enum (
  'received','read','cleared','checked','investigated','prepared',
  'waiting_on_broker','awaiting_decision','decided','responded','handed_off',
  'needs_review','blocked'
);
create type user_role as enum ('assistant','underwriter','senior_underwriter','cuo','compliance');
create type decision_action as enum ('quote','decline','refer');
create type response_type as enum ('need_info','decline','moving_to_quote','referred','clearance_notice');

create table users (
  id uuid primary key default gen_random_uuid(),
  email text unique not null,
  name text not null,
  role user_role not null
);

create table brokers (
  id uuid primary key default gen_random_uuid(),
  name text unique not null,
  email text not null
);

create table submissions (
  id uuid primary key default gen_random_uuid(),
  ref text unique not null,                 -- e.g. TCI-2026-0001
  broker_id uuid references brokers(id),
  thread_id text not null,                  -- email thread, for broker replies
  subject text not null,
  received_at timestamptz not null default now(),
  due_at timestamptz not null,              -- end of the working day received
  state case_state not null default 'received',
  insured_name text,
  policy_start_date date,
  total_tiv numeric,
  required_tier user_role,
  assigned_to uuid references users(id),
  appetite_band text,                       -- accept | refer | decline
  created_at timestamptz not null default now()
);

create table documents (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  filename text not null,
  kind text,                                -- application | schedule_of_values | claims_history | email | other
  mime text not null,
  sha256 text not null,
  storage_path text not null,
  text_content text,                        -- extracted text with [page N] markers
  readable boolean not null default true,
  ocr_used boolean not null default false,
  uploaded_at timestamptz not null default now(),
  unique (submission_id, sha256)
);

create table extracted_fields (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  field_path text not null,                 -- e.g. locations[0].tiv
  value jsonb,
  status text not null,                     -- confirmed | unconfirmed | missing | conflict
  source_document_id uuid references documents(id),
  source_page int,
  source_quote text,                        -- must appear verbatim in the document text
  origin text not null,                     -- broker_document | policy_system | property_data
  agent_run_id uuid,
  created_at timestamptz not null default now()
);

create table agent_runs (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  trigger text not null,                    -- new_submission | broker_reply | decision | timer | retry
  model text not null,
  prompt_version text not null,
  started_at timestamptz not null default now(),
  ended_at timestamptz,
  steps int not null default 0,
  cost_usd numeric not null default 0,
  outcome text                              -- completed | waiting_on_person | limit_hit | error
);

create table tool_calls (
  id uuid primary key default gen_random_uuid(),
  agent_run_id uuid not null references agent_runs(id),
  seq int not null,
  tool text not null,
  input jsonb not null,
  output jsonb,
  error text,
  reason text,                              -- why the agent called it
  at timestamptz not null default now()
);

create table rule_results (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  rule_set text not null,                   -- appetite | authority | completeness | sanctions | clearance
  rule_version text not null,
  rule_id text not null,
  passed boolean not null,
  band text,                                -- accept | refer | decline (appetite)
  detail jsonb not null,
  at timestamptz not null default now()
);

create table recommendations (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  agent_run_id uuid references agent_runs(id),
  action text not null,                     -- need_info | decline | quote | refer | unsure
  summary text not null,
  reasons jsonb not null,                   -- [{text, evidence_ids:[...], rule_ids:[...]}]
  flags jsonb not null default '[]',        -- conflicts, injection attempts, unconfirmed values
  created_at timestamptz not null default now()
);

create table decisions (
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  recommendation_id uuid references recommendations(id),
  decided_by uuid not null references users(id),
  decided_role user_role not null,
  action decision_action not null,
  reason text not null check (length(trim(reason)) > 0),
  overrode_recommendation boolean not null,
  decided_at timestamptz not null default now()
);

create table outbox (                       -- broker messages; nothing leaves without approval
  id uuid primary key default gen_random_uuid(),
  submission_id uuid not null references submissions(id),
  type response_type not null,
  subject text not null,
  body text not null,
  drafted_by_run uuid references agent_runs(id),
  approved_by uuid references users(id),
  approved_at timestamptz,
  sent_at timestamptz,
  idempotency_key text unique not null
);

create table jobs (                         -- Postgres queue, claimed with FOR UPDATE SKIP LOCKED
  id bigserial primary key,
  submission_id uuid references submissions(id),
  kind text not null,
  payload jsonb not null default '{}',
  run_after timestamptz not null default now(),
  attempts int not null default 0,
  locked_at timestamptz,
  done_at timestamptz,
  last_error text
);

create table audit_events (
  id bigserial primary key,
  submission_id uuid references submissions(id),
  at timestamptz not null default now(),
  actor_type text not null,                 -- agent | user | system
  actor_id text not null,
  event text not null,                      -- state_changed | field_extracted | rule_evaluated | tool_called | recommended | decided | draft_created | draft_approved | sent | handed_off
  from_state case_state,
  to_state case_state,
  payload jsonb not null,
  versions jsonb not null default '{}',     -- {model, prompt, appetite, authority, completeness}
  prev_hash text,
  hash text not null
);

-- Hash chain: hash = sha256(prev_hash || canonical row content)
create or replace function audit_chain() returns trigger as $$
declare last text;
begin
  select hash into last from audit_events order by id desc limit 1;
  new.prev_hash := coalesce(last, 'genesis');
  new.hash := encode(digest(new.prev_hash || new.submission_id::text || new.at::text ||
              new.actor_type || new.actor_id || new.event ||
              coalesce(new.from_state::text,'') || coalesce(new.to_state::text,'') ||
              new.payload::text || new.versions::text, 'sha256'), 'hex');
  return new;
end $$ language plpgsql;
create trigger audit_chain_t before insert on audit_events for each row execute function audit_chain();

-- Append-only: block edits and deletes
create or replace function audit_immutable() returns trigger as $$
begin raise exception 'audit_events is append-only'; end $$ language plpgsql;
create trigger audit_no_update before update or delete on audit_events for each row execute function audit_immutable();

create index on submissions(state, due_at);
create index on audit_events(submission_id, id);
create index on jobs(run_after) where done_at is null;
