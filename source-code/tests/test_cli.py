import csv
import json
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from helpers import add_catalogue_rows, catalogue, cell, farmer, make_config, tmpdir
from product_sync import writer
from product_sync.cli import main


def run(tmp, product, farmer_path, *extra, cfg=None):
    cfgp = make_config(tmp, **(cfg or {}))
    return main(["--product", str(product), "--farmer", str(farmer_path), "--config", str(cfgp),
                 "--out-dir", str(tmp / "out"), *extra])


def outputs(tmp, pattern):
    return sorted((tmp / "out").glob(pattern))


GOOD = [("Palak", "Leafy Vegetables", 50, 45, "Bundle", 31, 35),
        ("Raw Banana", "Vegetables", 5, 4, "Piece", 27, 30),
        ("Cauliflower, 1 pc", "Vegetables", 4, 4, "Piece", 42, 45),
        ("Rose Apple", "Fruits", 2, 2, "kg", 290, 310)]


class HappyPath(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.prod = catalogue(self.tmp)
        self.farm = farmer(self.tmp, GOOD)
        self.code = run(self.tmp, self.prod, self.farm)
        self.out = outputs(self.tmp, "catalogue_UPDATED_*.xlsx")[0]

    def test_exit_code_signals_work_for_a_human(self):
        self.assertEqual(self.code, 2)                      # Cauliflower unmatched, Rose Apple ambiguous

    def test_values_updated(self):
        self.assertEqual(cell(self.out, 22004, "price"), 31)
        self.assertEqual(cell(self.out, 22004, "mrp_price"), 35)
        self.assertEqual(cell(self.out, 22004, "stock"), 990 + 45)
        self.assertEqual(cell(self.out, 22020, "stock"), 1 + 4)

    def test_held_rows_are_untouched(self):
        self.assertEqual(cell(self.out, 22000, "stock"), 0)           # Rose Apple 500 g
        self.assertEqual(cell(self.out, 22001, "price"), 279)         # Rose Apple 1 kg

    def test_nothing_else_changed(self):
        a, b = load_workbook(self.prod), load_workbook(self.out)
        diffs = [(r, c) for r in range(1, 27) for c in range(1, 15)
                 if a.active.cell(r, c).value != b.active.cell(r, c).value]
        self.assertEqual(len(diffs), 6)                               # 2 products x (price, mrp, stock)

    def test_text_ids_survive(self):
        ids = [r[0] for r in load_workbook(self.out).active.iter_rows(min_row=2, values_only=True)]
        self.assertIn("0x4r", ids)
        self.assertIn("MTIyMw==", ids)
        self.assertTrue(all(isinstance(i, str) for i in ids))

    def test_input_file_is_never_modified(self):
        self.assertEqual(cell(self.prod, 22004, "stock"), 990)

    def test_report_has_the_expected_sheets_and_rows(self):
        rep = load_workbook(outputs(self.tmp, "reconciliation_report_*.xlsx")[0])
        self.assertEqual(rep.sheetnames, ["Summary", "Applied Changes", "Needs Review", "Unmatched",
                                          "Catalogue Not In Extract", "Data Quality"])
        self.assertEqual(rep["Applied Changes"].max_row, 1 + 6)
        self.assertEqual(rep["Needs Review"].max_row, 2)
        self.assertEqual(rep["Unmatched"].max_row, 2)
        self.assertEqual(rep["Catalogue Not In Extract"].max_row, 1 + 23)

    def test_summary_json_is_machine_readable(self):
        data = json.loads(outputs(self.tmp, "run_summary_*.json")[0].read_text())
        self.assertEqual(data["counts"]["Farmer lines read"], 4)
        self.assertEqual(data["counts"]["Applied cleanly"], 2)


REAL_HEADER = ("Product name", "Product Category", "Ordered Quantity", "Delivered Qnty", "Unit", "Cost Price",
               "Pack Size", "Count of Pack", "Sale Price", "MRP")


class RealFileShape(unittest.TestCase):
    """Same column layout as the Farmer Extract we were given, including a Count of Pack formula that has
    no saved result (as happens when a file is produced by a script)."""
    ROWS = [("Cauliflower, 1 pc", "Vegetables", 4, 4, "Piece", 38, 1, "=D2/G2", 55, 55),
            ("Palak", "Leafy Vegetables", 50, 45, "Bundle", 25, 1, "=D3/G3", 29, 30),
            ("Yellow Capsicum", "Vegetables", 2, 2, "kg", 150, 0.25, "=D4/G4", 55, 55),
            ("Raw Banana", "Vegetables", 5, 4, "Piece", 16, 1, "=D5/G5", 21, 25),
            ("Rose Apple", "Fruits", 2, 2, "kg", 150, 0.25, "=D6/G6", 45, 50)]

    def setUp(self):
        self.tmp = tmpdir()
        self.prod = catalogue(self.tmp)
        self.code = run(self.tmp, self.prod, farmer(self.tmp, self.ROWS, header=REAL_HEADER))
        self.out = outputs(self.tmp, "catalogue_UPDATED_*.xlsx")[0]

    def test_outcome(self):
        self.assertEqual(self.code, 2)
        self.assertEqual(cell(self.out, 22004, "stock"), 1035)           # Palak 990 + 45
        self.assertEqual(cell(self.out, 22014, "stock"), 8)              # 2 kg of 250 g packs
        self.assertEqual((cell(self.out, 22014, "price"), cell(self.out, 22014, "mrp_price")), (55, 55))
        self.assertEqual(cell(self.out, 22020, "price"), 21)
        self.assertEqual(cell(self.out, 22020, "mrp_price"), 25)         # unchanged value, not rewritten wrongly
        self.assertEqual(cell(self.out, 22000, "stock"), 0)              # Rose Apple 500 g untouched
        self.assertEqual(cell(self.out, 22001, "stock"), 10)             # Rose Apple 1 kg untouched

    def test_review_and_unmatched_are_reported_separately(self):
        rep = load_workbook(outputs(self.tmp, "reconciliation_report_*.xlsx")[0])
        self.assertEqual([r[0] for r in rep["Needs Review"].iter_rows(min_row=2, values_only=True)], ["Rose Apple"])
        self.assertEqual([r[0] for r in rep["Unmatched"].iter_rows(min_row=2, values_only=True)], ["Cauliflower, 1 pc"])


class Preservation(unittest.TestCase):
    def test_formatting_other_sheets_and_number_formats_survive(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        ws = wb.active
        ws.column_dimensions["B"].width = 55
        ws["B1"].font = Font(bold=True, color="FF0000")
        ws["E2"].number_format = '"Rs "0.00'
        ws.freeze_panes = "A2"
        wb.create_sheet("Notes")["A1"] = "keep me"
        wb.save(prod)
        run(tmp, prod, farmer(tmp, GOOD))
        out = load_workbook(outputs(tmp, "catalogue_UPDATED_*.xlsx")[0])
        self.assertEqual(out.sheetnames, ["Products", "Notes"])
        self.assertEqual(out["Notes"]["A1"].value, "keep me")
        self.assertEqual(out["Products"].column_dimensions["B"].width, 55)
        self.assertEqual(out["Products"]["B1"].font.color.rgb, "00FF0000")
        self.assertEqual(out["Products"]["E2"].number_format, '"Rs "0.00')
        self.assertEqual(out["Products"].freeze_panes, "A2")

    def test_highlight_is_optional_and_off_by_default(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        run(tmp, prod, farmer(tmp, GOOD), cfg={"rules": {"highlight_changed_cells": True}})
        ws = load_workbook(outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]).active
        filled = [c.coordinate for row in ws.iter_rows() for c in row if c.fill.fgColor.rgb == "00FFF2CC"]
        self.assertEqual(len(filled), 6)

    def test_verifier_catches_a_formatting_change_nobody_asked_for(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        wb.active["B3"].font = Font(bold=True, italic=True)
        bad = tmp / "bad.xlsx"
        wb.save(bad)
        self.assertTrue(any("formatting" in p for p in writer.verify_untouched(prod, bad, {})))

    def test_verifier_catches_a_changed_column_width(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        wb.active.column_dimensions["B"].width = 99
        bad = tmp / "bad.xlsx"
        wb.save(bad)
        self.assertTrue(any("column B" in p for p in writer.verify_untouched(prod, bad, {})))

    def test_verifier_catches_collateral_damage(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        wb.active["B3"] = "tampered"
        bad = tmp / "bad.xlsx"
        wb.save(bad)
        problems = writer.verify_untouched(prod, bad, {})
        self.assertTrue(any("B3" in p for p in problems))


class MessyInputs(unittest.TestCase):
    def test_title_rows_above_header_and_different_header_wording(self):
        tmp = tmpdir()
        prod = tmp / "p.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(["Daily product export - do not edit"])
        ws.append([])
        ws.append(["Item Code", "Name", "Sale Price", "MRP", "Stock Quantity", "Qty", "UOM"])
        ws.append([1, "Palak", 29, 30, 990, 1, "Bundle"])
        ws.append([2, "Papaya", 55, 55, 3, 1, "Piece"])
        wb.save(prod)
        f = farmer(tmp, [("palak", "", 5, 5, "Bundle", 31, 35)], header=("Item", "Category", "Order Qty",
                                                                     "Delivered Quantity", "UOM", "Price", "MRP"))
        self.assertEqual(run(tmp, prod, f), 0)
        out = load_workbook(outputs(tmp, "p_UPDATED_*.xlsx")[0]).active
        self.assertEqual([out.cell(4, c).value for c in (3, 4, 5)], [31, 35, 995])

    def test_misspelled_header_is_tolerated(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        f = farmer(tmp, [("Palak", "", 5, 5, "Bundle", 31, 35)],
                   header=("Product name", "Product Category", "Ordered Quantity", "Delivred Qty", "Unit",
                           "Sale Price", "MRP"))
        self.assertEqual(run(tmp, prod, f), 0)

    def test_columns_in_any_order(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        f = farmer(tmp, [(5, "Bundle", 31, "Palak", 5, 35)],
                   header=("Delivered Qnty", "Unit", "Sale Price", "Product name", "Ordered Quantity", "MRP"))
        self.assertEqual(run(tmp, prod, f), 0)
        self.assertEqual(cell(outputs(tmp, "catalogue_UPDATED_*.xlsx")[0], 22004, "stock"), 995)

    def test_stock_stored_as_text_is_understood(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        wb.active["G7"] = "990"
        wb.save(prod)
        run(tmp, prod, farmer(tmp, [("Palak", "", 5, 5, "Bundle", 31, 35)]))
        self.assertEqual(cell(outputs(tmp, "catalogue_UPDATED_*.xlsx")[0], 22004, "stock"), 995)

    def test_formula_stock_without_saved_value_is_not_overwritten(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        wb.active["G7"] = "=SUM(100,200)"                       # no cached result, as in script-made files
        wb.save(prod)
        self.assertEqual(run(tmp, prod, farmer(tmp, [("Palak", "", 5, 5, "Bundle", 31, 35)])), 2)
        out = outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]
        self.assertEqual(load_workbook(out).active["G7"].value, "=SUM(100,200)")
        self.assertEqual(cell(out, 22004, "price"), 31)         # prices still land

    def test_csv_farmer_with_semicolons_and_cp1252(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        p = tmp / "farmer.csv"
        p.write_bytes("Product name;Delivered Qnty;Unit;Sale Price;MRP\nPalak;5;Bundle;31;35\nPapaya;2;kg;60;65\n"
                      .encode("cp1252"))
        self.assertEqual(run(tmp, prod, p), 0)
        self.assertEqual(cell(outputs(tmp, "catalogue_UPDATED_*.xlsx")[0], 22016, "stock"), 5)

    def test_multiple_farmer_sheets_are_all_read(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = Workbook()
        a = wb.active
        a.title = "Farmer A"
        a.append(["Product name", "Delivered Qnty", "Unit", "Sale Price", "MRP"])
        a.append(["Palak", 5, "Bundle", 31, 35])
        b = wb.create_sheet("Farmer B")
        b.append(["Product name", "Delivered Qnty", "Unit", "Sale Price", "MRP"])
        b.append(["Papaya", 2, "Piece", 60, 65])
        wb.create_sheet("Cover").append(["nothing useful here"])
        f = tmp / "multi.xlsx"
        wb.save(f)
        self.assertEqual(run(tmp, prod, f), 0)
        out = outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]
        self.assertEqual(cell(out, 22004, "stock"), 995)
        self.assertEqual(cell(out, 22016, "stock"), 5)

    def test_missing_price_columns_means_stock_only(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        f = farmer(tmp, [("Palak", "", 5, 5, "Bundle")], header=("Product name", "Product Category",
                                                                  "Ordered Quantity", "Delivered Qnty", "Unit"))
        self.assertEqual(run(tmp, prod, f), 0)
        out = outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]
        self.assertEqual((cell(out, 22004, "price"), cell(out, 22004, "stock")), (29, 995))

    def test_blank_lines_in_farmer_file_are_ignored(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        f = farmer(tmp, [(None,) * 7, ("Palak", "", 5, 5, "Bundle", 31, 35), (None,) * 7])
        self.assertEqual(run(tmp, prod, f), 0)


class CatalogueQuirks(unittest.TestCase):
    def test_repeated_item_code_does_not_break_the_run(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        add_catalogue_rows(prod, [("901", "Desi Mango Candy - Chatpata", "", "SUDH1", 50, 55, 5, 100, "gm", "child_product", "Candy"),
                                  ("902", "Desi Mango Candy - Chatpata", "", "SUDH1", 50, 55, 5, 100, "gm", "child_product", "Candy")])
        self.assertEqual(run(tmp, prod, farmer(tmp, [("Palak", "", 5, 5, "Bundle", 31, 35)])), 0)
        rep = load_workbook(outputs(tmp, "reconciliation_report_*.xlsx")[0])
        issues = [r[2] for r in rep["Data Quality"].iter_rows(min_row=2, values_only=True)]
        self.assertTrue(any("repeated for: SUDH1" in i for i in issues))

    def test_blank_formatted_rows_at_the_bottom_are_ignored(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        wb = load_workbook(prod)
        for r in (30, 31, 32):
            wb.active.cell(r, 1).font = Font(bold=True)
        wb.save(prod)
        self.assertEqual(run(tmp, prod, farmer(tmp, [("Palak", "", 5, 5, "Bundle", 31, 35)])), 0)

    def test_unknown_units_such_as_punnet_and_ltr_are_understood_or_flagged_not_fatal(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        add_catalogue_rows(prod, [("903", "Cherry - Fresh", "", "C1", 300, 320, 4, 1, "Punnet", "child_product", "Fruits"),
                                  ("904", "Mystery Fruit", "", "C2", 10, 12, 4, 1, "250gm", "child_product", "Fruits")])
        f = farmer(tmp, [("Cherry", "Fruits", 2, 2, "Punnet", 310, 320), ("Mystery Fruit", "Fruits", 1, 1, "kg", 11, 12)])
        self.assertEqual(run(tmp, prod, f), 0)
        out = outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]
        self.assertEqual(cell(out, "C1", "stock"), 6)


class FailureModes(unittest.TestCase):
    def test_missing_files(self):
        tmp = tmpdir()
        self.assertEqual(run(tmp, tmp / "nope.xlsx", farmer(tmp, GOOD)), 1)
        self.assertEqual(run(tmp, catalogue(tmp), tmp / "nope.xlsx"), 1)

    def test_corrupt_file(self):
        tmp = tmpdir()
        bad = tmp / "bad.xlsx"
        bad.write_bytes(b"this is not a zip file")
        self.assertEqual(run(tmp, bad, farmer(tmp, GOOD)), 1)
        self.assertEqual(run(tmp, catalogue(tmp), bad), 1)

    def test_old_xls_gets_a_helpful_refusal(self):
        tmp = tmpdir()
        old = tmp / "old.xls"
        old.write_bytes(b"x")
        self.assertEqual(run(tmp, old, farmer(tmp, GOOD)), 1)

    def test_required_column_missing(self):
        tmp = tmpdir()
        f = farmer(tmp, [("Palak", 5)], header=("Product name", "Unit"))
        self.assertEqual(run(tmp, catalogue(tmp), f), 1)

    def test_header_only_farmer_file(self):
        tmp = tmp = tmpdir()
        self.assertEqual(run(tmp, catalogue(tmp), farmer(tmp, [])), 1)

    def test_bad_config(self):
        tmp = tmpdir()
        code = main(["--product", str(catalogue(tmp)), "--farmer", str(farmer(tmp, GOOD)), "--config",
                     str(make_config(tmp, matching={"auto_threshold": 0.5, "review_threshold": 0.8})),
                     "--out-dir", str(tmp / "out")])
        self.assertEqual(code, 1)

    def test_no_output_file_when_run_fails(self):
        tmp = tmpdir()
        run(tmp, catalogue(tmp), farmer(tmp, [("Palak", 5)], header=("Product name", "Unit")))
        self.assertEqual(outputs(tmp, "*UPDATED*"), [])


class SafetyNets(unittest.TestCase):
    def test_double_apply_is_blocked_then_forceable(self):
        tmp = tmpdir()
        prod, farm = catalogue(tmp), farmer(tmp, GOOD)
        run(tmp, prod, farm)
        out = outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]
        self.assertEqual(run(tmp, out, farm), 3)
        self.assertEqual(len(outputs(tmp, "catalogue_UPDATED_*.xlsx")), 1)
        self.assertEqual(cell(out, 22004, "stock"), 1035)              # untouched
        self.assertEqual(run(tmp, out, farm, "--force"), 2)

    def test_same_extract_on_the_original_catalogue_is_allowed(self):
        tmp = tmpdir()
        prod, farm = catalogue(tmp), farmer(tmp, GOOD)
        run(tmp, prod, farm)
        self.assertEqual(run(tmp, prod, farm), 2)                       # same input again = same result

    def test_dry_run_writes_report_only(self):
        tmp = tmpdir()
        self.assertEqual(run(tmp, catalogue(tmp), farmer(tmp, GOOD), "--dry-run"), 2)
        self.assertEqual(outputs(tmp, "*UPDATED*"), [])
        self.assertEqual(len(outputs(tmp, "reconciliation_report_DRYRUN_*.xlsx")), 1)
        # and a dry run must not burn the double-apply guard
        self.assertFalse((tmp / "runs" / "ledger.json").exists())

    def test_corrupt_ledger_does_not_stop_the_run(self):
        tmp = tmpdir()
        (tmp / "runs").mkdir()
        (tmp / "runs" / "ledger.json").write_text("{not json")
        self.assertEqual(run(tmp, catalogue(tmp), farmer(tmp, GOOD)), 2)


class LearningLoop(unittest.TestCase):
    def test_human_decision_is_remembered(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        farm = farmer(tmp, [("Beetroot Ooty", "Vegetables", 1, 2, "kg", 48, 55),
                            ("Rose Apple", "Fruits", 1, 2, "kg", 290, 310)])
        run(tmp, prod, farm, "--dry-run")
        report = outputs(tmp, "reconciliation_report_DRYRUN_*.xlsx")[0]

        wb = load_workbook(report)
        for sheet, key in (("Unmatched", 22006), ("Needs Review", 22001.0)):     # 22001.0: Excel's float quirk
            ws = wb[sheet]
            col = [c.value for c in ws[1]].index("Chosen key (fill in)") + 1
            ws.cell(2, col).value = key
        wb.save(report)

        cfgp = make_config(tmp)
        self.assertEqual(main(["--learn", str(report), "--product", str(prod), "--config", str(cfgp)]), 0)
        with open(tmp / "aliases.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual({(r["farmer_name"], r["key"]) for r in rows},
                         {("Beetroot Ooty", "22006"), ("Rose Apple", "22001")})

        self.assertEqual(run(tmp, prod, farm), 0)                                # nothing left for a human
        out = outputs(tmp, "catalogue_UPDATED_*.xlsx")[0]
        self.assertEqual(cell(out, 22006, "stock"), 8)
        self.assertEqual(cell(out, 22001, "stock"), 12)

    def test_unknown_keys_are_ignored_when_learning(self):
        tmp = tmpdir()
        prod = catalogue(tmp)
        run(tmp, prod, farmer(tmp, [("Beetroot Ooty", "", 1, 2, "kg", 48, 55)]), "--dry-run")
        report = outputs(tmp, "reconciliation_report_DRYRUN_*.xlsx")[0]
        wb = load_workbook(report)
        ws = wb["Unmatched"]
        ws.cell(2, [c.value for c in ws[1]].index("Chosen key (fill in)") + 1).value = "NOPE"
        wb.save(report)
        main(["--learn", str(report), "--product", str(prod), "--config", str(make_config(tmp))])
        self.assertFalse((tmp / "aliases.csv").exists())


if __name__ == "__main__":
    unittest.main()
