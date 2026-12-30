"""A scripted stand-in for the model, for testing the pipeline only. It says nothing about model quality."""
import json
import re

from app.llm import gateway

LABELS = {"Insured": "insured.name", "Address": "insured.address", "Broker": "broker.name",
          "Industry code": "insured.industry_code", "State": "insured.state", "Lines": "lines",
          "Policy start date": "policy.start_date", "Total insured value": "total_tiv",
          "Annual revenue": "insured.annual_revenue", "Operations": "insured.operations_description",
          "Valued as of": "claims.valued_as_of"}
COLUMNS = {"TIV": "tiv", "Construction": "construction", "Year built": "year_built", "Sprinklered": "sprinklered",
           "Address": "address"}


def extract(text: str) -> list[dict]:
    items, page, claim = [], 1, 0

    def add(field, value, quote):
        items.append({"field": field, "value": value.strip(), "page": page, "quote": quote.strip()})

    for line in text.splitlines():
        if m := re.match(r"\[page (\d+)\]", line):
            page = int(m[1])
        elif line.startswith("Location="):
            row = dict(part.split("=", 1) for part in line.split(" | "))
            for column, key in COLUMNS.items():
                if row[column]:
                    add(f"locations[{int(row['Location']) - 1}].{key}", row[column], line)
        elif m := re.match(r"(\d{4}): claim (\$[\d,]+)", line):
            add(f"claims[{claim}].year", m[1], line)
            add(f"claims[{claim}].amount", m[2], line)
            claim += 1
        elif line.startswith("No claims"):
            add("claims.none_declared", "true", line)
        elif (m := re.match(r"([A-Z][A-Za-z ]+?): (.+)", line)) and m[1] in LABELS:
            add(LABELS[m[1]], m[2], line)
    return items


def plan(view: dict) -> dict:
    done = [s["tool"] for s in view["steps_so_far"] if not s["error"]]
    if "lookup_policy_system" not in done:
        return {"tool": "lookup_policy_system", "reason": "check our own records"}
    rule_ids = list(view["rules"])[:2]
    reasons = [{"text": "See the rule results", "rules": rule_ids, "evidence": list(view["fields"])[:1]}]
    return {"tool": "write_case", "reason": "enough to prepare",
            "input": {"action": view["rule_floor"], "summary": "Prepared by the test script.", "reasons": reasons}}


def call(prompt_id: str, inputs: str, schema):
    if prompt_id == "extract_v1":
        data = {"items": extract(inputs.split(">", 1)[1].rsplit("</document>", 1)[0])}
    else:
        data = plan(json.loads(inputs))
    return gateway.Result(schema.model_validate(data), "scripted", prompt_id, 0, 0, 0.0)
