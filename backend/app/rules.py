"""Appetite, completeness and authority. Plain code over plain data: same input, same answer."""
from __future__ import annotations

import re
from datetime import date
from functools import cache
from pathlib import Path

import yaml

from app.config import settings

RANK = {"accept": 0, "refer": 1, "decline": 2}
TIERS = ["underwriter", "senior_underwriter", "cuo"]


@cache
def load(name: str) -> dict:
    root = Path(settings.rules_dir) if settings.rules_dir else Path(__file__).parents[2] / "rules"
    return yaml.safe_load((root / f"{name}.yaml").read_text())


def versions() -> dict:
    return {n: load(n)["version"] for n in ("appetite", "authority", "completeness")}


def facts(rows: list[dict]) -> dict:
    """Collapse field rows into one picture. Confirmed beats unconfirmed; conflicts keep the riskier value."""
    f: dict = {"values": {}, "locations": {}, "claims": {}, "conflicts": set(), "history": []}
    for r in sorted(rows, key=lambda r: r["status"] == "unconfirmed", reverse=True):
        path, value, status = r["field_path"], r["value"], r["status"]
        if status == "conflict":
            f["conflicts"].add(path)
        if r["origin"] == "policy_system":
            f["history"].append(value)
        elif m := re.match(r"(locations|claims)\[(\d+)\]\.(\w+)$", path):
            group, i, key = m[1], int(m[2]), m[3]
            slot = f[group].setdefault(i, {})
            if status != "unconfirmed":
                old = slot.get(key)
                slot[key] = max(old, value) if key in ("tiv", "amount") and old is not None else value
        elif status != "unconfirmed":
            old = f["values"].get(path)
            f["values"][path] = max(old, value) if path == "total_tiv" and old is not None else value
    return f


def total_tiv(f: dict) -> float | None:
    rows = [loc["tiv"] for loc in f["locations"].values() if "tiv" in loc]
    options = ([sum(rows)] if rows else []) + ([f["values"]["total_tiv"]] if "total_tiv" in f["values"] else [])
    return max(options) if options else None


def _result(rule_set: str, rule_id: str, passed: bool, band: str | None, **detail) -> dict:
    return {"rule_set": rule_set, "rule_id": rule_id, "passed": passed, "band": band, "detail": detail}


def appetite(f: dict, received: date) -> list[dict]:
    a, v, out = load("appetite"), f["values"], []

    def add(rule_id: str, band: str, **detail):
        out.append(_result("appetite", rule_id, band == "accept", band, **detail))

    if code := v.get("insured.industry_code"):
        code = str(code)
        band = next((b for b in ("accept", "refer", "decline") if code in a["industries"].get(b, {})), "refer")
        add("industry", band, code=code, name=a["industries"].get(band, {}).get(code, "not listed in the guide"))
    if state := v.get("insured.state"):
        state = str(state).upper()
        add("state", "accept" if state in a["states"]["accept"] else
            "refer" if state in a["states"]["refer"] else "decline", state=state)
    tiv = total_tiv(f) or 0
    con = a["construction"]
    for i, loc in sorted(f["locations"].items()):
        kind, spr = loc.get("construction"), loc.get("sprinklered")
        if kind:
            d = con["decline_if"]
            if kind == d["construction"] and spr is d["sprinklered"] and tiv >= d["min_tiv"]:
                add("construction", "decline", location=i + 1, construction=kind, sprinklered=spr, total_tiv=tiv)
            else:
                add("construction", "accept" if kind in con["accept"] else "refer", location=i + 1, construction=kind)
        if spr is False and tiv > a["sprinklers"]["refer_if_absent_over_tiv"]:
            add("sprinklers", "refer", location=i + 1, total_tiv=tiv)
    amounts = [c["amount"] for c in f["claims"].values() if "amount" in c]
    amounts += [h["amount"] for h in f["history"]]
    worst, count = max(amounts, default=0), max(len(f["claims"]), len(f["history"]))
    if "claims.none_declared" in v or amounts:
        big = worst >= a["claims"]["refer_if_any_single_gte"]
        add("claims", "refer" if big or count >= a["claims"]["refer_if"]["count_gte"] else "accept",
            count=count, largest=worst)
    if "general_liability" in str(v.get("lines", "")).lower().replace(" ", "_"):
        add("general_liability", a["lines"]["general_liability"])
    if start := v.get("policy.start_date"):
        days = (date.fromisoformat(start) - received).days
        add("lead_time", "decline" if days < a["lead_time_days"]["decline_if_less_than"] else "accept", days=days)
    return out


def completeness(f: dict, documents: list[dict], received: date) -> list[str]:
    c = load("completeness")
    need, missing = c["property"], []
    kinds = {d["kind"] for d in documents if d["readable"]}
    missing += [k for k in need["required_documents"] if k not in kinds]
    for path in need["required_fields"]:
        if path.startswith("locations[]."):
            key = path.split(".")[1]
            if not f["locations"]:
                missing.append(path)
            missing += [f"locations[{i}].{key}" for i, loc in sorted(f["locations"].items()) if key not in loc]
        elif path not in f["values"]:
            missing.append(path)
    if "general_liability" in str(f["values"].get("lines", "")).lower().replace(" ", "_"):
        missing += [p for p in c["general_liability"]["required_fields"] if p not in f["values"]]
    valued = f["values"].get("claims.valued_as_of")
    if valued and (received - date.fromisoformat(valued)).days > need["claims_history_max_age_days"]:
        missing.append("claims_history (older than 90 days)")
    if "claims_history" in kinds and not f["claims"] and "claims.none_declared" not in f["values"]:
        missing.append("claims_history (no claims or 'none' statement found)")
    return missing


def authority(tiv: float | None, band: str) -> str:
    cfg = load("authority")
    tier = next(t["role"] for t in cfg["tiers"] if t["max_tiv"] is None or (tiv or 0) <= t["max_tiv"])
    if band == "refer":
        tier = max(tier, cfg["exception_min_tier"], key=TIERS.index)
    return tier


def evaluate(rows: list[dict], documents: list[dict], received: date) -> dict:
    f = facts(rows)
    results = appetite(f, received)
    band = max((r["band"] for r in results), key=RANK.__getitem__, default="refer")
    tiv = total_tiv(f)
    missing = completeness(f, documents, received)
    results += [_result("completeness", m, False, None) for m in missing]
    return {"facts": f, "results": results, "band": band, "total_tiv": tiv, "missing": missing,
            "conflicts": sorted(f["conflicts"]), "tier": authority(tiv, band)}


def floor_action(ev: dict) -> str:
    """The least cautious answer the rules allow."""
    if ev["band"] == "decline":
        return "decline"
    if ev["missing"] or ev["conflicts"]:
        return "need_info"
    return "refer" if ev["band"] == "refer" else "quote"
