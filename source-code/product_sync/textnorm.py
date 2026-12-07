"""Turns messy product names into something we can compare.

A name like  "Guava - Safeda (Prayagraj/Allahabad) - Natural"  becomes a *profile*:
  full      -> ('guava', 'safeda', 'prayagraj', 'allahabad')   everything, noise removed
  variants  -> the full form plus each separated chunk ('guava', 'safeda', ...)
so that a farmer writing just "Guava" can still land on it, while we remember that
it matched through a chunk and not the whole name (that costs a little confidence).
"""
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher
from functools import lru_cache

from . import units

_SEGMENT_SPLIT = re.compile(r"\s+[-\u2013\u2014]\s+|[/,;|()\[\]]")
_PUNCT = re.compile(r"[!\"#$%&'*+\-.:<=>?@\\^_`{}~\u2013\u2014\u2022\u2018\u2019\u201c\u201d]")
_SIZE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(" + units.UNIT_PATTERN + r")(?![a-z])", re.I)
_SPACES = re.compile(r"\s+")

_IRREGULAR = {"leaves": "leaf", "loaves": "loaf"}


@dataclass(frozen=True)
class NameProfile:
    raw: str
    full: tuple           # token tuple for the whole name
    variants: tuple       # ((tokens, is_full), ...)
    size_hint: tuple      # (Decimal, canonical unit) or None

    @property
    def key(self):
        """Order-insensitive identity of the name; used for grouping and alias memory."""
        return " ".join(sorted(self.full))

    @property
    def empty(self):
        return not self.full


def _strip_latin_accents(text):
    out = []
    for ch in unicodedata.normalize("NFD", text):
        if unicodedata.category(ch) == "Mn" and out and out[-1].isascii():
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def _singular(tok):
    if tok in _IRREGULAR:
        return _IRREGULAR[tok]
    if len(tok) <= 3 or not tok.isascii() or tok.isdigit():
        return tok
    if tok.endswith("ies") and len(tok) > 4:
        return tok[:-3] + "y"
    if tok.endswith("oes"):
        return tok[:-2]
    if tok.endswith(("ss", "us", "is")):
        return tok
    if tok.endswith("s"):
        return tok[:-1]
    return tok


def _tokens(text):
    text = _PUNCT.sub(" ", text)
    return [_singular(t) for t in _SPACES.split(text.strip()) if t]


class Normalizer:
    def __init__(self, noise_words=(), noise_phrases=(), synonyms=None):
        self.noise_words = {w.lower() for w in noise_words}
        self.noise_phrases = [p.lower() for p in noise_phrases]
        self._syn = []
        for canonical, alts in (synonyms or {}).items():
            canon = " ".join(_tokens(self._prep(canonical)))
            for alt in alts:
                a = " ".join(_tokens(self._prep(alt)))
                if a and a != canon:
                    self._syn.append((a, canon))
        # longest phrase first so "phool gobi" wins over "gobi"
        self._syn.sort(key=lambda p: -len(p[0]))

    @staticmethod
    def _prep(raw):
        text = unicodedata.normalize("NFKC", str(raw)).replace("\u00a0", " ").casefold()
        return _strip_latin_accents(text)

    def _apply_synonyms(self, token_list):
        s = " " + " ".join(token_list) + " "
        for alt, canon in self._syn:
            s = s.replace(f" {alt} ", f" {canon} ")
        return s.split()

    def profile(self, raw):
        if raw is None:
            return NameProfile("", (), (), None)
        raw = str(raw)
        text = self._prep(raw)
        for phrase in self.noise_phrases:
            text = text.replace(phrase, " ")

        size_hint = None
        m = _SIZE.search(text)
        if m:
            unit = units.canon_unit(m.group(2))
            if unit:
                size_hint = (Decimal(m.group(1)), unit)
            text = text[:m.start()] + " " + text[m.end():]

        variants, full = [], []
        for seg in _SEGMENT_SPLIT.split(text):
            toks = self._apply_synonyms(_tokens(seg))
            toks = [t for t in toks if t not in self.noise_words]
            if toks:
                variants.append(tuple(toks))
                full.extend(t for t in toks if t not in full)
        full = tuple(full)
        out = [(full, True)] if full else []
        seen = {full}
        for v in variants:
            if v not in seen:
                out.append((v, False))
                seen.add(v)
        return NameProfile(raw, full, tuple(out), size_hint)


@lru_cache(maxsize=65536)
def token_sim(a, b):
    """Similarity of two tokens in [0,1]. Short tokens and anything with digits must match exactly,
    otherwise 'red' vs 'rod' or '500' vs '600' would look close."""
    if a == b:
        return 1.0
    if len(a) <= 3 or len(b) <= 3 or any(c.isdigit() for c in a + b):
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def set_similarity(a, b, token_threshold):
    """Order-insensitive similarity of two token tuples (a fuzzy Dice coefficient).
    Tokens are paired greedily, best pair first, each token used once."""
    if not a or not b:
        return 0.0
    pairs = []
    for i, ta in enumerate(a):
        for j, tb in enumerate(b):
            s = token_sim(ta, tb)
            if s >= token_threshold:
                pairs.append((s, i, j))
    pairs.sort(reverse=True)
    used_a, used_b, total = set(), set(), 0.0
    for s, i, j in pairs:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        total += s
    return 2.0 * total / (len(a) + len(b))


@lru_cache(maxsize=65536)
def _ratio(a, b):
    sm = SequenceMatcher(None, a, b)
    # cheap upper bounds first; most pairs are nowhere near and never need the full ratio
    if sm.real_quick_ratio() < 0.92 or sm.quick_ratio() < 0.92:
        return 0.0
    return sm.ratio()


def compact_similarity(a, b):
    """Catches spacing differences: 'ridgegourd' vs 'ridge gourd'. Returns 0 unless very close."""
    sa, sb = "".join(a), "".join(b)
    if not sa or not sb:
        return 0.0
    return _ratio(sa, sb)
