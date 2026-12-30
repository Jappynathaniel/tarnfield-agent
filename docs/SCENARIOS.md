# Scenarios and operating rules added from scenario review (30 Dec 2026)

| Rule | Value |
|---|---|
| Working day | Mon–Fri, 09:00–18:00 local; client holidays list in config |
| Same-day cutoff | Submissions received after 15:00 are due by 12:00 next working day; before 15:00 due by 18:00 same day |
| Model outage | Agent run fails twice -> case goes to needs_review with "agent unavailable"; queue banner; case is workable by hand |
| No user at required tier | Case shown at risk; never assignable below its tier |
| Partial broker reply | Rerun completeness; still-missing items -> new need-info draft |
| Contradicting reply | Conflict stays flagged; both values and sources shown |
| Override tracking | Override rate shown on metrics; reason required |
| Unknown file type | Stored, marked unreadable, listed in need-info draft |

Assessor-proofing: API refuses agent decisions and sends; showcase cases pre-run at deploy; cost caps; uploads by test accounts only.
