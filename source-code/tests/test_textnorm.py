import unittest
from decimal import Decimal

from helpers import Env
from product_sync import units
from product_sync.sheets import parse_number
from product_sync.textnorm import set_similarity, token_sim


class ParseNumber(unittest.TestCase):
    def test_clean_values(self):
        self.assertEqual(parse_number(4), (Decimal(4), None))
        self.assertEqual(parse_number("1.5")[0], Decimal("1.5"))
        self.assertEqual(parse_number(0)[0], Decimal(0))        # zero is a real value, not "missing"

    def test_messy_values(self):
        self.assertEqual(parse_number(" 1,500 ")[0], Decimal(1500))
        self.assertEqual(parse_number("₹45")[0], Decimal(45))
        self.assertEqual(parse_number("Rs. 45.50")[0], Decimal("45.50"))
        self.assertEqual(parse_number("45/-")[0], Decimal(45))
        self.assertEqual(parse_number("4.5 kg")[0], Decimal("4.5"))
        self.assertEqual(parse_number("1,5")[0], Decimal("1.5"))

    def test_missing_and_bad(self):
        for v in (None, "", "  ", "-", "N/A", "nan", float("nan")):
            self.assertEqual(parse_number(v), (None, "blank"), v)
        self.assertIn("excel error", parse_number("#N/A")[1])
        self.assertIn("not a number", parse_number("abc")[1])
        self.assertIn("boolean", parse_number(True)[1])


class Units(unittest.TestCase):
    def test_canon(self):
        self.assertEqual(units.canon_unit(" KGs "), "kg")
        self.assertEqual(units.canon_unit("Gms"), "gm")
        self.assertEqual(units.canon_unit("bunch"), "bundle")
        self.assertEqual(units.canon_unit("furlong"), None)
        self.assertEqual(units.canon_unit(None), None)

    def test_convert(self):
        self.assertEqual(units.amount_in("gm", Decimal(500), "kg"), Decimal("0.5"))
        self.assertIsNone(units.amount_in("kg", Decimal(1), "piece"))


class Normalising(unittest.TestCase):
    def setUp(self):
        self.n = Env().norm

    def test_noise_and_separators(self):
        p = self.n.profile("Guava - Safeda (Prayagraj/Allahabad) - Natural")
        self.assertEqual(p.full, ("guava", "safeda", "prayagraj", "allahabad"))
        self.assertIn((("guava",), False), p.variants)

    def test_delivery_note_is_not_part_of_the_name(self):
        self.assertEqual(self.n.profile("Parsley - (Day After Delivery)").full, ("parsley",))

    def test_synonyms_and_plural(self):
        self.assertEqual(self.n.profile("Spinach").full, self.n.profile("Palak").full)
        self.assertEqual(self.n.profile("Mint Leaves").full, ("mint", "leaf"))
        self.assertEqual(self.n.profile("पालक").full, ("palak",))

    def test_size_in_name_is_captured_and_removed(self):
        p = self.n.profile("Cauliflower, 1 pc")
        self.assertEqual(p.full, ("cauliflower",))
        self.assertEqual(p.size_hint, (Decimal(1), "piece"))

    def test_empty_inputs(self):
        for v in (None, "", "  ", "-", "Natural", 123):
            self.assertIsNotNone(self.n.profile(v))
        self.assertTrue(self.n.profile("Natural").empty)

    def test_accents_stripped_but_devanagari_intact(self):
        self.assertEqual(self.n.profile("Café").full, ("cafe",))
        self.assertEqual(self.n.profile("आलू").full, ("आलू",))


class Similarity(unittest.TestCase):
    def test_short_and_numeric_tokens_must_match_exactly(self):
        self.assertEqual(token_sim("red", "rod"), 0.0)
        self.assertEqual(token_sim("500", "600"), 0.0)

    def test_order_does_not_matter(self):
        self.assertEqual(set_similarity(("bottle", "gourd"), ("gourd", "bottle"), 0.84), 1.0)

    def test_one_shared_word_is_not_a_match(self):
        self.assertAlmostEqual(set_similarity(("raw", "banana"), ("banana", "flower"), 0.84), 0.5)


if __name__ == "__main__":
    unittest.main()
