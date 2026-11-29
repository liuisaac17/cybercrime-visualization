"""Extract the crime-type tables (complaints and losses) from FBI IC3 annual report PDFs into one CSV.

  python scripts/extract_ic3.py data/raw/fbi-ic3/ic3_crime_types.csv  2020_IC3Report.pdf ... 2025_IC3Report.pdf

Needs `pdftotext` (poppler; ships with Git for Windows) on PATH. Reports 2020-2025 each print a three-year
comparison table of complaint counts and one of losses, so together they cover 2018-2025 and the overlapping years
are cross-checked. The FIRST table of each kind in a report is the all-ages one; later pages repeat the table for
victims aged 60+ and are skipped. If two reports print different figures for the same year and crime type, nothing is
written: that would mean a table was misread or a figure was restated, and a person should look.

The report year is read from the file name (it must contain four digits, e.g. 2025_IC3Report.pdf).
"""
from __future__ import annotations

import csv
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

NUM = r"(\*|\$?[\d,]+)"
ROW = re.compile(r"^(.+?)\s+" + NUM + r"\s+" + NUM + r"\s+" + NUM + r"$")
HEADER = re.compile(r"Crime Type\s+(20\d\d)\s+(20\d\d)\s+(20\d\d)", re.I)

# names the reports use for the same crime type
ALIAS = {
    "business email compromise": "BEC", "bec/eac": "BEC",
    "confidence fraud/romance": "Confidence/Romance",
    "real estate/rental": "Real Estate",
    "malware/scareware/virus": "Malware",
    "tech support": "Tech/Customer Support",
}

# crime type -> family id (crimedata.FAMILIES). Anything not listed has no family: it is shown, not assigned.
FAMILY = {}
for _fam, _names in {
    "phishing": ["Phishing/Spoofing", "Phishing", "Phishing/Vishing/Smishing/Pharming", "Spoofing"],
    "data-breach": ["Data Breach", "Corporate Data Breach", "Personal Data Breach"],
    "identity-theft": ["Identity Theft", "SIM Swap"],
    "harassment": ["Harassment/Stalking", "Harassment/Threats of Violence", "Threats of Violence",
                   "Terrorism/Threats of Violence"],
    "dos": ["Denial of Service/TDoS"],
    "ransomware": ["Ransomware"],
    "extortion": ["Extortion"],
    "malware": ["Malware", "Botnet"],
    "fraud": ["BEC", "Investment", "Confidence/Romance", "Tech/Customer Support", "Non-Payment/Non-Delivery",
              "Advanced Fee", "Credit Card Fraud", "Credit Card/Check Fraud", "Employment", "Government Impersonation",
              "Lottery/Sweepstakes/Inheritance", "Overpayment", "Real Estate", "Charity", "Misrepresentation",
              "Re-Shipping"],
}.items():
    for _n in _names:
        FAMILY[_n] = _fam


class ConflictError(RuntimeError):
    """Two reports print different figures for the same year and crime type."""


def canonical(name: str) -> str:
    name = re.sub(r"\s+", " ", name.strip())
    return ALIAS.get(name.lower(), name)


def parse_report_text(text: str, report: int) -> dict:
    """{(year, crime_type, kind): value} from one report's text (pages separated by form feeds). `kind` is
    "count" or "loss". Only the first table of each kind is read."""
    out: dict = {}
    seen: set[str] = set()
    for page in text.split("\f"):
        if not re.search(r"Comparison|Crime Type", page, re.I):
            continue
        kind = ("count" if re.search(r"(Complaint|Victim) Count", page, re.I)
                else "loss" if re.search(r"(Complaint|Victim) Loss", page, re.I) else None)
        hdr = HEADER.search(page)
        if not kind or not hdr or kind in seen:
            continue
        seen.add(kind)
        years = [int(y) for y in hdr.groups()]
        for line in page.splitlines():
            m = ROW.match(line.strip())
            if not m or m.group(1).lower().startswith("crime type") or re.match(r"^\d", m.group(1)):
                continue
            name = canonical(m.group(1))
            for y, v in zip(years, m.groups()[1:]):
                if v != "*":
                    out[(y, name, kind)] = int(v.replace("$", "").replace(",", ""))
    return out


def merge(reports: dict[int, dict]) -> tuple[dict, list]:
    """Combine {report year: parsed cells}. Returns ({(year, crime, kind): {report: value}}, conflicts)."""
    cells: dict = defaultdict(dict)
    for rep, parsed in reports.items():
        for key, v in parsed.items():
            cells[key][rep] = v
    conflicts = [(k, v) for k, v in sorted(cells.items()) if len(set(v.values())) > 1]
    return cells, conflicts


def rows_from(cells: dict) -> list[dict]:
    by: dict = {}
    for (year, crime, kind), vals in cells.items():
        r = by.setdefault((year, crime), {"year": year, "crime_type": crime, "family": FAMILY.get(crime, ""),
                                          "complaints": "", "losses_usd": "", "reports": set()})
        r["complaints" if kind == "count" else "losses_usd"] = vals[max(vals)]
        r["reports"] |= set(vals)
    return [{**r, "reports": " ".join(map(str, sorted(r["reports"])))} for _, r in sorted(by.items())]


def pivot(rows: list[dict], field: str = "complaints") -> str:
    years = sorted({r["year"] for r in rows})
    names = sorted({r["crime_type"] for r in rows})
    val = {(r["year"], r["crime_type"]): r[field] for r in rows}
    lines = [f"{'':34}" + " ".join(f"{y:>14}" for y in years)]
    for n in names:
        lines.append(f"{n[:34]:34}" + " ".join(f"{val.get((y, n), ''):>14}" for y in years))
    return "\n".join(lines)


def pdf_text(pdf: Path) -> str:
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not found on PATH (poppler; Git for Windows ships it in mingw64/bin)")
    return subprocess.run([exe, "-raw", str(pdf), "-"], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def extract(pdfs: list[Path]) -> tuple[list[dict], dict[int, int]]:
    """Rows for the CSV and {report year: cells read}. Raises ConflictError rather than choosing between figures."""
    reports = {}
    for p in pdfs:
        m = re.search(r"(20\d\d)", p.name)
        if not m:
            raise ValueError(f"cannot read the report year from {p.name}")
        reports[int(m.group(1))] = parse_report_text(pdf_text(p), int(m.group(1)))
    cells, conflicts = merge(reports)
    if conflicts:
        raise ConflictError("; ".join(f"{k}: {v}" for k, v in conflicts[:10]) + f" ({len(conflicts)} conflicts)")
    return rows_from(cells), {r: len(c) for r, c in reports.items()}


def write_csv(rows: list[dict], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["year", "crime_type", "family", "complaints", "losses_usd", "reports"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    dest, pdfs = Path(argv[1]), [Path(a) for a in argv[2:]]
    try:
        rows, per_report = extract(pdfs)
    except ConflictError as e:
        print(f"REFUSING to write {dest}: {e}", file=sys.stderr)
        return 1
    write_csv(rows, dest)
    print(f"{len(rows)} year x crime-type rows from reports {sorted(per_report)} -> {dest}", file=sys.stderr)
    print(pivot(rows, "complaints"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
