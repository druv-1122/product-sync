import json
import sys
import tempfile
from pathlib import Path

from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sample_data"))

import build_samples  # noqa: E402
from product_sync.config import load_config  # noqa: E402
from product_sync.engine import process  # noqa: E402
from product_sync.matcher import Matcher  # noqa: E402
from product_sync.sheets import read_catalogue, read_farmer  # noqa: E402
from product_sync.textnorm import Normalizer  # noqa: E402


def tmpdir():
    return Path(tempfile.mkdtemp(prefix="psync_"))


def make_config(tmp, **overrides):
    """Writes a config override file in tmp (so aliases/ledger/logs stay inside tmp) and returns its path."""
    path = tmp / "config.json"
    path.write_text(json.dumps(overrides), encoding="utf-8")
    return path


def catalogue(tmp, name="catalogue.xlsx"):
    p = tmp / name
    build_samples.build_catalogue(p)
    return p


def farmer(tmp, rows, header=("Product name", "Product Category", "Ordered Quantity", "Delivered Qnty",
                              "Unit", "Sale Price", "MRP"), name="farmer.xlsx", title_rows=0):
    wb = Workbook()
    ws = wb.active
    ws.title = "Extract"
    for i in range(title_rows):
        ws.append([f"report title line {i}"])
    ws.append(list(header))
    for r in rows:
        ws.append(list(r))
    p = tmp / name
    wb.save(p)
    return p


PACK_HEADER = ("Product name", "Product Category", "Ordered Quantity", "Delivered Qnty", "Unit",
               "Pack Size", "Count of Pack", "Sale Price", "MRP")


def add_catalogue_rows(path, rows):
    """rows: (product_id, name, child, item_code, price, mrp, stock, qty, unit, type, sub-category)"""
    wb = load_workbook(path)
    ws = wb.active
    for pid, name, child, code, price, mrp, stock, qty, unit, typ, sub in rows:
        ws.append([pid, name, child, code, price, mrp, stock, qty, unit, typ, "Veggies & Fruits", sub,
                   "Sudh Desi", "Enabled"])
    wb.save(path)


class Env:
    """Parsed catalogue + matcher + settings, for tests that skip the CLI."""
    def __init__(self, cfg_over=None, tmp=None, extra_rows=None):
        self.tmp = tmp or tmpdir()
        cfgp = make_config(self.tmp, **(cfg_over or {}))
        self.cfg = load_config(cfgp)
        m = self.cfg["matching"]
        self.norm = Normalizer(m["noise_words"], m["noise_phrases"], m["synonyms"])
        cat_path = catalogue(self.tmp)
        if extra_rows:
            add_catalogue_rows(cat_path, extra_rows)
        self.cat = read_catalogue(cat_path, self.cfg, self.norm)
        self.matcher = Matcher(self.cat.rows, self.cfg)

    def run(self, rows, **kw):
        fp = farmer(self.tmp, rows, name=f"f{len(list(self.tmp.iterdir()))}.xlsx", **kw)
        lines, warns = read_farmer(fp, self.cfg, self.norm)
        self.warns = warns
        return process(self.cat.rows, lines, self.cfg, self.matcher)

    def row(self, key):
        return next(r for r in self.cat.rows if r.key == str(key))


def cell(path, key_col_value, header, sheet=None):
    """Reads one value from a workbook by item_code and header name."""
    wb = load_workbook(path)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    heads = [c.value for c in ws[1]]
    ci, ki = heads.index(header), heads.index("item_code")
    for row in ws.iter_rows(min_row=2, values_only=True):
        if str(row[ki]) == str(key_col_value):
            return row[ci]
    raise KeyError(key_col_value)
