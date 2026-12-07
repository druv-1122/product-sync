import unittest

from helpers import Env, farmer
from product_sync.sheets import read_farmer


def match_name(env, name, unit="kg", category=""):
    fp = farmer(env.tmp, [(name, category, 1, 1, unit, 10, 12)], name=f"m{abs(hash((name, unit)))}.xlsx")
    lines, _ = read_farmer(fp, env.cfg, env.norm)
    return env.matcher.match(lines[0])


class Matching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Env()

    def assertMatches(self, name, key, unit="Piece"):
        r = match_name(self.env, name, unit)
        self.assertEqual(r.status, "MATCHED", f"{name!r}: {r.status} {r.reason}")
        self.assertEqual(r.row.key, str(key), name)

    # --- things that should be found
    def test_exact_and_noise(self):
        self.assertMatches("Palak", 22004)
        self.assertMatches("Papaya", 22016)
        self.assertMatches("Broccoli", 22011)

    def test_catalogue_name_is_longer_than_farmer_name(self):
        self.assertMatches("Raw Banana", 22020)
        self.assertMatches("Drumstick", 11000)
        self.assertMatches("Avocado", 22007)
        self.assertMatches("Butter Fruit", 22007)
        self.assertMatches("Thai Guava", 22021)

    def test_typos(self):
        self.assertMatches("Brocoli", 22011)
        self.assertMatches("Papya", 22016)
        self.assertMatches("Malabar Spinach", 22022)       # catalogue has 'Malbar'

    def test_typo_in_a_very_short_word_is_reviewed_not_guessed(self):
        # words of 3 letters or fewer must match exactly, so 'Yamm' cannot silently become 'Yam'
        r = match_name(self.env, "Elephant Foot Yamm")
        self.assertEqual(r.status, "REVIEW")
        self.assertEqual(r.candidates[0].row.key, "22019")

    def test_word_order_case_and_whitespace(self):
        self.assertMatches("  BANANA   raw ", 22020)
        self.assertMatches("Yam Foot Elephant", 22019)

    def test_other_names_for_the_same_thing(self):
        self.assertMatches("Spinach", 22004)
        self.assertMatches("Lauki", 22002)
        self.assertMatches("Jhingi", 22010)
        self.assertMatches("Tej Patta", 22023)
        self.assertMatches("पालक", 22004)

    def test_spacing(self):
        self.assertMatches("Ridgegourd", 22010)

    def test_plural(self):
        self.assertMatches("Drumsticks", 11000)

    # --- things that must NOT be found
    def test_not_in_catalogue(self):
        for name in ("Cauliflower, 1 pc", "Lettuce Green", "Beetroot Ooty", "Mint Leaves", "Tomato", "Onion"):
            r = match_name(self.env, name)
            self.assertEqual(r.status, "UNMATCHED", f"{name}: {r.status} -> {r.row and r.row.name}")

    def test_shared_word_alone_is_not_enough(self):
        # 'Red Capsicum' exists, 'Yellow Capsicum' exists, 'Green Capsicum' does not
        r = match_name(self.env, "Green Capsicum")
        self.assertNotEqual(r.status, "MATCHED")

    def test_blank_and_junk_names(self):
        for name in ("-", "Natural", "  "):
            self.assertEqual(match_name(self.env, name).status, "UNMATCHED")

    # --- ambiguity
    def test_generic_word_matching_several_products_goes_to_review(self):
        r = match_name(self.env, "Banana")
        self.assertEqual(r.status, "REVIEW")
        self.assertGreaterEqual(len({c.row.key for c in r.candidates}), 3)

    def test_apple_could_be_rose_or_water(self):
        self.assertEqual(match_name(self.env, "Apple").status, "REVIEW")

    def test_pack_sizes_are_never_guessed_by_default(self):
        r = match_name(self.env, "Yellow Capsicum", "kg")
        self.assertEqual(r.status, "REVIEW")
        self.assertIn("pack sizes", r.reason)
        self.assertIsNone(r.suggestion)                      # neither pack is 1 kg

    def test_rose_apple_review_carries_a_suggestion(self):
        r = match_name(self.env, "Rose Apple", "kg")
        self.assertEqual(r.status, "REVIEW")
        self.assertEqual(r.suggestion.key, "22001")           # the 1 kg pack

    def test_size_in_the_name_resolves_the_pack(self):
        self.assertMatches("Rose Apple 500 gm", 22000, unit="kg")
        self.assertMatches("Rose Apple 1kg", 22001, unit="kg")
        self.assertMatches("Yellow Capsicum 250g", 22014, unit="kg")

    def test_same_name_other_pack_does_not_leak(self):
        self.assertMatches("Red Capsicum 500 gm", 22013, unit="kg")


class SiblingApplyMode(unittest.TestCase):
    def test_apply_mode_picks_exact_unit_pack(self):
        env = Env({"matching": {"sibling_resolution": "apply"}})
        r = match_name(env, "Rose Apple", "kg")
        self.assertEqual((r.status, r.row.key), ("MATCHED", "22001"))
        self.assertIn("pack_tiebreak", r.method)
        # Yellow Capsicum still ambiguous: no 1 kg pack exists
        self.assertEqual(match_name(env, "Yellow Capsicum", "kg").status, "REVIEW")


class AliasMemory(unittest.TestCase):
    def test_alias_overrides_fuzzy_logic(self):
        env = Env()
        env.matcher.aliases = {env.norm.profile("Beetroot Ooty").key: "22006"}
        r = match_name(env, "beetroot  OOTY")
        self.assertEqual((r.status, r.row.key, r.method), ("MATCHED", "22006", "alias_memory"))

    def test_stale_alias_is_ignored_not_fatal(self):
        env = Env()
        env.matcher.aliases = {env.norm.profile("Palak").key: "99999"}
        self.assertEqual(match_name(env, "Palak").row.key, "22004")


class Thresholds(unittest.TestCase):
    def test_stricter_threshold_sends_fuzzy_matches_to_review(self):
        env = Env({"matching": {"auto_threshold": 0.995}})
        self.assertEqual(match_name(env, "Brocoli").status, "REVIEW")
        self.assertEqual(match_name(env, "Broccoli").status, "MATCHED")


if __name__ == "__main__":
    unittest.main()
