from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Optional

from .textnorm import NameProfile


@dataclass
class CatalogRow:
    excel_row: int
    key: str                      # item_code (or product_id) - what humans use to point at this row
    product_id: str
    item_code: str
    name: str
    child_name: str
    sale_price: Optional[Decimal]
    mrp: Optional[Decimal]
    stock: Optional[Decimal]
    pack_qty: Optional[Decimal]
    unit: Optional[str]           # canonical unit, None if unknown
    unit_raw: str
    category: str
    profile: NameProfile
    warnings: List[str] = field(default_factory=list)
    unknown_formula: set = field(default_factory=set)   # formula cells with no cached value

    @property
    def pack_label(self):
        qty = "" if self.pack_qty is None else f"{self.pack_qty.normalize():f}"
        return f"{qty} {self.unit_raw}".strip()


@dataclass
class FarmerLine:
    sheet: str
    src_row: int
    name: str
    category: str
    ordered: Optional[Decimal]
    delivered: Optional[Decimal]
    unit: Optional[str]
    unit_raw: str
    sale_price: Optional[Decimal]
    mrp: Optional[Decimal]
    profile: NameProfile
    warnings: List[str] = field(default_factory=list)
    pack_size: Optional[Decimal] = None     # size of one pack, in `unit` (0.25 with unit kg = 250 g pack)
    pack_count: Optional[Decimal] = None    # number of packs delivered, if the file says so

    @property
    def where(self):
        return f"{self.sheet}!row {self.src_row}"


@dataclass
class Candidate:
    row: CatalogRow
    score: float
    note: str = ""


@dataclass
class MatchResult:
    status: str                       # MATCHED | REVIEW | UNMATCHED
    row: Optional[CatalogRow] = None
    score: float = 0.0
    method: str = ""
    reason: str = ""
    candidates: List[Candidate] = field(default_factory=list)
    suggestion: Optional[CatalogRow] = None


@dataclass
class Change:
    row: CatalogRow
    field: str                        # 'sale_price' | 'mrp' | 'stock'
    old: Optional[Decimal]
    new: Decimal
    farmer_rows: str


@dataclass
class Outcome:
    line: FarmerLine
    status: str                       # UPDATED | PARTIAL | REVIEW | UNMATCHED | SKIPPED
    match: MatchResult
    reason: str = ""
    target: Optional[CatalogRow] = None
    changes: List[Change] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)   # non-blocking observations
    ai_suggestion: str = ""
