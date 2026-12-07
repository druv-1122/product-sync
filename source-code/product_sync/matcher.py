"""Product matching.

Decision flow for one farmer line:

  1. Alias memory   - a human already told us "this name = that product"      -> use it
  2. Score every distinct product name (all pack sizes of one product form a group)
  3. Best score >= auto threshold and clearly ahead of the runner-up           -> matched name
     best score in the review band, or two names too close to call             -> REVIEW
     otherwise                                                                  -> UNMATCHED
  4. A matched name with several pack sizes (Rose Apple 500 g / 1 kg ...) still
     has to be narrowed to one row. We only do that when the farmer line says
     which pack (e.g. '500 gm' in the name). Otherwise it goes to REVIEW with
     our best guess attached, because the wrong pack silently corrupts stock.
"""
import logging
from collections import OrderedDict
from decimal import Decimal

from . import units
from .models import Candidate, MatchResult
from .textnorm import compact_similarity, set_similarity

log = logging.getLogger(__name__)


class Group:
    """All catalogue rows that share one (normalised) product name."""
    def __init__(self, profile):
        self.profile = profile
        self.rows = []

    @property
    def label(self):
        return self.rows[0].name


class Matcher:
    def __init__(self, rows, cfg, aliases=None):
        self.m = cfg["matching"]
        self.groups = OrderedDict()
        self.by_key = {}
        for r in rows:
            self.by_key[r.key] = r
            if r.profile.empty:
                continue
            self.groups.setdefault(r.profile.key, Group(r.profile)).rows.append(r)
        self.aliases = aliases or {}

    # ------------------------------------------------------------ scoring
    def score(self, q, g, farmer_category=""):
        tt, penalty = self.m["token_similarity"], self.m["secondary_variant_penalty"]
        best = 0.0
        for qv, qfull in q.variants:
            for gv, gfull in g.profile.variants:
                s = set_similarity(qv, gv, tt)
                if qfull and gfull and len(qv) != len(gv):
                    c = compact_similarity(qv, gv)
                    if c >= 0.92:
                        s = max(s, c)
                if not (qfull and gfull):
                    # Variants exist to catch alternate names ("Spinach" for "Palak / Spinach"), not partial
                    # overlaps. Without this, 'Mint Leaves' scores against a lone 'Leaves' chunk of some
                    # other product, and 'Beetroot Ooty' against a beetroot *drink*.
                    if s < self.m["auto_threshold"]:
                        continue
                    s *= penalty
                best = max(best, s)
        if best and farmer_category and g.rows[0].category and \
                farmer_category.casefold() == g.rows[0].category.casefold():
            best = min(1.0, best + self.m["category_bonus"])
        return best

    def ranked(self, line):
        scored = [(self.score(line.profile, g, line.category), g) for g in self.groups.values()]
        scored.sort(key=lambda t: -t[0])
        return scored

    # ------------------------------------------------------------ main entry
    def match(self, line):
        if line.profile.empty:
            return MatchResult("UNMATCHED", reason="product name is blank or contains only generic words")

        key = self.aliases.get(line.profile.key)
        if key:
            row = self.by_key.get(key)
            if row:
                return MatchResult("MATCHED", row=row, score=1.0, method="alias_memory",
                                   reason=f"approved earlier: {line.name!r} -> {key}")
            log.warning("alias for %r points to %r which is not in this catalogue; ignoring it", line.name, key)

        ranked = self.ranked(line)
        if not ranked or ranked[0][0] <= 0:
            return MatchResult("UNMATCHED", reason="no similar product name in the catalogue")

        top_score, top = ranked[0]
        second = ranked[1][0] if len(ranked) > 1 else 0.0
        cands = self._candidates(ranked)

        if top_score >= self.m["auto_threshold"]:
            if top_score - second < self.m["ambiguity_margin"] and second >= self.m["review_threshold"]:
                names = " / ".join(g.label for _, g in ranked[:2])
                return MatchResult("REVIEW", score=top_score, method="fuzzy",
                                   reason=f"two different products are almost equally close: {names}",
                                   candidates=cands)
            return self._pick_row(line, top, top_score, "exact" if top_score >= 0.999 else "fuzzy")

        if top_score >= self.m["review_threshold"]:
            return MatchResult("REVIEW", score=top_score, method="fuzzy",
                               reason=f"closest name is only a partial match ({top_score:.0%})", candidates=cands)
        return MatchResult("UNMATCHED", score=top_score, candidates=cands if top_score >= 0.30 else [],
                           reason="no product in the catalogue is similar enough")

    # ------------------------------------------------------------ helpers
    def _candidates(self, ranked, limit=3):
        out = []
        for s, g in ranked[:limit]:
            if s <= 0:
                continue
            for r in g.rows:
                out.append(Candidate(r, s))
        return out

    @staticmethod
    def _farmer_pack(line):
        """(size, unit, where it came from) when the farmer line says which pack it is about."""
        if line.pack_size and line.unit:
            return line.pack_size, line.unit, "Pack Size column"
        hint = line.profile.size_hint
        if hint:
            return hint[0], hint[1], "size in the name"
        return None

    def _pick_row(self, line, group, score, method):
        rows = group.rows
        cands = [Candidate(r, score) for r in rows]

        fp = self._farmer_pack(line)
        if fp:
            qty, unit, src = fp
            hits = [r for r in rows if self._pack_equals(r, qty, unit)]
            if len(hits) == 1:
                return MatchResult("MATCHED", row=hits[0], score=score, method=method + "+pack",
                                   reason=f"{group.label!r}: {qty.normalize():f} {unit} pack ({src}) is "
                                          f"{hits[0].pack_label} in the catalogue")
            if len(hits) > 1:
                return MatchResult("REVIEW", score=score, method=method, candidates=cands,
                                   reason=f"{len(hits)} catalogue rows for {group.label!r} have the same "
                                          f"{qty.normalize():f} {unit} pack")
            comparable = [r for r in rows if r.unit and units.same_family(r.unit, unit)]
            if comparable:
                offered = ", ".join(r.pack_label for r in comparable)
                return MatchResult("REVIEW", score=score, method=method, candidates=cands,
                                   reason=f"name matches {group.label!r} but the catalogue has no "
                                          f"{qty.normalize():f} {unit} pack (it has: {offered}); not applied, "
                                          f"so a different pack is not overwritten")

        if len(rows) == 1:
            return MatchResult("MATCHED", row=rows[0], score=score, method=method,
                               reason=f"matched {group.label!r}")

        one_unit = [r for r in rows if line.unit and self._pack_equals(r, Decimal(1), line.unit)]
        guess = one_unit[0] if len(one_unit) == 1 else None
        if guess is not None:
            for c in cands:
                if c.row is guess:
                    c.note = f"pack equals 1 {line.unit_raw or line.unit}, the farmer's unit"
            if self.m["sibling_resolution"] == "apply":
                return MatchResult("MATCHED", row=guess, score=score, method=method + "+pack_tiebreak",
                                   reason=f"{group.label!r} has {len(rows)} pack sizes; chose the 1 {line.unit} pack")
        packs = ", ".join(r.pack_label for r in rows)
        return MatchResult("REVIEW", score=score, method=method,
                           reason=f"name matches {group.label!r} but it exists in {len(rows)} pack sizes ({packs}) "
                                  f"and the farmer line does not say which",
                           candidates=cands, suggestion=guess)

    @staticmethod
    def _pack_equals(row, qty, unit):
        if row.pack_qty is None or row.unit is None:
            return False
        have = units.amount_in(row.unit, row.pack_qty, unit)
        return have is not None and have == qty


def shortlist(matcher, line, n=6):
    """A few plausible catalogue rows for a line, even when nothing cleared the review threshold.
    Used to give a human (or the optional LLM step) something to choose from."""
    from difflib import SequenceMatcher
    ranked = matcher.ranked(line)
    picked, seen = [], set()
    for s, g in ranked:
        if s > 0 and len(picked) < n:
            picked.extend(Candidate(r, s) for r in g.rows)
            seen.add(g.profile.key)
    if len(seen) < n:
        raw = line.name.casefold()
        rest = sorted((g for k, g in matcher.groups.items() if k not in seen),
                      key=lambda g: -SequenceMatcher(None, raw, g.label.casefold()).ratio())
        for g in rest[: n - len(seen)]:
            picked.extend(Candidate(r, SequenceMatcher(None, raw, g.label.casefold()).ratio()) for r in g.rows)
    return picked
