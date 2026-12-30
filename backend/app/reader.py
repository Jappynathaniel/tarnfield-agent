"""Files to text with [page N] markers. No model involved."""
from __future__ import annotations

import io

from openpyxl import load_workbook
from pypdf import PdfReader


def read(filename: str, content: bytes) -> tuple[str, bool, bool]:
    """Return (text, readable, ocr_used)."""
    name = filename.lower()
    try:
        if name.endswith((".txt", ".eml")):
            return f"[page 1]\n{content.decode('utf-8', 'replace')}", True, False
        if name.endswith(".xlsx"):
            return _xlsx(content), True, False
        if name.endswith(".pdf"):
            return _pdf(content)
    except Exception:  # a broken file is a fact about the case, not a crash
        return "", False, False
    return "", False, False


def _xlsx(content: bytes) -> str:
    out = []
    for n, ws in enumerate(load_workbook(io.BytesIO(content), data_only=True).worksheets, 1):
        rows = list(ws.iter_rows(values_only=True))
        out.append(f"[page {n}]")
        if not rows:
            continue
        head = [str(h) for h in rows[0]]
        for row in rows[1:]:
            out.append(" | ".join(f"{h}={'' if v is None else v}" for h, v in zip(head, row, strict=False)))
    return "\n".join(out)


def _pdf(content: bytes) -> tuple[str, bool, bool]:
    pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages]
    ocr = False
    if sum(len(p.strip()) for p in pages) < 20:  # a scan: no text layer
        import pytesseract
        from pdf2image import convert_from_bytes

        pages = [pytesseract.image_to_string(img) for img in convert_from_bytes(content, dpi=200)]
        ocr = True
    text = "\n".join(f"[page {n}]\n{p}" for n, p in enumerate(pages, 1))
    return text, any(p.strip() for p in pages), ocr


def kind_of(filename: str, text: str) -> str:
    probe = f"{filename} {text[:400]}".lower().replace("_", " ")
    if filename.lower().endswith((".txt", ".eml")):
        return "email"
    if "loss run" in probe or "claims history" in probe:
        return "claims_history"
    if "schedule of values" in probe:
        return "schedule_of_values"
    if "application" in probe:
        return "application"
    if "tiv=" in probe:
        return "schedule_of_values"
    return "other"
