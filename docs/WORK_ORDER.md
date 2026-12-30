# WO-2026-TARN-001 · Submission preparation agent for Tarnfield

Type: Product (client engagement) · Size: M · Frozen: 30 Dec 2026 · Due: Sat 2 Jan 2027, 21:45 IST

## L1 · Problem and customer
Tarnfield's first response to a broker takes three working days on average. Brokers send the same business to several insurers, so slow responses lose business. Assistants and underwriters spend the time reading attachments, checking appetite and chasing brokers for missing claims history and building details.

Users: assistants (intake, broker emails), underwriters at three authority tiers (decisions), compliance and internal audit (records).

## L2 · The bet
If an agent prepares every submission (reads, checks, researches, drafts) and people only decide and approve, then **every complete submission gets an approved first response the same day**, with a record auditors accept.

Outcomes mapped to the client's needs:

| Client need | Outcome | Metric | Target |
|---|---|---|---|
| Faster first response (the scenario) | Complete submissions answered the same day | M1: share of complete submissions with an approved first response before `due_at`; p95 time from receipt to "prepared" | 100% of demo cases prepared before due; p95 ≤ 3 min |
| Agents prepare each submission | Prepared cases are right | M2: correct route (need info / decline / moving to quote / refer at correct tier) on the locked set | ≥ 90%, 95% CI low end above the rules-only baseline |
| | Facts are right | M3: required-field extraction accuracy | ≥ 95% |
| | Gaps found on day 0 | M4: recall of missing items and conflicts (claims history, building details, value conflicts, undisclosed claims) | 100% on showcase cases, ≥ 90% on locked set |
| Used daily alongside the policy system | Underwriter decides from one page; hand-off works | M5: case page shows broker, start date, appetite, value vs authority, claims history with sources; policy records created after decisions | 5/5 items on every case; 100% records created (with retries) |
| A person makes every decision | No AI decisions or sends | M6: agent decisions or sends possible through any route | 0 (API tests prove refusal) |
| A record for audit | Any decision can be replayed | M7: decided cases with inputs, sources, rule and model versions, recommendation, decider, reason and verified hash chain | 100% |

Guardrails: zero unsupported claims in recommendations (citation check); cost ≤ $0.10 per submission; injection attempts flagged 100% on the red-team set.
- Baseline: rules-only triage (keyword match on email + checklist, no model). Scored on the dev set.
- Kill bar: if the agent can't beat the rules-only baseline on M2, ship the rules-only triage plus extraction and say so.

## L3 · Scope and design
In:
- Intake of email + PDFs, Excel, scans
- Extraction with source quotes, completeness, clearance, appetite, authority tier, sanctions
- Investigation via a stand-in policy system, property data and guidelines
- Case page, recommendation with evidence, first-response drafts (four types)
- Human decision (quote/decline/refer) by tier, assistant approval of broker messages
- Hand-off: create a record in the policy system stand-in
- Audit record per case, export, tamper-evident
- Three views: assistant, underwriter, compliance

Out: pricing, binding, broker portal, real email sending (outbox shown in the app), general-liability underwriting rules (always referred), mobile.

Who does what:
| Step | Code | Model | Person |
|---|---|---|---|
| Ingest, hash, clock | ✓ | | |
| Text, OCR, spreadsheets | ✓ | | |
| Field extraction | checks quotes | ✓ | |
| Clearance | exact match | near-match scoring | resolves conflicts |
| Completeness, appetite, tier, sanctions | ✓ | | |
| Investigation | tools | ✓ chooses calls | |
| Case summary and recommendation | citation check, rule override | ✓ | |
| Broker drafts | | ✓ | assistant approves |
| Decision | enforces tier | | underwriter |
| Hand-off | ✓ | | |
| Audit | ✓ | | |

## L4 · Data and risk
All data is synthetic, created by us. Risks: invented facts (citation check), hidden instructions in documents (no deciding or sending tools; flagged), wrong tier (code), lost or edited records (same-transaction append-only log with hash chain), cost overrun (caps).

## L5 · Test and budget
Golden set: 8 showcase cases + ~42 generated variants = 50. Locked test split: 15 cases, hashed, run once on Saturday. Unit tests on recorded model responses. Model: Claude Haiku (pinned) at runtime. Budget per submission ≤ $0.10.

## L6 · Plan and verdict
| When | Done |
|---|---|
| Wed night | Work order, rules, schema, plan |
| Thu | Sample data, stand-ins, skeleton deployed, intake + extraction slice |
| Fri | Rules, investigation, recommendation, drafts, three views, audit |
| Sat AM | Evals, locked run, red team, README |
| Sat PM | Code freeze 13:00, video by 17:00, submit by 19:00 |

Verdict: _to fill after the locked run._
