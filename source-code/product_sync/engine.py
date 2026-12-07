"""Business rules: turns matches into concrete, validated field changes.

Nothing here touches Excel. It takes parsed rows and returns Outcome objects, which makes it
easy to unit test and to rerun in dry-run mode.

Units, in plain words: the catalogue sells *packs* (Yellow Capsicum 250 g, Yellow Capsicum 500 g)
and `stock` counts packs. A farmer delivers weight (2 kg). The farmer file says how many packs
that is (Pack Size 0.25 kg -> Count of Pack 8), and its prices are prices *per pack*.
So: prices are written as given, stock goes up by the number of packs.
"""
import logging
from collections import OrderedDict
from decimal import Decimal, ROUND_HALF_UP

from . import units
from .models import Change, MatchResult, Outcome

log = logging.getLogger(__name__)

ZERO = Decimal(0)
TOLERANCE = Decimal("0.01")


def _q(value, places):
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _plain(d):
    return f"{d.normalize():f}" if d is not None else ""


def _effective(line, row, rules):
    """What this farmer line contributes to `row`.
    Returns dict(sale, mrp, add, notes, problem, stock_hold)
      problem    - the whole line must go to review
      stock_hold - only the stock part must be held
    """
    notes, problem, stock_hold = [], None, None
    sale, mrp = line.sale_price, line.mrp
    fpack = line.pack_size if (line.pack_size and line.unit) else None

    # ---- is the farmer's pack the catalogue row's pack?
    if row.unit and row.pack_qty and line.unit:
        have = units.amount_in(row.unit, row.pack_qty, line.unit)
        if have is None:
            msg = (f"unit mismatch: farmer line is in {line.unit_raw!r} but the catalogue sells "
                   f"{row.pack_label!r}")
            if rules["unit_mismatch_policy"] == "review":
                problem = msg
            else:
                notes.append(msg + " (applied as given)")
        elif fpack is not None and have != fpack:
            problem = (f"farmer pack is {fpack.normalize():f} {line.unit_raw} but this catalogue row is "
                       f"{row.pack_label}; prices are per pack, so not applied")
        elif fpack is None and have != 1:
            notes.append(f"one catalogue pack is {have.normalize():f} {line.unit_raw} and the farmer line has no "
                         f"Pack Size; delivered quantity was added to stock as-is")
    elif not line.unit_raw:
        notes.append("farmer line has no unit; assumed to match the catalogue")
    elif line.unit and not row.unit:
        notes.append("catalogue row has no usable unit, could not compare units")

    # ---- how many packs go into stock
    add = line.delivered
    if rules["stock_mode"] == "packs" and not problem:
        implied = None
        if fpack is not None and line.delivered is not None:
            implied = line.delivered / fpack
        if line.pack_count is not None:
            add = line.pack_count
            if implied is not None and abs(implied - line.pack_count) > TOLERANCE:
                stock_hold = (f"Count of Pack ({_plain(line.pack_count)}) does not equal Delivered "
                              f"({_plain(line.delivered)}) / Pack Size ({_plain(fpack)}) = {_plain(implied)}; "
                              f"stock not changed until someone confirms which is right")
            elif line.delivered is not None and line.pack_count != line.delivered:
                notes.append(f"stock raised by {_plain(add)} packs (Count of Pack), not by the "
                             f"{_plain(line.delivered)} {line.unit_raw} delivered")
        elif implied is not None:
            add = implied
            notes.append(f"stock raised by {_plain(add)} packs = {_plain(line.delivered)} {line.unit_raw} "
                         f"/ {_plain(fpack)} {line.unit_raw} pack")
        if add is not None and add != add.to_integral_value():
            notes.append(f"{_plain(add)} is not a whole number of packs")
    return {"sale": sale, "mrp": mrp, "add": add, "notes": notes, "problem": problem, "stock_hold": stock_hold}


def process(rows, lines, cfg, matcher):
    rules = cfg["rules"]
    outcomes = []
    by_target = OrderedDict()

    for line in lines:
        if not line.name:
            outcomes.append(Outcome(line, "SKIPPED", MatchResult("UNMATCHED"),
                                    reason="row has values but no product name", notes=list(line.warnings)))
            continue
        m = matcher.match(line)
        o = Outcome(line, {"MATCHED": "UPDATED"}.get(m.status, m.status), m, reason=m.reason,
                    notes=list(line.warnings))
        outcomes.append(o)
        if m.status == "MATCHED":
            o.target = m.row
            by_target.setdefault(m.row.key, []).append(o)

    for key, group in by_target.items():
        _resolve_target(group[0].target, group, rules)
    return outcomes


