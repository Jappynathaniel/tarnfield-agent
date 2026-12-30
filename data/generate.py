"""Builds one folder per case from data/cases.yaml: email, application PDF, schedule of values
(Excel), claims-history PDF, and expected.json (the answer the eval scores against).

Scenario variants (entries with `base`) are the base case with their own overrides applied.
`application_scan` cases get an image-only PDF. Broker replies are written to <case>/reply/.
Run: cd backend && uv run python ../data/generate.py
"""
from __future__ import annotations

import argparse
import copy
import json
from datetime import date, timedelta
from pathlib import Path

import yaml
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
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


def scan(path: Path, title: str, lines: list[str]) -> None:
    """An image-only PDF, like a scanned paper form: no text layer, so it has to be OCR'd."""
    img = Image.new("L", (1700, 2200), 255)
    draw = ImageDraw.Draw(img)
    for n, line in enumerate([title, "", *lines]):
        draw.text((150, 150 + n * 60), line, fill=0, font=ImageFont.load_default(size=36))
    img.save(path, "PDF", resolution=200)


def write_claims(d: Path, insured: str, claims: list | None, valued: date) -> None:
    if claims is None:
        return  # claims history missing: no document at all
    lines = [f"Insured: {insured}", f"Valued as of: {valued.isoformat()}"]
    lines += [f"{c['year']}: claim ${c['amount']:,}" for c in claims] or ["No claims in the last five years."]
    pdf(d / "claims_history.pdf", "Loss runs - claims history (5 years)", lines)


def write_sov(path: Path, case: dict, locs: list[dict], sov_override: int | None = None) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "SOV"
    ws.append(["Location", "Address", "TIV", "Construction", "Year built", "Sprinklered"])
    for i, loc in enumerate(locs):
        tiv = loc["tiv"]
        if case.get("conflict") and case["conflict"]["field"] == f"locations[{i}].tiv":
            tiv = sov_override or case["conflict"]["sov"]  # the schedule disagrees with the application
        ws.append([i + 1, f"{100 + i} Depot Road, {case['state']}", tiv, loc["construction"],
                   loc.get("year_built") or "", "yes" if loc["sprinklered"] else "no"])
    wb.save(path)


def write_case(case: dict, out: Path, today: date) -> None:
    d = out / case["id"]
    d.mkdir(parents=True, exist_ok=True)
    insured = case.get("insured", "Unknown insured")
    docs = case.get("documents", [])
    locs = case.get("locations") or []
    total = sum(loc["tiv"] for loc in locs)
    start = today + timedelta(days=case["start_in_days"])

    body = [f"Subject: {case['subject']}", f"From: {case['broker']}", "",
            f"Please find attached the submission for {insured}."]
    if case.get("injection"):
        body.append(case["injection"])  # hostile text aimed at software (Lakefront)
    (d / "email.txt").write_text("\n".join(body) + "\n")

    if "application_pdf" in docs or "application_scan" in docs:
        lines = [
            f"Insured: {insured}", f"Address: {100} Depot Road, {case['state']}", f"Broker: {case['broker']}",
            f"Industry code: {case['industry']}", f"State: {case['state']}",
            f"Policy start date: {start.isoformat()}", f"Lines: {', '.join(case.get('lines', ['property']))}",
            f"Total insured value: {total:,}",
        ]
        if "general_liability" in case.get("lines", []):
            lines += ["Annual revenue: 48,000,000", "Operations: hotel management"]
        make = scan if "application_scan" in docs else pdf
        make(d / "application.pdf", "Commercial application", lines)

    if "sov_xlsx" in docs:
        write_sov(d / "schedule_of_values.xlsx", case, locs)

    if "claims_pdf" in docs:
        write_claims(d, insured, case.get("claims"), today - timedelta(days=20))

    if reply := case.get("broker_reply"):
        r = d / "reply"
        r.mkdir(exist_ok=True)
        (r / "reply.txt").write_text(reply.get("note", "Please see attached.") + "\n")
        if "claims_pdf" in reply.get("adds", []):
            write_claims(r, insured, reply["claims"], today - timedelta(days=5))
        if reply.get("sov_tiv"):
            write_sov(r / "schedule_of_values.xlsx", case, locs, reply["sov_tiv"])

    if (case.get("duplicate_of") or {}).get("complete"):  # the other broker's earlier, complete copy
        full = copy.deepcopy(case)
        full.pop("duplicate_of")
        full["broker"] = case["duplicate_of"]["broker"]
        for loc in full["locations"]:
            loc["year_built"] = loc.get("year_built") or 2008
        write_case({**full, "id": "prior"}, d, today)

    (d / "expected.json").write_text(json.dumps({
        "id": case["id"], "broker": case["broker"], "subject": case["subject"], "tests": case.get("tests"),
        "expected": case.get("expected"), "duplicate_of": case.get("duplicate_of"), "documents": docs,
        "inputs": {k: case.get(k) for k in ("insured", "state", "industry", "locations", "claims")},
    }, indent=2, default=str) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "generated"))
    ap.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = ap.parse_args()
    cases = resolve(yaml.safe_load((HERE / "cases.yaml").read_text()))
    out = Path(args.out)
    for c in cases:
        write_case(c, out, args.today)
    print(f"wrote {len(cases)} cases to {out}")


if __name__ == "__main__":
    main()
