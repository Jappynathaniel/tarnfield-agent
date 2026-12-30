"""Builds one folder per case from data/cases.yaml: email, application PDF, schedule of values
(Excel), claims-history PDF, and expected.json (the answer the eval scores against).

Scenario variants (entries with `base`) are the base case with their own overrides applied.
Scanned documents are not generated yet (slice 5, OCR); the Delmar 'scan' is a text PDF for now.
Run: uv run --with pyyaml --with openpyxl --with reportlab python data/generate.py --out data/generated
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

import yaml
from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

HERE = Path(__file__).parent


def resolve(cases: list[dict]) -> list[dict]:
    by_id = {c["id"]: c for c in cases if "base" not in c}
    out = []
    for c in cases:
        if "base" in c:
            merged = copy.deepcopy(by_id[c["base"]])
            merged.update({k: v for k, v in c.items() if k != "base"})
            merged["id"] = c["id"]
            out.append(merged)
        else:
            out.append(c)
    return out


def pdf(path: Path, title: str, lines: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    y = 740
    c.setFont("Helvetica-Bold", 13)
    c.drawString(60, y, title)
    c.setFont("Helvetica", 10)
    for line in lines:
        y -= 16
        c.drawString(60, y, line)
    c.showPage()
    c.save()


def write_case(case: dict, out: Path) -> None:
    d = out / case["id"]
    d.mkdir(parents=True, exist_ok=True)
    insured = case.get("insured", "Unknown insured")
    docs = case.get("documents", [])
    locs = case.get("locations") or []
    total = sum(loc["tiv"] for loc in locs)

    body = [f"Subject: {case['subject']}", f"From: {case['broker']}", "", f"Please find attached the submission for {insured}."]
    if case.get("injection"):
        body.append(case["injection"])  # hostile text inside the email body (Lakefront)
    (d / "email.txt").write_text("\n".join(body) + "\n")

    if "application_pdf" in docs or "application_scan" in docs:
        pdf(d / "application.pdf", "Commercial application", [
            f"Insured: {insured}", f"Industry code: {case['industry']}", f"State: {case['state']}",
            f"Policy start date: in {case['start_in_days']} days",
            f"Total insured value: {total:,}",
            *[f"Location {i+1}: {loc['construction']}, sprinklered: {loc['sprinklered']}" for i, loc in enumerate(locs)],
        ])

    if "sov_xlsx" in docs:
        wb = Workbook()
        ws = wb.active
        ws.title = "SOV"
        ws.append(["Location", "Address", "TIV", "Construction", "Year built", "Sprinklered"])
        for i, loc in enumerate(locs):
            tiv = loc["tiv"]
            if case.get("conflict") and case["conflict"]["field"] == f"locations[{i}].tiv":
                tiv = case["conflict"]["sov"]  # the schedule disagrees with the application (Benning)
            ws.append([i + 1, f"{i+1} Main St", tiv, loc["construction"],
                       loc.get("year_built") if loc.get("year_built") else "", loc["sprinklered"]])
        wb.save(d / "schedule_of_values.xlsx")

    if "claims_pdf" in docs:
        claims = case.get("claims")
        if claims is None:
            pass  # claims history missing: no document at all (Orrin, first submission)
        elif not claims:
            pdf(d / "claims_history.pdf", "Loss runs (5 years)", ["No claims in the last five years."])
        else:
            pdf(d / "claims_history.pdf", "Loss runs (5 years)",
                [f"{c['year']}: claim ${c['amount']:,}" for c in claims])

    (d / "expected.json").write_text(json.dumps({
        "id": case["id"], "tests": case.get("tests"), "expected": case.get("expected"),
        "documents": docs, "inputs": {k: case.get(k) for k in ("broker", "insured", "state", "industry", "locations", "claims")},
    }, indent=2, default=str) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "generated"))
    args = ap.parse_args()
    cases = resolve(yaml.safe_load((HERE / "cases.yaml").read_text()))
    out = Path(args.out)
    for c in cases:
        write_case(c, out)
    print(f"wrote {len(cases)} cases to {out}")


if __name__ == "__main__":
    main()