def _resolve_target(row, group, rules):
    pre = []  # (outcome, sale, mrp, add, stock_hold)
    for o in group:
        e = _effective(o.line, row, rules)
        o.notes.extend(e["notes"])
        if o.line.category and row.category and o.line.category.casefold() != row.category.casefold():
            o.notes.append(f"category differs: farmer file says {o.line.category!r}, catalogue says {row.category!r}")
        if e["problem"]:
            _to_review(o, e["problem"])
            continue
        pre.append((o, e["sale"], e["mrp"], e["add"], e["stock_hold"]))
    if not pre:
        return

    flagged = {c.casefold() for c in rules.get("flag_categories", [])}
    if row.category and row.category.casefold() in flagged:
        for p in pre:
            p[0].notes.append(f"catalogue row {row.key} is in category {row.category!r}; check it is the live product")

    if len(pre) > 1:
        sales = {p[1] for p in pre if p[1] is not None}
        mrps = {p[2] for p in pre if p[2] is not None}
        sigs = [(p[1], p[2], p[3]) for p in pre]
        where = ", ".join(p[0].line.where for p in pre)
        if len(sales) > 1 or len(mrps) > 1:
            for p in pre:
                _to_review(p[0], f"{len(pre)} farmer lines map to the same product with different prices ({where})")
            return
        if len(set(sigs)) < len(sigs) and rules["duplicate_lines_policy"] == "review":
            for p in pre:
                _to_review(p[0], f"identical farmer lines for the same product ({where}); possible double entry, "
                                 f"not applied so stock is not counted twice")
            return
        for p in pre:
            p[0].notes.append(f"{len(pre)} farmer lines for this product were combined ({where})")

    sale = next((p[1] for p in pre if p[1] is not None), None)
    mrp = next((p[2] for p in pre if p[2] is not None), None)
    held, changes, notes = [], [], []
    for p in pre:
        if p[4]:
            held.append(p[4])
    adds = [p[3] for p in pre if p[3] is not None and not p[4]]
    add = sum(adds, ZERO) if adds else None
    where = ", ".join(p[0].line.where for p in pre)
    places = rules["price_decimals"]

    if sale is not None and sale <= 0:
        held.append(f"sale price {_plain(sale)} is not positive")
        sale = None
    if mrp is not None and mrp <= 0:
        held.append(f"MRP {_plain(mrp)} is not positive")
        mrp = None
    for name, val in (("sale price", sale), ("MRP", mrp)):
        if val is not None and _q(val, places) != val:
            notes.append(f"{name} rounded to {places} decimals")
    sale = _q(sale, places) if sale is not None else None
    mrp = _q(mrp, places) if mrp is not None else None

    if rules["hold_price_if_mrp_below_sale"] and (sale is not None or mrp is not None):
        eff_sale = sale if sale is not None else row.sale_price
        eff_mrp = mrp if mrp is not None else row.mrp
        if eff_sale is not None and eff_mrp is not None and eff_sale > eff_mrp:
            held.append(f"prices not applied: sale price {_plain(eff_sale)} would be above MRP {_plain(eff_mrp)}")
            sale = mrp = None

    if sale is None and not any("price" in h for h in held) and all(p[1] is None for p in pre):
        notes.append("no sale price on the farmer line; existing sale price kept")
    if mrp is None and not any(("MRP" in h) or ("price" in h) for h in held) and all(p[2] is None for p in pre):
        notes.append("no MRP on the farmer line; existing MRP kept")

    for field, new, old in (("sale_price", sale, row.sale_price), ("mrp", mrp, row.mrp)):
        if new is None:
            continue
        if old is not None and old == new:
            notes.append(f"{field.replace('_', ' ')} already {_plain(new)}")
        else:
            changes.append(Change(row, field, old, new, where))

    if add is not None and add > 0 and "stock" in row.unknown_formula:
        held.append("existing stock is a formula with no saved value, so it cannot be added to safely")
    elif add is None and not any(p[4] for p in pre):
        held.append("delivered quantity is empty or unreadable; stock not changed")
    elif add is not None and add < 0:
        held.append(f"delivered quantity {_plain(add)} is negative; stock not changed")
    elif add == 0:
        notes.append("delivered quantity is 0; stock unchanged")
    elif add is not None:
        old_stock = row.stock
        if old_stock is None:
            if rules["treat_blank_catalogue_stock_as_zero"]:
                old_stock = ZERO
                notes.append("existing stock was empty, counted as 0")
            else:
                held.append("existing stock is empty; not guessing a starting value")
        if old_stock is not None:
            changes.append(Change(row, "stock", row.stock, old_stock + add, where))

    for p in pre:
        o = p[0]
        o.notes.extend(n for n in notes if n not in o.notes)
        o.changes = list(changes) if p is pre[0] else []
        if p is not pre[0]:
            o.notes.append(f"changes recorded on the first of the combined lines ({pre[0][0].line.where})")
        o.notes.extend(f"row warning: {w}" for w in row.warnings if w not in o.notes)
        if held:
            o.status = "PARTIAL" if changes else "REVIEW"
            o.reason = "; ".join(held)
        else:
            o.status = "UPDATED"
            o.reason = o.match.reason
    for p in pre:
        l = p[0].line
        if l.ordered is not None and l.delivered is not None and l.delivered > l.ordered:
            p[0].notes.append(f"delivered ({_plain(l.delivered)}) is more than ordered ({_plain(l.ordered)})")


def _to_review(outcome, reason):
    outcome.status = "REVIEW"
    outcome.reason = reason
    outcome.changes = []
