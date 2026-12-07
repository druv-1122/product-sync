"""Writes the three updated fields back into the *original* workbook and then proves that
nothing else moved. Editing the original (instead of rebuilding a table with pandas) is what keeps
formatting, other sheets, column order, text-typed ids and so on exactly as they were."""
import logging
from copy import copy
from decimal import Decimal

from openpyxl import load_workbook
from openpyxl.styles import PatternFill

log = logging.getLogger(__name__)

_HILITE = PatternFill("solid", fgColor="FFF2CC")


def to_cell(d):
    d = Decimal(d)
    return int(d) if d == d.to_integral_value() else float(d)


def apply_changes(cat, outcomes, highlight=False):
    """Returns {(row, col): value} of everything written, for the verifier."""
    written = {}
    seen = set()
    for o in outcomes:
        for ch in o.changes:
            ident = (ch.row.excel_row, ch.field)
            if ident in seen:
                raise RuntimeError(f"internal error: two changes for {ident}")
            seen.add(ident)
            col = cat.mapping[ch.field] + 1
            cell = cat.ws.cell(row=ch.row.excel_row, column=col)
            cell.value = to_cell(ch.new)
            if highlight:
                cell.fill = _HILITE
            written[(cat.ws.title, ch.row.excel_row, col)] = cell.value
    return written


def save(cat, path):
    cat.wb.save(path)


def verify_untouched(original_path, output_path, written, keep_vba=False, highlight=False):
    """Reloads both files and compares every cell of every sheet. Returns a list of problems
    (empty list = only the cells we meant to write are different)."""
    a = load_workbook(original_path, keep_vba=keep_vba)
    b = load_workbook(output_path, keep_vba=keep_vba)
    problems = []
    if a.sheetnames != b.sheetnames:
        return [f"sheet list changed: {a.sheetnames} -> {b.sheetnames}"]
    for name in a.sheetnames:
        wa, wb_ = a[name], b[name]
        # max_row / max_column scan every cell in openpyxl, so read them once, not once per row
        ra, ca_, rb, cb_ = wa.max_row, wa.max_column, wb_.max_row, wb_.max_column
        if (ra, ca_) != (rb, cb_):
            problems.append(f"{name}: size changed {ra}x{ca_} -> {rb}x{cb_}")
        rows, cols = max(ra, rb), max(ca_, cb_)
        for r in range(1, rows + 1):
            for c in range(1, cols + 1):
                ca, cb = wa.cell(row=r, column=c), wb_.cell(row=r, column=c)
                coord = (name, r, c)
                if coord in written:
                    if cb.value != written[coord]:
                        problems.append(f"{name}!{cb.coordinate}: expected {written[coord]!r}, found {cb.value!r}")
                    continue
                if ca.value != cb.value or type(ca.value) is not type(cb.value):
                    problems.append(f"{name}!{ca.coordinate}: value changed {ca.value!r} -> {cb.value!r}")
                elif ca.number_format != cb.number_format:
                    problems.append(f"{name}!{ca.coordinate}: number format changed")
                elif not (copy(ca.font) == copy(cb.font) and copy(ca.fill) == copy(cb.fill)
                          and copy(ca.border) == copy(cb.border) and copy(ca.alignment) == copy(cb.alignment)):
                    problems.append(f"{name}!{ca.coordinate}: formatting changed")
        if wa.freeze_panes != wb_.freeze_panes:
            problems.append(f"{name}: freeze panes changed")
        if wa.auto_filter.ref != wb_.auto_filter.ref:
            problems.append(f"{name}: filter range changed")
        for col in sorted(set(wa.column_dimensions) | set(wb_.column_dimensions)):
            da, db = wa.column_dimensions.get(col), wb_.column_dimensions.get(col)
            sa = (da.width, da.hidden) if da is not None else None
            sb = (db.width, db.hidden) if db is not None else None
            if sa != sb:
                problems.append(f"{name}: column {col} width/visibility changed")
    return problems
