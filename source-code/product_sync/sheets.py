"""Reading the two input files. Everything defensive lives here so the rest of the code can
work with clean Decimals and strings."""
import csv
import logging
import re
import warnings as _warnings
import zipfile
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

from openpyxl import load_workbook

from . import units
from .models import CatalogRow, FarmerLine

log = logging.getLogger(__name__)

_EXCEL_ERRORS = {"#N/A", "#DIV/0!", "#REF!", "#VALUE!", "#NAME?", "#NULL!", "#NUM!"}
_BLANKS = {"", "-", "--", "—", "na", "n/a", "nan", "null", "none", "nil", "?"}
_NUMBER = re.compile(r"^[-+]?\d+(?:\.\d+)?$")
_THOUSANDS = re.compile(r"^[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_NUM_WITH_UNIT = re.compile(r"^([-+]?\d+(?:\.\d+)?)\s*([a-zA-Z.]+)$")
_CURRENCY = re.compile(r"(?i)(₹|\brs\.?|\binr\b|\$)")


class SheetError(Exception):
    """Raised when an input file cannot be used at all. The message is meant for a human."""


# ---------------------------------------------------------------- numbers

def parse_number(value):
    """Returns (Decimal | None, problem | None).
    problem is None for a clean parse, 'blank' for an empty cell, otherwise a short reason.
    A value that parsed but needed cleaning returns a problem prefixed with 'cleaned:'."""
    if value is None:
        return None, "blank"
    if isinstance(value, bool):
        return None, "not a number (boolean)"
    if isinstance(value, (int, float, Decimal)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            return None, "blank"
        return Decimal(str(value)), None
    text = str(value).replace("\u00a0", " ").strip()
    if text.upper() in _EXCEL_ERRORS:
        return None, f"excel error {text}"
    if text.lower() in _BLANKS:
        return None, "blank"
    cleaned = text
    note = None
    if _CURRENCY.search(cleaned):
        cleaned = _CURRENCY.sub("", cleaned).strip()
        note = "cleaned: currency symbol removed"
    if cleaned.endswith("/-"):
        cleaned = cleaned[:-2].strip()
        note = "cleaned: '/-' removed"
    if _THOUSANDS.match(cleaned):
        cleaned = cleaned.replace(",", "")
        note = note or "cleaned: thousands separator removed"
    if _NUMBER.match(cleaned):
        return Decimal(cleaned), note
    m = _NUM_WITH_UNIT.match(cleaned)
    if m and units.canon_unit(m.group(2)):
        return Decimal(m.group(1)), f"cleaned: unit '{m.group(2)}' ignored"
    if "," in cleaned and _NUMBER.match(cleaned.replace(",", ".")) and cleaned.count(",") == 1:
        return Decimal(cleaned.replace(",", ".")), "cleaned: decimal comma"
    return None, f"not a number: {text!r}"


def clean_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value == int(value):
        value = int(value)
    return re.sub(r"\s+", " ", str(value).replace("\u00a0", " ")).strip()


# ---------------------------------------------------------------- headers

def norm_header(text):
    t = clean_text(text).casefold()
    return re.sub(r"[\s_\-.]+", " ", t).strip()


def detect_header(rows, aliases, required, scan_rows):
    """rows: iterable of (row_number, [cell values]). Finds the header row and maps
    field -> 0-based column index. Raises SheetError if a required field cannot be found."""
    alias_norm = {f: [norm_header(a) for a in al] for f, al in aliases.items()}
    best = None
    for rnum, cells in rows:
        if rnum > scan_rows:
            break
        heads = [norm_header(c) for c in cells]
        mapping = {}
        # pass 1: exact (alias order = priority)
        for f, als in alias_norm.items():
            for a in als:
                if a in heads:
                    mapping[f] = heads.index(a)
                    break
        # pass 2: tolerate typos such as "Delivred Qty", only for headers nobody claimed
        claimed = set(mapping.values())
        for f, als in alias_norm.items():
            if f in mapping:
                continue
            top, col = 0.0, None
            for i, h in enumerate(heads):
                if i in claimed or len(h) < 4:
                    continue
                for a in als:
                    if len(a) >= 4:
                        s = SequenceMatcher(None, h, a).ratio()
                        if s > top:
                            top, col = s, i
            if col is not None and top >= 0.86:
                mapping[f] = col
                claimed.add(col)
        have_required = all(f in mapping for f in required)
        score = (have_required, len(mapping))
        if best is None or score > best[0]:
            best = (score, rnum, mapping, heads)
    if best is None or not best[0][0]:
        found = ", ".join(h for h in (best[3] if best else []) if h) or "nothing readable"
        missing = [f for f in required if best is None or f not in best[2]]
        raise SheetError(f"could not find required column(s) {missing}. Headers seen near the top: {found}")
    return best[1], best[2]


# ---------------------------------------------------------------- product workbook

_AT_RISK = ("xl/drawings/", "xl/charts/", "xl/media/", "xl/pivot", "xl/slicers", "xl/threadedComments",
            "vbaProject", "xl/externalLinks")


def risky_parts(path):
    """Things openpyxl may drop on save. We warn rather than silently lose them."""
    try:
        with zipfile.ZipFile(path) as z:
            hits = sorted({p.split("/")[1] if p.count("/") > 1 else p for p in z.namelist()
                           if any(p.startswith(k) or k in p for k in _AT_RISK)})
        return hits
    except zipfile.BadZipFile:
        return []


class Catalogue:
    def __init__(self, path, wb, ws, header_row, mapping, rows, key_field, warnings):
        self.path, self.wb, self.ws = path, wb, ws
        self.header_row, self.mapping, self.rows = header_row, mapping, rows
        self.key_field, self.warnings = key_field, warnings


def read_catalogue(path, cfg, normalizer):
    path = Path(path)
    if not path.exists():
        raise SheetError(f"product file not found: {path}")
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        raise SheetError(f"{path.name}: only .xlsx/.xlsm product files are supported "
                         f"(open it in Excel and Save As .xlsx if it is .xls or .csv)")
    keep_vba = path.suffix.lower() == ".xlsm"
    load_notes = []
    try:
        with _warnings.catch_warnings(record=True) as caught:
            _warnings.simplefilter("always")
            wb = load_workbook(path, keep_vba=keep_vba)
            wb_values = load_workbook(path, data_only=True, keep_vba=keep_vba)
        load_notes = sorted({str(w.message) for w in caught})
    except Exception as exc:  # openpyxl raises many different things for broken files
        raise SheetError(f"{path.name} could not be opened as a workbook ({exc.__class__.__name__}: {exc})") from exc

    cols = cfg["columns"]["product"]
    required = ["name", "sale_price", "mrp", "stock"]
    wanted = cfg["files"]["product_sheet"]
    names = [wanted] if wanted else wb.sheetnames
    scan = cfg["files"]["header_scan_rows"]
    errors, chosen = [], None
    for sn in names:
        if sn not in wb.sheetnames:
            raise SheetError(f"sheet {sn!r} not found in {path.name}; sheets are {wb.sheetnames}")
        ws = wb[sn]
        try:
            hdr_row, mapping = detect_header(
                ((r, [c for c in row]) for r, row in enumerate(ws.iter_rows(max_row=scan, values_only=True), 1)),
                cols, required, scan)
            chosen = (sn, ws, hdr_row, mapping)
            break
        except SheetError as exc:
            errors.append(f"{sn}: {exc}")
    if not chosen:
        raise SheetError(f"no usable product sheet in {path.name}. " + " | ".join(errors))
    sn, ws, hdr_row, mapping = chosen
    wsv = wb_values[sn]

    warnings = [f"openpyxl: {m}. That part of the workbook is lost on save." for m in load_notes]
    risky = risky_parts(path)
    if risky:
        warnings.append("workbook contains parts that a re-save can drop or alter: " + ", ".join(risky)
                        + ". Compare the output with the original before using it.")

    def cell(r, field):
        if field not in mapping:
            return None
        c = ws.cell(row=r, column=mapping[field] + 1)
        v = c.value
        if isinstance(v, str) and v.startswith("="):
            return wsv.cell(row=r, column=mapping[field] + 1).value
        return v

    def is_formula(r, field):
        if field not in mapping:
            return False
        v = ws.cell(row=r, column=mapping[field] + 1).value
        return isinstance(v, str) and v.startswith("=")

    # Key = what a human uses to point at a row. item_code when it is present and unique; rows whose code is
    # missing or repeated get 'row<N>' so nothing is ever confused with another row.
    key_field = next((f for f in cfg["files"]["key_priority"] if f in mapping), None)
    code_count = {}
    if key_field:
        for r in range(hdr_row + 1, ws.max_row + 1):
            if clean_text(cell(r, "name")):
                v = clean_text(cell(r, key_field))
                code_count[v] = code_count.get(v, 0) + 1
        bad = sorted(v for v, n in code_count.items() if v and n > 1)
        blank = code_count.get("", 0)
        if bad:
            warnings.append(f"{key_field} is repeated for: {', '.join(bad)}. Those rows are referred to by Excel row number.")
        if blank:
            warnings.append(f"{blank} product row(s) have no {key_field}; they are referred to by Excel row number.")
    else:
        warnings.append("no id/item_code column found; rows are referred to by Excel row number")

    rows = []
    for r in range(hdr_row + 1, ws.max_row + 1):
        name = clean_text(cell(r, "name"))
        if not name:
            if any(ws.cell(row=r, column=c + 1).value not in (None, "") for c in mapping.values()):
                warnings.append(f"row {r}: has data but no product name; skipped")
            continue
        row_warn = []
        nums = {}
        unknown = set()
        for f in ("sale_price", "mrp", "stock", "pack_qty"):
            val, problem = parse_number(cell(r, f))
            if is_formula(r, f) and val is None:
                nums[f] = None
                unknown.add(f)
                row_warn.append(f"{f} is a formula with no saved result (open and save the file in Excel once)")
                continue
            if problem and problem != "blank":
                if problem.startswith("cleaned:"):
                    row_warn.append(f"{f} {problem}")
                else:
                    row_warn.append(f"{f} {problem}; treated as empty")
            nums[f] = val
            if is_formula(r, f) and f in ("sale_price", "mrp", "stock"):
                row_warn.append(f"{f} is a formula; it will be replaced by a plain value if updated")
        unit_raw = clean_text(cell(r, "unit"))
        unit = units.canon_unit(unit_raw)
        if unit_raw and unit is None:
            row_warn.append(f"unit {unit_raw!r} not recognised")
        pid = clean_text(cell(r, "id"))
        code = clean_text(cell(r, "item_code"))
        raw_key = {"item_code": code, "id": pid}.get(key_field, "")
        key = raw_key if raw_key and code_count.get(raw_key) == 1 else f"row{r}"
        rows.append(CatalogRow(
            excel_row=r, key=key, product_id=pid, item_code=code, name=name,
            child_name=clean_text(cell(r, "child_name")),
            sale_price=nums["sale_price"], mrp=nums["mrp"], stock=nums["stock"], pack_qty=nums["pack_qty"],
            unit=unit, unit_raw=unit_raw, category=clean_text(cell(r, "category")),
            profile=normalizer.profile(name), warnings=row_warn, unknown_formula=unknown))
    if not rows:
        raise SheetError(f"{path.name}: sheet {sn!r} has a header but no product rows")
    log.info("catalogue: %d products read from sheet %r (header row %d, key column: %s)",
             len(rows), sn, hdr_row, key_field)
    return Catalogue(path, wb, ws, hdr_row, mapping, rows, key_field, warnings)


# ---------------------------------------------------------------- farmer extract

def _csv_rows(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(text.splitlines(), dialect))


def _sheets_of(path):
    """Yields (sheet name, [[cell, ...], ...]) for xlsx/xlsm/csv."""
    p = Path(path)
    if p.suffix.lower() in (".csv", ".txt"):
        yield p.stem, _csv_rows(p)
        return
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        raise SheetError(f"{p.name}: unsupported farmer file type (use .xlsx, .xlsm or .csv)")
    try:
        with _warnings.catch_warnings():
            # read-only mode loads sheets lazily, so the whole read has to happen inside this block.
            # The "unknown extension" notice is harmless here: the farmer file is never written back.
            _warnings.simplefilter("ignore")
            wb = load_workbook(p, data_only=True, read_only=True)
            sheets = [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    except Exception as exc:
        raise SheetError(f"{p.name} could not be opened ({exc.__class__.__name__}: {exc})") from exc
    yield from sheets


def read_farmer(path, cfg, normalizer):
    path = Path(path)
    if not path.exists():
        raise SheetError(f"farmer file not found: {path}")
    cols = cfg["columns"]["farmer"]
    required = ["name", "delivered"]
    scan = cfg["files"]["header_scan_rows"]
    only = cfg["files"]["farmer_sheets"]
    lines, warnings, errors, used = [], [], [], 0

    for sheet, grid in _sheets_of(path):
        if only != "all" and sheet not in only:
            continue
        try:
            hdr_row, mapping = detect_header(((i, r) for i, r in enumerate(grid, 1)), cols, required, scan)
        except SheetError as exc:
            errors.append(f"{sheet}: {exc}")
            log.info("farmer sheet %r skipped: %s", sheet, exc)
            continue
        used += 1
        for f in ("sale_price", "mrp"):
            if f not in mapping:
                warnings.append(f"sheet {sheet!r}: no '{f}' column, so that field will not be updated")
        for rnum in range(hdr_row + 1, len(grid) + 1):
            row = grid[rnum - 1]

            def get(f):
                i = mapping.get(f)
                return row[i] if i is not None and i < len(row) else None

            name = clean_text(get("name"))
            if not name and all(clean_text(v) == "" for v in row):
                continue                              # truly empty row
            line_warn = []
            vals = {}
            for f in ("ordered", "delivered", "sale_price", "mrp", "pack_size", "pack_count"):
                val, problem = parse_number(get(f))
                if problem and problem != "blank":
                    line_warn.append(f"{f}: {problem}" if not problem.startswith("cleaned:") else f"{f} {problem}")
                elif problem == "blank" and f in mapping and f in ("delivered", "sale_price", "mrp"):
                    line_warn.append(f"{f} is empty")
                if f == "pack_size" and val is not None and val <= 0:
                    line_warn.append("pack_size must be positive; ignored")
                    val = None
                vals[f] = val
            unit_raw = clean_text(get("unit"))
            unit = units.canon_unit(unit_raw)
            if unit_raw and unit is None:
                line_warn.append(f"unit {unit_raw!r} not recognised")
            lines.append(FarmerLine(
                sheet=sheet, src_row=rnum, name=name, category=clean_text(get("category")),
                ordered=vals["ordered"], delivered=vals["delivered"], unit=unit, unit_raw=unit_raw,
                sale_price=vals["sale_price"], mrp=vals["mrp"], profile=normalizer.profile(name),
                warnings=line_warn, pack_size=vals["pack_size"], pack_count=vals["pack_count"]))
    if not used:
        raise SheetError(f"no usable sheet in {path.name}. " + " | ".join(errors))
    log.info("farmer extract: %d lines read from %d sheet(s)", len(lines), used)
    return lines, warnings
