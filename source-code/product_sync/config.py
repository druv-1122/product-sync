"""Settings: config.json merged over built-in defaults, with a sanity check on the numbers."""
import copy
import json
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config.json"


class ConfigError(Exception):
    pass


def _merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config(path=None):
    with open(DEFAULT_PATH, encoding="utf-8") as fh:
        cfg = json.load(fh)
    if path and Path(path).resolve() != DEFAULT_PATH.resolve():
        try:
            with open(path, encoding="utf-8") as fh:
                cfg = _merge(cfg, json.load(fh))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
        except OSError as exc:
            raise ConfigError(f"cannot read config {path}: {exc}") from exc
    _validate(cfg)
    return copy.deepcopy(cfg)


def _validate(cfg):
    m = cfg["matching"]
    for k in ("auto_threshold", "review_threshold", "ambiguity_margin", "token_similarity"):
        if not 0 < m[k] <= 1:
            raise ConfigError(f"matching.{k} must be in (0, 1], got {m[k]}")
    if m["review_threshold"] >= m["auto_threshold"]:
        raise ConfigError("matching.review_threshold must be lower than matching.auto_threshold")
    if m["sibling_resolution"] not in ("suggest", "apply"):
        raise ConfigError("matching.sibling_resolution must be 'suggest' or 'apply'")
    r = cfg["rules"]
    if r["stock_mode"] not in ("literal", "packs"):
        raise ConfigError("rules.stock_mode must be 'literal' or 'packs'")
    if r["unit_mismatch_policy"] not in ("warn", "review"):
        raise ConfigError("rules.unit_mismatch_policy must be 'warn' or 'review'")
    if r["duplicate_lines_policy"] not in ("review", "sum"):
        raise ConfigError("rules.duplicate_lines_policy must be 'review' or 'sum'")
