"""Alias memory: names a human has already resolved. This is how the tool gets better over time
without anyone editing code - fill the 'Chosen key' column in the report, run --learn, done."""
import csv
import logging
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

log = logging.getLogger(__name__)
HEADER = ["farmer_name", "key", "learned_on"]
LEARN_SHEETS = ("Needs Review", "Unmatched")
CHOSEN_HEADER = "chosen key (fill in)"


def load_aliases(path, normalizer):
    p = Path(path)
    out = {}
    if not p.exists():
        return out
    with open(p, encoding="utf-8-sig", newline="") as fh:
        for i, rec in enumerate(csv.DictReader(fh), 2):
            name, key = (rec.get("farmer_name") or "").strip(), (rec.get("key") or "").strip()
            if not name or not key:
                continue
            nk = normalizer.profile(name).key
            if not nk:
                log.warning("aliases line %d: %r has no usable words; ignored", i, name)
                continue
            if nk in out and out[nk] != key:
                log.warning("aliases line %d: %r now maps to %s (was %s)", i, name, key, out[nk])
            out[nk] = key
    return out


def learn_from_report(report_path, aliases_path, valid_keys=None):
    """Reads decisions from a previous report and appends them to the aliases file.
    Returns (added, skipped_messages)."""
    wb = load_workbook(report_path, data_only=True)
    existing = set()
    p = Path(aliases_path)
    if p.exists():
        with open(p, encoding="utf-8-sig", newline="") as fh:
            existing = {((r.get("farmer_name") or "").strip().casefold(), (r.get("key") or "").strip())
                        for r in csv.DictReader(fh)}
    new_rows, skipped = [], []
    for sn in LEARN_SHEETS:
        if sn not in wb.sheetnames:
            continue
        ws = wb[sn]
        head = [str(c.value or "").strip().casefold() for c in ws[1]]
        if CHOSEN_HEADER not in head or "farmer product name" not in head:
            skipped.append(f"{sn}: expected columns not found")
            continue
        ci, ni = head.index(CHOSEN_HEADER), head.index("farmer product name")
        for r in range(2, ws.max_row + 1):
            key = ws.cell(row=r, column=ci + 1).value
            name = ws.cell(row=r, column=ni + 1).value
            if key in (None, "") or not name:
                continue
            key = str(key).strip()
            if key.endswith(".0") and key[:-2].isdigit():
                key = key[:-2]                      # Excel turned 22014 into 22014.0
            if valid_keys is not None and key not in valid_keys:
                skipped.append(f"{sn} row {r}: key {key!r} is not in the product file; ignored")
                continue
            if (str(name).strip().casefold(), key) in existing:
                continue
            new_rows.append([str(name).strip(), key, date.today().isoformat()])
            existing.add((str(name).strip().casefold(), key))
    if new_rows:
        write_header = not p.exists() or p.stat().st_size == 0
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            if write_header:
                w.writerow(HEADER)
            w.writerows(new_rows)
    return len(new_rows), skipped
