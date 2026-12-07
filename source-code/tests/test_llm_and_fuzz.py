import json
import os
import random
import string
import unittest
from unittest import mock

from helpers import Env, farmer
from product_sync.llm import LLMError, LLMSuggester
from product_sync.matcher import shortlist
from product_sync.models import Candidate
from product_sync.sheets import read_farmer


def fake(reply_text, provider="anthropic"):
    calls = []

    def transport(url, headers, body, timeout):
        calls.append(body)
        if provider == "anthropic":
            return {"content": [{"type": "text", "text": reply_text}]}
        return {"choices": [{"message": {"content": reply_text}}]}
    return transport, calls


class LLMSuggestions(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        fp = farmer(self.env.tmp, [("Yellow Capsicum", "Vegetables", 2, 2, "kg", 100, 110)])
        self.line = read_farmer(fp, self.env.cfg, self.env.norm)[0][0]
        self.cands = self.env.matcher.match(self.line).candidates

    def test_valid_suggestion_is_formatted(self):
        t, calls = fake('{"key": "22015", "confidence": 0.7, "reason": "kg lines are usually the larger pack"}')
        out = LLMSuggester("anthropic", "m", "k", transport=t).suggest(self.line, self.cands)
        self.assertIn("22015", out)
        self.assertTrue(out.startswith("AI suggests 22015"), out)

    def test_invented_key_is_discarded(self):
        t, _ = fake('{"key": "99999", "confidence": 0.9, "reason": "sure"}')
        self.assertEqual(LLMSuggester("anthropic", "m", "k", transport=t).suggest(self.line, self.cands), "")

    def test_garbage_reply_is_discarded(self):
        t, _ = fake("I think it is the second one!")
        self.assertEqual(LLMSuggester("anthropic", "m", "k", transport=t).suggest(self.line, self.cands), "")

    def test_json_wrapped_in_prose_is_still_parsed(self):
        t, _ = fake('Sure! ```json\n{"key": null, "confidence": 0.2, "reason": "pack size needed"}\n```')
        out = LLMSuggester("anthropic", "m", "k", transport=t).suggest(self.line, self.cands)
        self.assertIn("none of the candidates", out)

    def test_openai_shape(self):
        t, _ = fake('{"key": "22014", "confidence": 0.5, "reason": "x"}', provider="openai")
        self.assertIn("22014", LLMSuggester("openai", "m", "k", transport=t).suggest(self.line, self.cands))

    def test_network_failure_is_swallowed(self):
        def boom(*a):
            raise LLMError("down")
        self.assertEqual(LLMSuggester("anthropic", "m", "k", transport=boom).suggest(self.line, self.cands), "")

    def test_prompt_contains_no_prices_or_stock(self):
        t, calls = fake('{"key": null, "confidence": 0, "reason": ""}')
        LLMSuggester("anthropic", "m", "k", transport=t).suggest(self.line, self.cands)
        prompt = json.dumps(calls[0])
        for secret in ("100", "110", "stock", "mrp", "sale"):
            self.assertNotIn(f"price={secret}", prompt)
        self.assertNotIn("Sale", prompt)

    def test_missing_credentials_are_reported_clearly(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(LLMError):
                LLMSuggester.from_env()

    def test_shortlist_gives_something_even_with_no_token_overlap(self):
        fp = farmer(self.env.tmp, [("Dhania", "", 1, 1, "Bundle", 1, 2)], name="dh.xlsx")
        line = read_farmer(fp, self.env.cfg, self.env.norm)[0][0]
        self.assertGreaterEqual(len(shortlist(self.env.matcher, line)), 3)


class Fuzz(unittest.TestCase):
    """The pipeline may flag garbage, but it must never crash on it."""

    def test_random_garbage_never_raises(self):
        rnd = random.Random(1234)
        env = Env()
        alphabet = string.ascii_letters + string.digits + " -/(),.;:'\"%&*#@!?\u00a0\u0928\u0924\u00e9\U0001F345"
        junk_numbers = [None, "", " ", "-", "abc", "1e400", "NaN", "inf", "-0", "0x10", "1,2,3", "٣", "१२", "5kg6",
                        float("nan"), float("inf"), 10 ** 30, -5, 0.1 + 0.2, True, "₹", "(5)", "1/2", "#N/A"]
        rows = []
        for _ in range(400):
            name = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
            rows.append((name, rnd.choice(["", "Fruits", None]), rnd.choice(junk_numbers), rnd.choice(junk_numbers),
                         rnd.choice(["kg", "gm", "Piece", "??", None, "KILO", 5]), rnd.choice(junk_numbers),
                         rnd.choice(junk_numbers)))
        outcomes = env.run(rows)
        self.assertEqual(len(outcomes), len([r for r in rows if any(v not in (None, "") for v in r)]))
        for o in outcomes:
            self.assertIn(o.status, {"UPDATED", "PARTIAL", "REVIEW", "UNMATCHED", "SKIPPED"})
            for c in o.changes:
                self.assertTrue(c.new.is_finite())
                if c.field != "stock":
                    self.assertGreater(c.new, 0)
                else:
                    self.assertGreaterEqual(c.new, 0)

    def test_every_catalogue_name_matches_itself(self):
        env = Env()
        for g in env.matcher.groups.values():
            fp = farmer(env.tmp, [(g.rows[0].name, "", 1, 1, "kg", 1, 2)], name=f"s{abs(hash(g.label))}.xlsx")
            line = read_farmer(fp, env.cfg, env.norm)[0][0]
            r = env.matcher.match(line)
            self.assertIn(r.status, ("MATCHED", "REVIEW"), g.label)
            if r.status == "MATCHED":
                self.assertIn(r.row, g.rows, g.label)
            else:      # only allowed reason: several pack sizes
                self.assertGreater(len(g.rows), 1, f"{g.label}: {r.reason}")


if __name__ == "__main__":
    unittest.main()
