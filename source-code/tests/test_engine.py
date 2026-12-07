import unittest
from decimal import Decimal as D

from helpers import PACK_HEADER, Env


def only(outcomes):
    assert len(outcomes) == 1, outcomes
    return outcomes[0]


def fields(o):
    return {c.field: (c.old, c.new) for c in o.changes}


class CoreRules(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def test_overwrite_prices_and_add_stock(self):
        o = only(self.env.run([("Palak", "Leafy Vegetables", 50, 45, "Bundle", 31, 35)]))
        self.assertEqual(o.status, "UPDATED")
        self.assertEqual(fields(o), {"sale_price": (D(29), D(31)), "mrp": (D(30), D(35)), "stock": (D(990), D(1035))})

    def test_fractional_delivery(self):
        env = Env()
        o = only(env.run([("Papaya", "Fruits", 5, "1.5", "kg", 60, 65)]))
        self.assertEqual(fields(o)["stock"], (D(3), D("4.5")))

    def test_prices_equal_to_current_are_not_reported_as_changes(self):
        o = only(self.env.run([("Palak", "", 1, 1, "Bundle", 29, 30)]))
        self.assertEqual(set(fields(o)), {"stock"})
        self.assertTrue(any("already" in n for n in o.notes))

    def test_zero_delivery_still_updates_prices_but_not_stock(self):
        o = only(self.env.run([("Palak", "", 5, 0, "Bundle", 40, 45)]))
        self.assertEqual(set(fields(o)), {"sale_price", "mrp"})
        self.assertEqual(o.status, "UPDATED")

    def test_price_rounded_to_two_decimals(self):
        o = only(self.env.run([("Palak", "", 1, 1, "Bundle", "30.555", 40)]))
        self.assertEqual(fields(o)["sale_price"][1], D("30.56"))

    def test_over_delivery_is_noted(self):
        o = only(self.env.run([("Palak", "", 10, 12, "Bundle", 30, 35)]))
        self.assertTrue(any("more than ordered" in n for n in o.notes))


class MissingAndBadValues(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def test_blank_price_keeps_existing_price(self):
        o = only(self.env.run([("Palak", "", 1, 2, "Bundle", None, None)]))
        self.assertEqual(set(fields(o)), {"stock"})
        self.assertEqual(o.status, "UPDATED")
        self.assertTrue(any("existing sale price kept" in n for n in o.notes))

    def test_only_mrp_given(self):
        o = only(self.env.run([("Palak", "", 1, 2, "Bundle", None, 40)]))
        self.assertEqual(set(fields(o)), {"mrp", "stock"})

    def test_blank_delivered_is_flagged_and_stock_untouched(self):
        o = only(self.env.run([("Palak", "", 5, None, "Bundle", 31, 35)]))
        self.assertEqual(o.status, "PARTIAL")
        self.assertEqual(set(fields(o)), {"sale_price", "mrp"})
        self.assertIn("delivered quantity", o.reason)

    def test_text_in_delivered_is_flagged(self):
        o = only(self.env.run([("Palak", "", 5, "three", "Bundle", 31, 35)]))
        self.assertEqual(o.status, "PARTIAL")
        self.assertNotIn("stock", fields(o))

    def test_negative_delivery_is_held(self):
        o = only(self.env.run([("Palak", "", 5, -2, "Bundle", 31, 35)]))
        self.assertEqual(o.status, "PARTIAL")
        self.assertIn("negative", o.reason)
        self.assertNotIn("stock", fields(o))

    def test_zero_or_negative_price_is_not_applied(self):
        o = only(self.env.run([("Palak", "", 5, 5, "Bundle", 0, 35)]))
        self.assertEqual(o.status, "PARTIAL")
        self.assertNotIn("sale_price", fields(o))
        self.assertIn("mrp", fields(o))

    def test_sale_price_above_mrp_holds_both_prices_but_stock_still_lands(self):
        o = only(self.env.run([("Palak", "", 5, 5, "Bundle", 50, 35)]))
        self.assertEqual(o.status, "PARTIAL")
        self.assertEqual(set(fields(o)), {"stock"})
        self.assertIn("above MRP", o.reason)

    def test_new_sale_price_above_existing_mrp_when_only_sale_given(self):
        o = only(self.env.run([("Palak", "", 5, 5, "Bundle", 99, None)]))   # existing MRP is 30
        self.assertEqual(o.status, "PARTIAL")
        self.assertNotIn("sale_price", fields(o))

    def test_messy_number_formats_are_understood(self):
        o = only(self.env.run([("Palak", "", "5", "1,000", "Bundle", "₹31/-", "Rs. 35")]))
        self.assertEqual(fields(o)["stock"], (D(990), D(1990)))
        self.assertEqual(fields(o)["sale_price"][1], D(31))

    def test_unknown_unit_is_a_note_not_a_failure(self):
        o = only(self.env.run([("Palak", "", 5, 5, "crate", 31, 35)]))
        self.assertEqual(o.status, "UPDATED")
        self.assertTrue(any("not recognised" in n for n in o.notes))

    def test_row_with_values_but_no_name_is_skipped_and_reported(self):
        o = only(self.env.run([(None, "", 5, 5, "kg", 31, 35)]))
        self.assertEqual(o.status, "SKIPPED")

    def test_blank_catalogue_stock_counts_as_zero(self):
        self.env.row(22004).stock = None
        o = only(self.env.run([("Palak", "", 5, 5, "Bundle", None, None)]))
        self.assertEqual(fields(o)["stock"], (None, D(5)))
        self.assertTrue(any("counted as 0" in n for n in o.notes))

    def test_blank_catalogue_stock_can_be_made_strict(self):
        env = Env({"rules": {"treat_blank_catalogue_stock_as_zero": False}})
        env.row(22004).stock = None
        o = only(env.run([("Palak", "", 5, 5, "Bundle", None, None)]))
        self.assertEqual(o.status, "REVIEW")


class DuplicatesAndConflicts(unittest.TestCase):
    def test_two_lines_same_product_different_prices_are_held(self):
        env = Env()
        out = env.run([("Palak", "", 5, 5, "Bundle", 31, 35), ("Spinach", "", 5, 3, "Bundle", 33, 35)])
        self.assertEqual([o.status for o in out], ["REVIEW", "REVIEW"])
        self.assertTrue(all(not o.changes for o in out))

    def test_identical_lines_are_not_double_counted(self):
        env = Env()
        row = ("Palak", "", 5, 5, "Bundle", 31, 35)
        out = env.run([row, row])
        self.assertEqual([o.status for o in out], ["REVIEW", "REVIEW"])
        self.assertIn("double entry", out[0].reason)

    def test_identical_lines_can_be_summed_if_configured(self):
        env = Env({"rules": {"duplicate_lines_policy": "sum"}})
        row = ("Palak", "", 5, 5, "Bundle", 31, 35)
        out = env.run([row, row])
        self.assertEqual(fields(out[0])["stock"], (D(990), D(1000)))
        self.assertEqual(out[1].changes, [])             # recorded once, not twice

    def test_different_deliveries_same_prices_are_combined(self):
        env = Env()
        out = env.run([("Palak", "", 5, 5, "Bundle", 31, 35), ("Spinach", "", 5, 3, "Bundle", 31, 35)])
        self.assertEqual(fields(out[0])["stock"], (D(990), D(998)))
        self.assertEqual([o.status for o in out], ["UPDATED", "UPDATED"])


class Units(unittest.TestCase):
    def test_family_mismatch_is_warned_but_applied_by_default(self):
        env = Env()
        o = only(env.run([("Papaya", "", 5, 5, "kg", 60, 65)]))          # catalogue sells by Piece
        self.assertEqual(o.status, "UPDATED")
        self.assertEqual(fields(o)["stock"], (D(3), D(8)))
        self.assertTrue(any("unit mismatch" in n for n in o.notes))

    def test_family_mismatch_can_block(self):
        env = Env({"rules": {"unit_mismatch_policy": "review"}})
        o = only(env.run([("Papaya", "", 5, 5, "kg", 60, 65)]))
        self.assertEqual(o.status, "REVIEW")
        self.assertEqual(o.changes, [])

    def test_piece_vs_bundle_is_a_mismatch(self):
        env = Env()
        o = only(env.run([("Palak", "", 5, 5, "Piece", 31, 35)]))
        self.assertTrue(any("unit mismatch" in n for n in o.notes))

    def test_pack_mismatch_is_noted_in_literal_mode(self):
        env = Env()
        o = only(env.run([("Sapota 500 gm", "", 3, 3, "kg", 100, 110)]))
        self.assertEqual(fields(o)["stock"], (D(0), D(3)))                # literal: +3
        self.assertTrue(any("one catalogue pack is 0.5 kg" in n for n in o.notes))



class FarmerPackColumns(unittest.TestCase):
    """The real farmer file has Pack Size and Count of Pack; prices are per pack, stock counts packs."""

    @staticmethod
    def run_rows(env, rows):
        return env.run(rows, header=PACK_HEADER)

    def test_stock_rises_by_count_of_pack_and_prices_are_written_as_given(self):
        env = Env()
        o = only(self.run_rows(env, [("Yellow Capsicum", "Vegetables", 2, 2, "kg", 0.25, 8, 55, 55)]))
        self.assertEqual(o.status, "UPDATED")
        self.assertEqual(o.target.key, "22014")                      # the 250 g row, found through Pack Size
        self.assertEqual(fields(o), {"sale_price": (D(69), D(55)), "mrp": (D(70), D(55)), "stock": (D(0), D(8))})

    def test_pack_count_is_derived_when_the_column_is_blank(self):
        env = Env()
        o = only(self.run_rows(env, [("Yellow Capsicum", "", 2, 2, "kg", 0.25, None, 55, 55)]))
        self.assertEqual(fields(o)["stock"], (D(0), D(8)))
        self.assertTrue(any("2 kg / 0.25 kg pack" in n for n in o.notes))

    def test_count_that_contradicts_delivered_over_pack_size_holds_stock_only(self):
        env = Env()
        o = only(self.run_rows(env, [("Yellow Capsicum", "", 2, 2, "kg", 0.25, 5, 55, 55)]))
        self.assertEqual(o.status, "PARTIAL")
        self.assertNotIn("stock", fields(o))
        self.assertIn("sale_price", fields(o))
        self.assertIn("does not equal", o.reason)

    def test_pack_that_the_catalogue_does_not_have_is_held_not_redirected(self):
        env = Env()
        o = only(self.run_rows(env, [("Rose Apple", "Fruits", 2, 2, "kg", 0.25, 8, 45, 50)]))
        self.assertEqual(o.status, "REVIEW")
        self.assertIn("no 0.25 kg pack", o.reason)
        self.assertEqual(o.changes, [])

    def test_pack_size_picks_the_right_sibling(self):
        env = Env()
        o = only(self.run_rows(env, [("Rose Apple", "Fruits", 2, 2, "kg", 0.5, 4, 150, 160)]))
        self.assertEqual((o.status, o.target.key), ("UPDATED", "22000"))
        self.assertEqual(fields(o)["stock"], (D(0), D(4)))

    def test_single_row_product_with_a_different_pack_is_not_overwritten(self):
        env = Env()                                                    # Thai Guava exists only as 500 g
        o = only(self.run_rows(env, [("Thai Guava", "", 2, 2, "kg", 0.25, 8, 55, 60)]))
        self.assertEqual(o.status, "REVIEW")

    def test_piece_and_bundle_lines_work_with_pack_size_one(self):
        env = Env()
        out = self.run_rows(env, [("Palak", "", 50, 45, "Bundle", 1, 45, 29, 30),
                                  ("Raw Banana", "", 5, 4, "Piece", 1, 4, 21, 25)])
        self.assertEqual([o.status for o in out], ["UPDATED", "UPDATED"])
        self.assertEqual(fields(out[0])["stock"], (D(990), D(1035)))
        self.assertEqual(fields(out[1])["stock"], (D(1), D(5)))

    def test_weight_line_for_a_piece_row_is_applied_with_a_note(self):
        env = Env()                                                    # the real Papaya case
        o = only(self.run_rows(env, [("Papaya", "Fruits", 5, 5, "kg", 1, 5, 55, 55)]))
        self.assertEqual(o.status, "UPDATED")
        self.assertEqual(fields(o)["stock"], (D(3), D(8)))
        self.assertTrue(any("unit mismatch" in n for n in o.notes))

    def test_literal_mode_ignores_the_pack_columns(self):
        env = Env({"rules": {"stock_mode": "literal"}})
        o = only(self.run_rows(env, [("Yellow Capsicum", "", 2, 2, "kg", 0.25, 8, 55, 55)]))
        self.assertEqual(fields(o)["stock"], (D(0), D(2)))

    def test_pack_size_in_a_unit_family_the_row_cannot_compare_is_not_fatal(self):
        env = Env()
        o = only(self.run_rows(env, [("Palak", "", 5, 5, "Bundle", 0, 5, 31, 35)]))   # pack size 0 is ignored
        self.assertEqual(o.status, "UPDATED")
        self.assertEqual(fields(o)["stock"], (D(990), D(995)))


class NamesThatMerelyShareAWord(unittest.TestCase):
    """Regression: 'Mint Leaves' and 'Beetroot Ooty' used to be offered other products that only
    contained a leftover chunk of the same word (an oregano product, a beetroot drink)."""
    EXTRA = [("900", "Azwain/Dodda Patra (Orageno) Leaves - Natural", "", 90001, 40, 45, 5, 1, "Bundle", "child_product", "Leafy Vegetables"),
             ("901", "Kanji Traditional Drink (Beetroot) - Natural", "ढाई सौ", 90002, 99, 130, 5, 250, "ml", "child_product", "Drinks")]

    def test_not_even_offered_for_review(self):
        env = Env(extra_rows=self.EXTRA)
        out = env.run([("Mint Leaves", "", 2, 2, "Bundle", 35, 35), ("Beetroot Ooty", "", 1, 1, "kg", 59, 60)])
        self.assertEqual([o.status for o in out], ["UNMATCHED", "UNMATCHED"])

    def test_a_genuine_alternate_name_inside_a_longer_name_still_matches(self):
        env = Env(extra_rows=self.EXTRA)
        out = env.run([("Butter Fruit", "", 1, 1, "Piece", 100, 110), ("Pulav Leaf", "", 1, 1, "gm", 10, 12)])
        self.assertEqual(out[0].target.key, "22007")
        self.assertEqual(out[1].target.key, "22023")


class CategoryHint(unittest.TestCase):
    def test_category_disagreement_is_noted_not_blocking(self):
        env = Env()
        o = only(env.run([("Palak", "Fruits", 1, 1, "Bundle", 31, 35)]))
        self.assertEqual(o.status, "UPDATED")
        self.assertTrue(any("category differs" in n for n in o.notes))


if __name__ == "__main__":
    unittest.main()
