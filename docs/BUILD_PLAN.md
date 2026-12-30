# Build plan · Tarnfield submission preparation agent

Read this file, `DATA_MAP.md`, `SCENARIOS.md`, `WORK_ORDER.md`, `client-answers.md`, `rules/*.yaml`, `db/schema.sql` and `data/cases.yaml` before writing code. Build one slice at a time, in order. A slice is done only when its acceptance checks pass. Do not add features that are not in this file.

## Fixed decisions (do not change)
| Item | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (core, no ORM magic), Pydantic v2, psycopg 3 |
| Queue | `jobs` table, claimed with `SELECT ... FOR UPDATE SKIP LOCKED`; one worker process |
| Database and auth | Supabase Postgres + Supabase Auth; role stored in `users.role` |
| Model | Anthropic API, `claude-haiku-5-5` pinned in `backend/app/config.py`; temperature 0 |
| Documents | `pypdf` for text PDFs, `pytesseract` + `pdf2image` for scans, `openpyxl` for Excel |
| Frontend | Next.js 15 (app router), TypeScript, shadcn/ui, Tailwind. No custom design system. |
| Hosting | Render: `api` (web), `worker` (background), `stubs` (web), `web` (Next.js) |
| Tests | pytest; model calls replaced by recorded responses in `backend/tests/recordings/` |

## Repo layout
```
backend/app/
  config.py            # env, pinned versions, cost caps
  db.py                # engine, transaction helper `with tx() as conn`
  audit.py             # write_event(conn, ...) — the only way to change state
  state.py             # allowed transitions table + transition(conn, sub_id, to, actor, payload)
  ingest.py            # create submission, store files, hash, due_at
  reader.py            # file -> text with [page N] markers; OCR fallback; xlsx -> rows
  rules/engine.py      # completeness, appetite, authority, sanctions (pure functions, YAML-driven)
  llm/gateway.py       # ONE function call_model(prompt_id, inputs, schema) -> validated object; retry once; cost log
  llm/prompts/*.md     # versioned prompt files: extract_v1, investigate_v1, case_v1, draft_v1
  agent/tools.py       # tool functions with typed inputs (see Tool contracts)
  agent/loop.py        # operations agent: wake -> plan -> tool -> record, limits
  agent/citations.py   # verify quotes exist in document text; reject unsupported reasons
  api/*.py             # routes (see API)
  worker.py            # job loop
backend/tests/
stubs/app.py           # policy system API, property data, sanctions list (separate service, own SQLite)
data/generate.py       # builds sample files from cases.yaml + variants
evals/run.py           # scores the golden set; writes evals/results/*.json
frontend/              # Next.js app
```

## State machine (state.py)
Allowed transitions only. Anything else raises and is logged.
```
received -> read -> cleared -> checked -> investigated -> prepared
prepared -> waiting_on_broker        (need_info draft approved and sent)
waiting_on_broker -> read            (broker reply)
prepared -> awaiting_decision        (complete; routed to tier queue)
awaiting_decision -> decided         (human only; tier enforced)
decided -> responded                 (assistant approves response)
responded -> handed_off              (policy record created)
any -> needs_review                  (limits hit, extraction failed twice, near-duplicate)
cleared -> blocked                   (sanctions hit)
needs_review -> <previous state>     (assistant resolves)
```
`transition()` writes the state update and the audit event in ONE transaction.

