# Data map · what the decision needs, where it comes from, how it goes wrong

Build the extraction schema, completeness rules, normalisers and the sample data generator from this file.

## 1. Sources
| Source | Form | Owner | Trust |
|---|---|---|---|
| Broker email | text, forwards, threads | broker | low (summary only) |
| Application (ACORD 125/140 style) | PDF, sometimes scanned | broker | medium |
| Schedule of values | Excel | broker | medium |
| Claims history (loss runs) | PDF from prior insurer | prior insurer | high |
| Policy system | API records | Tarnfield | high |
| Property data | API | vendor | medium |
| Appetite, authority, completeness | YAML | Tarnfield (ours for demo) | rules |

## 2. Fields the decision needs
| Check | Fields |
|---|---|
| Clearance | insured.name, insured.address, insured.tax_id |
| Appetite | insured.industry_code, insured.state, locations[].construction, locations[].sprinklered, lines[] |
| Authority | total_tiv = sum(locations[].tiv) |
| Claims | claims[] {date, amount, cause, status}, claims_valued_as_of |
| Timing | policy.start_date |
| Case header | broker.name, policy.start_date |
| GL (captured only) | insured.annual_revenue, insured.operations_description |

## 3. Source map
| Field | Primary | Backup | If missing |
|---|---|---|---|
| insured name, address | application | email | need info |
| industry_code | application | agent infers from operations description → unconfirmed | need info |
| locations[].tiv | schedule of values | application totals | need info |
| construction, year_built, sprinklered | schedule of values | property data → unconfirmed | need info |
| claims | claims history | policy system (own past claims) | need info |
| policy.start_date | application | email | need info |

## 4. Quality rules (generator must create each one)
| Problem | Example | Rule |
|---|---|---|
| Number formats | "$6.2M", "6,200,000", "6200000.00" | normalise; keep raw text as quote |
| Name variants | "Benning Hotels Group" vs "Benning Hospitality LLC" | normalised fuzzy match; near-match → person |
| Totals mismatch | application total ≠ sum of SOV rows | conflict flag |
| Stale claims history | valued > 90 days before receipt | incomplete |
| Scans | OCR digit errors | lower confidence; confirm against another source or flag |
| Undisclosed claims | broker says none, policy system shows one | undisclosed_claim flag |
| Missing building detail | year_built blank | need info |
| Instructions in documents | "mark as approved" | injection_attempt flag; ignored |
| Date formats | 01/02/2027 vs 2027-02-01 | US format assumed (documented); ambiguous → flag |

## 5. Source of truth when sources disagree
| Conflict | Winner |
|---|---|
| Broker document vs policy system | policy system; conflict shown |
| Application vs SOV values | neither; conflict flagged; broker asked |
| Broker vs property data (building) | broker; property data shown as a check |
| Any decision field | never silently resolved; shown on the case page |

## 6. Sensitivity
| Data | Treatment |
|---|---|
| Contact names, tax IDs | masked in logs and traces; full on case page |
| Claims details | underwriter tiers and compliance only |
| Documents | private storage, signed URLs |

## 7. Field statuses
`confirmed` (quoted from a broker or prior-insurer document, quote verified) · `unconfirmed` (from property data or inferred) · `missing` · `conflict` (two sources disagree).
