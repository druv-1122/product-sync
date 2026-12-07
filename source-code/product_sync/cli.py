"""Command line entry point.

Exit codes (so cron / n8n / a shell script can react):
  0  finished, every farmer line was applied cleanly
  1  could not run (bad file, bad config, failed safety check, unexpected error)
  2  finished, but some lines need a human (review / unmatched / partly applied)
  3  stopped by the double-apply guard
"""
import argparse
import logging
import sys
import uuid
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__, aliases as alias_mod, engine, ledger, report, writer
from .config import ConfigError, DEFAULT_PATH, load_config
from .llm import LLMError, LLMSuggester
from .matcher import Matcher, shortlist
from .sheets import SheetError, read_catalogue, read_farmer
from .textnorm import Normalizer

log = logging.getLogger("product_sync")


def build_parser():
    p = argparse.ArgumentParser(
        prog="python -m product_sync",
        description="Update a product catalogue workbook from a farmer extract (prices overwrite, deliveries add to stock).")
    p.add_argument("--product", help="product catalogue workbook (.xlsx / .xlsm)")
    p.add_argument("--farmer", help="farmer extract (.xlsx / .xlsm / .csv)")
    p.add_argument("--out-dir", help="where outputs go (default: <project>/output)")
    p.add_argument("--config", help="extra settings file merged over config.json")
    p.add_argument("--dry-run", action="store_true", help="work out everything and write the report, but not the product file")
    p.add_argument("--force", action="store_true", help="skip the double-apply guard")
    p.add_argument("--llm", action="store_true", help="ask an LLM for suggestions on review/unmatched lines (never auto-applied)")
    p.add_argument("--learn", metavar="REPORT", help="read decisions from a filled-in report and remember them, then exit")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--version", action="version", version=f"product_sync {__version__}")
    return p