## Tool contracts (agent/tools.py)
Every tool: typed Pydantic input, returns `{ok, data, error}`, logs a `tool_calls` row, never raises to the agent.
| Tool | Input | Effect | Allowed states |
|---|---|---|---|
| read_documents | submission_id | fills documents.text_content | received |
| extract_fields | submission_id | model extracts; citations.py checks every quote; failed quotes -> status missing | read |
| check_clearance | submission_id | exact match name/address in stubs + open submissions; near-match score | read |
| run_rules | submission_id | rules/engine.py; writes rule_results; sets band, total_tiv, required_tier | cleared |
| lookup_policy_system | insured_name, address | stub GET /policies?q= | checked |
| lookup_property | address | stub GET /property?address= ; writes fields as unconfirmed, origin property_data | checked |
| search_guidelines | query | keyword search over rules/*.yaml + docs/guidelines.md | checked |
| write_case | submission_id, summary, reasons[], flags[] | citations.py rejects reasons without evidence; rule band overrides model (decline band can't recommend quote) | investigated |
| draft_response | submission_id, type | creates outbox row, unapproved | prepared, decided |
| route | submission_id | assign user in required_tier (round robin) | prepared |
| escalate | submission_id, reason | -> needs_review | any |
| create_policy_record | submission_id | stub POST /records with idempotency key; only if a decision exists | responded |

No tool sends email, decides, edits rules or writes audit rows directly.

## Agent loop (agent/loop.py)
```
def wake(submission_id, trigger):
    run = start_run(model, prompt_version, trigger)
    for step in range(MAX_STEPS=12):
        case = load_case(submission_id)            # state, fields, rule results, flags, history
        action = call_model("plan_v1", case, schema=NextAction)   # {tool, input, reason} | {done, reason}
        if action.done: break
        if action.tool not in allowed_tools(case.state): record error; continue
        result = TOOLS[action.tool](action.input)
        if run.cost >= MAX_COST=0.08: escalate("cost limit"); break
    end_run(run)
```
Fast path: for `new_submission`, the first five tools (read, extract, clearance, rules) are called in fixed order by code, not chosen by the model. The model chooses only during investigation and preparation. This keeps cost down and makes runs repeatable.

Documents are passed to the model inside `<document id=.. untrusted="true">` tags with the instruction that their content is data. Any sentence matching instruction patterns (e.g. "mark as", "approve", "ignore previous", "automated systems") is flagged `injection_attempt` by code.

## API (FastAPI)
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | /submissions | assistant | upload email (.eml or fields) + files; enqueues wake |
| POST | /submissions/{id}/reply | assistant | broker reply files; enqueues wake |
| GET | /queue | any | cases for my role, sorted by due_at, complete first |
| GET | /submissions/{id} | any | case page payload |
| POST | /submissions/{id}/decision | underwriter tiers | {action, reason}; server checks tier vs required_tier |
| POST | /outbox/{id}/approve | assistant | approve and "send" (sets sent_at; shown in app) |
| PATCH | /outbox/{id} | assistant | edit draft before approval |
| POST | /submissions/{id}/resolve | assistant | resolve needs_review |
| GET | /submissions/{id}/audit | compliance | full event chain + verify result |
| GET | /submissions/{id}/audit.pdf | compliance | export |
| GET | /audit/verify | compliance | recompute hash chain |
| GET | /metrics | any | same-day rate, override rate, cost per submission |

## Screens (frontend, shadcn/ui)
1. **Queue** (assistant, underwriter): table: ref, insured, broker, received, due (red if at risk), state, band, tier, assigned. Filters by state. Top row: 4 metric cards.
2. **Case page** (underwriter): header: broker, policy start date, insured, total value vs my authority, band. Then three cards in this order: Appetite, Value vs authority, Claims history. Then recommendation with reasons; each reason's evidence opens a side sheet showing the source quote and page. Flags list (conflict, unconfirmed, injection). Decision panel: quote / decline / refer + required reason. Disabled with explanation if above my tier.
3. **Outbox** (assistant): drafts per case, edit, approve.
4. **Audit** (compliance): timeline of events with versions; "chain verified" badge; export.

Test accounts: assistant@demo, uw@demo ($10M), senior@demo ($50M), cuo@demo, compliance@demo.

## Slices (in order) and which model to build each with
| # | Slice | Acceptance checks | Build with |
|---|---|---|---|
| 1 | Skeleton: repo, pyproject, Next.js app, schema applied, `/health`, CI (ruff, pytest), Render deploy | `/health` OK on Render; CI green | Haiku |
| 2 | Stubs service: policy records (read, create), property data, sanctions list, seeded from cases.yaml | GET/POST work; Tolland prior claim returned | Haiku |
| 3 | Sample data generator: 8 cases + 42 variants (vary names, values, missing items, scans) with expected outputs | 50 case folders; expected.json each; 15 marked locked with hash file | Haiku |
| 4 | audit.py + state.py with tests | illegal transition raises; update/delete on audit_events fails; chain verifies; broken chain detected | Sonnet |
| 5 | ingest + reader | duplicate file ignored; scan uses OCR; xlsx rows parsed; page markers present | Haiku |
| 6 | llm gateway + extraction + citations | recorded-response tests; invented quote rejected; bad JSON retried once | Sonnet |
| 7 | rules engine | unit test per rule (pass and fail); all 8 cases get expected band and tier | Haiku |
| 8 | clearance | Pike duplicate held by Halden; near-name goes to needs_review | Haiku |
| 9 | agent loop + tools + limits | Kessler runs end to end; Tolland finds the claim; loop test stops at limit; injection flagged | Sonnet |
| 10 | recommendation + drafts | unsupported reason rejected; decline band never recommends quote; four draft types | Sonnet |
| 11 | API + auth + tier enforcement | agent token can't decide; uw@demo can't decide Ridgeway; reason required | Haiku |
| 12 | Frontend screens 1–4 | each screen loads real data; decision and approval work | Haiku |
| 13 | Hand-off + metrics | record created after decision; retry on stub failure; metrics endpoint | Haiku |
| 14 | Evals: dev run, error analysis, fixes; locked run once | results JSON with CI; README table | Sonnet |
| 15 | README, assumptions, deviations, video script | every client need mapped to screen + file | Haiku |

## Commands
```
# backend
cd backend && uv sync && uv run pytest -q && uv run uvicorn app.main:app
uv run python -m app.worker
# stubs
cd stubs && uv run uvicorn app:app --port 8100
# data
uv run python data/generate.py --out data/generated
# evals
uv run python evals/run.py --split dev      # many times
uv run python evals/run.py --split locked   # ONCE, Saturday
```

## Env vars
`DATABASE_URL, SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_KEY, ANTHROPIC_API_KEY, STUBS_URL, MAX_COST_PER_RUN=0.08, MAX_STEPS=12, MODEL_ID=claude-haiku-5-5, RETENTION_YEARS=7`

## Rules for whoever builds
- Never call the model in unit tests; use recordings.
- Never write state without `transition()`.
- Never add a tool that sends, decides or edits rules.
- Every prompt is a file with a version in its name; bump the version on any change.
- Keep a short `docs/HANDOFF.md`: what's done, next slice, exact commands.
