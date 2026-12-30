# Tarnfield submission preparation

Agents prepare each commercial insurance submission; a person makes every decision to quote, decline or refer,
and approves every message to a broker. Built for a fictional client (Tarnfield Commercial Insurance).

## How it works
```
broker email (.eml) + PDF/Excel/scans -> thread and duplicate check -> read (OCR if scanned)
  -> spreadsheets parsed by code, model extracts the rest, code checks every quote
  -> clearance -> appetite / completeness / authority rules (code)
  -> operations agent investigates and writes the case (model chooses tools, code enforces limits)
  -> underwriter decides -> assistant approves the reply -> record created in the policy system
```
| Client need | Where |
|---|---|
| Submissions prepared for an underwriter's decision | `backend/app/agent/`, Case screen |
| Used every day, beside the policy system | Queue, Case, Outbox screens; `app/systems.py`, `stubs/` |
| A person makes every decision | `app/decide.py`, `app/state.py`: the agent has no tool to decide or send |
| Record of information, recommendation, who and why | `app/audit.py`, hash-chained append-only log, PDF export |

**No RAG, on purpose.** Each case is a handful of documents that fit in the model's context, and the appetite,
completeness and authority rules are short versioned files applied by code. Search over guideline text is one
agent tool; a vector store would add a failure point without adding accuracy at this size.

Controls: a value whose quote is not in the document is rejected; the agent cannot recommend anything less
cautious than the rules allow; instructions hidden in documents are flagged; step and cost limits; if the model
is unavailable the case goes to a person.

## Status (31 Dec 2026)
**Automated tests (45)** cover the state machine, audit log, all 8 showcase cases, roles and authority limits,
reply and hand-off. They script the model, so they do not measure model quality.

**Trial on a real small model** (Qwen 2.5 3B, local, 2 CPU cores, 6-46 minutes per case), against the eight inbox
emails. This is a development stand-in, not the live model.

| Case | Expected first step | Got |
|---|---|---|
| Orrin | ask for claims history | match; then approve, reply, decide, respond, record: all passed |
| Pike warehouses | ask for missing items | match * |
| Delmar (scan) | decline | match |
| Benning | ask | match * |
| Lakefront | refer, flag hidden instruction | match * |
| Tolland | refer, flag undisclosed claim | claim flagged; recommended "unsure" instead of refer |
| Kessler | quote | match |
| Ridgeway | refer to CUO | routed to CUO; recommended "unsure" instead of refer |

\* not re-run after the last round of fixes.

The trial found and led to fixes for: a summary overstating insured value tenfold, a prior claim missed because of
a trailing period in the name, a total read as one building's value, and a model repeating a failed step.

Not done: a run on Claude Haiku 5.5, accuracy evals and locked set, deployment.

## Run it
Needs Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22, Postgres, `tesseract-ocr`, `poppler-utils`.
```
cp .env.example .env            # set DATABASE_URL, MODEL_PROVIDER and the key
(cd web && npm ci && npm run build)
(cd stubs && uv run --project ../backend uvicorn app:app --port 8100) &
cd backend && uv sync && uv run python ../data/generate.py && uv run python -m app.seed --if-empty
uv run uvicorn app.main:app     # http://localhost:8000
```
Tests: `cd backend && TEST_DATABASE_URL=postgresql://.../tarnfield_test uv run pytest` (that database is wiped).

## Deploy
`render.yaml` builds one Docker service (app, screens, worker, stand-in systems). Database: Supabase Postgres,
using the **session pooler** connection string. Set `ANTHROPIC_API_KEY`, `DATABASE_URL` and `DEMO_PASSWORD` in
Render; never in the repository.

## Test accounts
`assistant@demo`, `uw@demo` (up to $10M), `senior@demo` (up to $50M), `cuo@demo`, `compliance@demo`.
The password is the `DEMO_PASSWORD` setting.

## Assumptions (not confirmed by the client)
Records kept 7 years; one data region, pinned model versions, no retention or training by the provider;
property underwritten in full, general liability captured and referred; first broker with a submission holds it;
about 150 submissions a week; broker replies arrive in the same thread (matched on In-Reply-To
and the sender's domain); the appetite guide
is ours (`rules/appetite.yaml`); working day Mon-Fri 09:00-18:00, received before 15:00 is due that day.
Client answers in full: `docs/client-answers.md`.

## Choices and limits
- Demo sign-in with fixed accounts instead of a real identity provider.
- Broker messages are templates, so they cannot invent terms or a price. "Send" records approval; no email goes out.
- Email is delivered to the app as `.eml` files (`POST /mail`, "Deliver an email" on the queue screen), a stand-in
  for a mailbox connection (Microsoft Graph or IMAP in a real rollout).
- Documents are stored in the database. Stand-in systems keep records in memory.
- The audit chain detects edits inside the log; detecting removal of the newest rows needs the latest hash kept
  elsewhere. Personal data is not yet masked in logs, and the 7-year retention is not yet enforced.