def setup_logging(log_dir, verbose):
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    for h in root.handlers[:]:
        h.close()
        root.removeHandler(h)
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    fh = RotatingFileHandler(log_dir / "product_sync.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(logging.Formatter("%(levelname)-7s %(message)s"))
    root.addHandler(fh)
    root.addHandler(sh)


def _count(outcomes):
    c = {k: 0 for k in ("UPDATED", "PARTIAL", "REVIEW", "UNMATCHED", "SKIPPED")}
    for o in outcomes:
        c[o.status] += 1
    return c


def main(argv=None):
    args = build_parser().parse_args(argv)
    cfg_path = Path(args.config) if args.config else DEFAULT_PATH
    base = DEFAULT_PATH.parent if not args.config else cfg_path.resolve().parent
    setup_logging(base / "logs", args.verbose)
    try:
        return _run(args, base)
    except (SheetError, ConfigError) as exc:
        log.error("%s", exc)
        return 1
    except Exception:  # last resort: make sure the failure is in the log file, not just a traceback on screen
        log.exception("unexpected error; no output was published")
        return 1
    finally:
        for h in logging.getLogger().handlers[:]:
            h.close()
            logging.getLogger().removeHandler(h)


def _run(args, base):
    cfg = load_config(args.config)
    m = cfg["matching"]
    norm = Normalizer(m["noise_words"], m["noise_phrases"], m["synonyms"])
    aliases_path = base / cfg["files"]["aliases_file"]

    if args.learn:
        valid = None
        if args.product:
            valid = {r.key for r in read_catalogue(args.product, cfg, norm).rows}
        else:
            log.warning("no --product given, so the keys in the report cannot be checked against the catalogue")
        added, skipped = alias_mod.learn_from_report(args.learn, aliases_path, valid)
        for s in skipped:
            log.warning(s)
        log.info("learned %d new mapping(s) into %s", added, aliases_path)
        return 0

    if not args.product or not args.farmer:
        raise SheetError("both --product and --farmer are required (or use --learn)")
    product_path, farmer_path = Path(args.product), Path(args.farmer)
    # the suffix keeps two runs started in the same second from overwriting each other's files
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    out_dir = Path(args.out_dir) if args.out_dir else base / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    log.info("run %s started (dry_run=%s)", run_id, args.dry_run)

    cat = read_catalogue(product_path, cfg, norm)
    lines, farmer_warnings = read_farmer(farmer_path, cfg, norm)
    if not lines:
        raise SheetError("the farmer extract has a header but no product lines")

    for w in cat.warnings + farmer_warnings:
        log.warning("%s", w)

    aliases = alias_mod.load_aliases(aliases_path, norm)
    matcher = Matcher(cat.rows, cfg, aliases)
    outcomes = engine.process(cat.rows, lines, cfg, matcher)

    if args.llm:
        try:
            llm = LLMSuggester.from_env()
        except LLMError as exc:
            log.warning("%s; continuing without AI suggestions", exc)
            llm = None
        if llm:
            for o in outcomes:
                if o.status in ("REVIEW", "UNMATCHED") and o.line.name:
                    cands = o.match.candidates or shortlist(matcher, o.line)
                    o.ai_suggestion = llm.suggest(o.line, cands)

    # ---- safety: never write into the input, never double apply
    out_file = None
    if not args.dry_run:
        out_file = out_dir / f"{product_path.stem}_UPDATED_{run_id}{product_path.suffix}"
        if out_file.resolve() == product_path.resolve():
            raise SheetError("refusing to overwrite the input product file")
        fh, ph = ledger.sha256(farmer_path), ledger.sha256(product_path)
        block, warn = ledger.check(base / cfg["files"]["ledger_file"], fh, ph)
        if warn:
            log.warning(warn)
        if block and not args.force:
            log.error("%s", block)
            return 3
        written = writer.apply_changes(cat, outcomes, cfg["rules"]["highlight_changed_cells"])
        writer.save(cat, out_file)
        problems = writer.verify_untouched(product_path, out_file, written,
                                           keep_vba=product_path.suffix.lower() == ".xlsm")
        if problems:
            out_file.unlink(missing_ok=True)
            for p in problems[:20]:
                log.error("verification: %s", p)
            raise SheetError(f"post-write verification found {len(problems)} unexpected difference(s); "
                             f"output deleted. Nothing was published.")
        log.info("verification passed: only the %d intended cells differ from the input", len(written))

    counts = _count(outcomes)
    changes = [ch for o in outcomes for ch in o.changes]
    touched = {o.target.key for o in outcomes if o.target is not None}
    summary = {
        "run_id": run_id, "version": __version__, "dry_run": args.dry_run,
        "product_file": product_path.name, "farmer_file": farmer_path.name,   # names only: no local paths in the report
        "output_file": out_file.name if out_file else None,
        "counts": {
            "Farmer lines read": len(lines),
            "Applied cleanly": counts["UPDATED"],
            "Partly applied (see Needs Review)": counts["PARTIAL"],
            "Held for manual review": counts["REVIEW"],
            "Unmatched (not in catalogue)": counts["UNMATCHED"] + counts["SKIPPED"],
            "Catalogue products updated": len({c.row.key for c in changes}),
            "Cells changed - sale price": sum(c.field == "sale_price" for c in changes),
            "Cells changed - MRP": sum(c.field == "mrp" for c in changes),
            "Cells changed - stock": sum(c.field == "stock" for c in changes),
            "Catalogue products not in extract": sum(r.key not in touched for r in cat.rows),
        },
    }

    dq = [("(file)", "product", w) for w in cat.warnings]
    dq += [(f"row {r.excel_row} {r.name}", "product", w) for r in cat.rows for w in r.warnings]
    dq += [("(file)", "farmer", w) for w in farmer_warnings]
    dq += [(o.line.where + f" {o.line.name}", "farmer", n) for o in outcomes for n in o.notes]
    stamp = "DRYRUN_" if args.dry_run else ""
    rep_path = out_dir / f"reconciliation_report_{stamp}{run_id}.xlsx"
    report.build_report(rep_path, summary, outcomes, cat.rows, touched, dq, args.dry_run)
    report.write_summary_json(out_dir / f"run_summary_{stamp}{run_id}.json", summary)

    if not args.dry_run:
        ledger.record(base / cfg["files"]["ledger_file"], {
            "run_id": run_id, "farmer_sha256": fh, "product_sha256": ph,
            "output_sha256": ledger.sha256(out_file), "output": str(out_file), "counts": summary["counts"]})

    for k, v in summary["counts"].items():
        log.info("%-40s %s", k, v)
    if out_file:
        log.info("updated product file : %s", out_file)
    log.info("report               : %s", rep_path)
    needs_human = counts["PARTIAL"] + counts["REVIEW"] + counts["UNMATCHED"] + counts["SKIPPED"]
    return 2 if needs_human else 0


if __name__ == "__main__":
    sys.exit(main())
