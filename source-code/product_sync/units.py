"""Unit handling. Only what grocery data actually throws at us."""
import re
from decimal import Decimal

# canonical name -> (family, size relative to the family's base unit)
_CANON = {
    "kg": ("weight", Decimal(1000)),
    "gm": ("weight", Decimal(1)),
    "l": ("volume", Decimal(1000)),
    "ml": ("volume", Decimal(1)),
    "piece": ("piece", Decimal(1)),
    "bundle": ("bundle", Decimal(1)),
    "dozen": ("dozen", Decimal(1)),
    "punnet": ("punnet", Decimal(1)),
}

_ALIASES = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg", "किलो": "kg",
    "g": "gm", "gm": "gm", "gms": "gm", "gram": "gm", "grams": "gm", "grm": "gm", "ग्राम": "gm",
    "l": "l", "lt": "l", "ltr": "l", "ltrs": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l",
    "ml": "ml", "millilitre": "ml", "milliliter": "ml",
    "pc": "piece", "pcs": "piece", "piece": "piece", "pieces": "piece", "nos": "piece", "no": "piece",
    "unit": "piece", "units": "piece", "each": "piece", "ea": "piece",
    "bunch": "bundle", "bunches": "bundle", "bundle": "bundle", "bundles": "bundle",
    "dozen": "dozen", "doz": "dozen",
    "punnet": "punnet", "punnets": "punnet",
}

UNIT_PATTERN = "|".join(sorted((re.escape(a) for a in _ALIASES if a.isascii()), key=len, reverse=True))


def canon_unit(raw):
    """'KGs ' -> 'kg'. Returns None when the unit is blank or not recognised."""
    if raw is None:
        return None
    key = str(raw).strip().lower().rstrip(".")
    return _ALIASES.get(key)


def family(unit):
    return _CANON[unit][0] if unit in _CANON else None


def factor(unit):
    return _CANON[unit][1] if unit in _CANON else None


def same_family(a, b):
    fa, fb = family(a), family(b)
    return fa is not None and fa == fb


def amount_in(unit_from, qty, unit_to):
    """Convert qty of unit_from into unit_to (same family only)."""
    if not same_family(unit_from, unit_to):
        return None
    return qty * factor(unit_from) / factor(unit_to)
