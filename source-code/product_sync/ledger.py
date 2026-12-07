"""A tiny run log whose only job is to stop the same delivery from being added to stock twice."""
import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load(path):
    p = Path(path)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("ledger %s unreadable (%s); starting a fresh one", p, exc)
        return []


def check(ledger_path, farmer_hash, product_hash):
    """Returns (blocking_message | None, warning | None).

    Block: the product file given is a file *we produced* from this same farmer extract.
           Applying the extract again would double count every delivery.
    Warn:  this farmer extract was used before, but on a different product file."""
    entries = _load(ledger_path)
    for e in entries:
        if e.get("farmer_sha256") == farmer_hash and e.get("output_sha256") == product_hash:
            return (f"this product file is the output of run {e['run_id']} ({e['time']}), which already applied this "
                    f"exact farmer extract. Running it again would add the same deliveries to stock twice. "
                    f"Use --force only if you are sure."), None
    for e in entries:
        if e.get("farmer_sha256") == farmer_hash:
            return None, (f"this farmer extract was already applied in run {e['run_id']} ({e['time']}) to a "
                          f"different product file. Fine if intended.")
    return None, None


def record(ledger_path, entry):
    entries = _load(ledger_path)
    entries.append({**entry, "time": datetime.now().isoformat(timespec="seconds")})
    p = Path(ledger_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(entries, indent=2), encoding="utf-8")
