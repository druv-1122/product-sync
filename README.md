# product-sync

**Turn a supplier's delivery sheet into a safe, reviewable catalogue update, without touching anything you didn't mean to.**

![Python](https://img.shields.io/badge/python-3.9%2B-blue) ![dependency](https://img.shields.io/badge/dependency-openpyxl%20only-green) ![tests](https://img.shields.io/badge/tests-126%20passing-brightgreen)

Built for an e-commerce operations problem: a farmer extract says what was delivered and at what price, and the product
Excel has to be updated to match. Product names never line up exactly, the same product is sold in several pack sizes,
and one wrong stock number can mean an oversold order. So the tool is built around one rule:
**apply what is certain, hold what is not, and prove nothing else changed.**

## What it does

| Catalogue field | Rule |
|---|---|
| Sale Price | overwritten with the farmer's Sale Price |
| MRP | overwritten with the farmer's MRP |
| Stock | existing stock **plus** the delivered quantity, counted in packs |
| Everything else | untouched, and checked after saving |

## How a line travels through it

```mermaid
flowchart LR
    A["Farmer extract<br/>xlsx or csv"] --> N["Normalise names"]
    P["Product catalogue<br/>xlsx"] --> N
    N --> M{"Match"}
    M -->|"clear match"| K["Pick the pack<br/>Pack Size vs catalogue pack"]
    M -->|"ambiguous or partial"| R["Needs Review"]
    M -->|"no counterpart"| U["Unmatched"]
    K -->|"pack found"| V["Validate prices and stock"]
    K -->|"pack missing"| R
    V --> W["Write 3 fields into<br/>the original workbook"]
    W --> C{"Compare every cell<br/>with the original"}
    C -->|"only intended cells differ"| O["Updated Excel + report"]
    C -->|"anything else changed"| F["Delete output, fail the run"]
```

## Result on the provided files

9 farmer lines, 814 catalogue products, **7 cells changed**, everything else identical.

| Farmer line | Outcome | Why |
|---|---|---|
| Palak | applied | stock 990 to 1035 (45 bundles), prices already matched |
| Yellow Capsicum | applied to the 250 g row | price 69 to 55, MRP 70 to 55, stock 0 to 8 packs |
| Raw Banana | applied | price 25 to 21, stock 1 to 5 |
| Papaya | applied | stock 3 to 8; noted that the farmer uses kg and the catalogue sells by piece |
| Rose Apple | **held for review** | farmer pack is 0.25 kg; the catalogue has only 500 g and 1 kg |
| Cauliflower, Lettuce Green, Mint Leaves | unmatched | not in the catalogue, also searched under Hindi names |
| Beetroot Ooty | unmatched | only a beetroot *drink* exists, which is a different product |

## What makes it different from a script that just does a lookup

- **Matching that knows when to stop.** Typos, word order, plurals, alternate and Hindi names are handled. A match
  through one fragment of a longer name only counts if it covers nearly the whole name, so "Beetroot Ooty" is not
  matched to a beetroot drink and "Mint Leaves" is not matched to a product that merely contains "Leaves".
- **Pack-aware.** The catalogue counts stock per sellable pack, and the farmer file carries Pack Size and Count of
  Pack. The tool converts units (0.25 kg = 250 g), finds the right pack, and never overwrites a different pack when
  the requested one does not exist.
- **Human in the loop.** Uncertain lines go to a report. Type the right item code into the yellow column, run
  `--learn`, and that decision is remembered for every future run.
- **Proof, not trust.** After saving, the output is reopened and compared with the input cell by cell: values,
  number formats, fonts, fills, borders, column widths, filters. Any surprise deletes the output and fails the run.
- **Safe to automate.** It refuses to apply the same delivery twice, writes a log file, returns exit codes for cron,
  and ships with a Dockerfile and a cron wrapper that can post alerts to a webhook.
- **Handles messy data.** Blank or text quantities, negative values, sale price above MRP, duplicate or conflicting
  lines, formulas with no saved value, repeated item codes, unknown units, shifted headers.

## Try it in 30 seconds

```bash
pip install -r requirements.txt
python -m product_sync --product sample_data/product_catalogue.xlsx --farmer sample_data/farmer_extract_demo.xlsx
```

Open the files in `output/`. You get the updated catalogue and `reconciliation_report_*.xlsx` with these sheets:
**Applied Changes**, **Needs Review**, **Unmatched**, **Catalogue Not In Extract**, **Data Quality**.

On your own files:

```bash
python -m product_sync --product "Product Details.xlsx" --farmer "Farmer Extract.xlsx" --dry-run   # report only
python -m product_sync --product "Product Details.xlsx" --farmer "Farmer Extract.xlsx"             # writes the updated Excel
```

Exit codes: `0` clean, `2` done but some lines need a person, `1` could not run, `3` blocked as a double apply.

## Decisions worth knowing

- **Stock rises by Count of Pack, not by the raw kg figure.** Adding "2 kg" to the stock of a 250 g pack would understate it
  four times. If the plain delivered quantity is wanted, set `rules.stock_mode` to `"literal"` in the config.
- **Prices are treated as per pack.** The cost-price column supports this (150 per kg means a 250 g pack costs 37.50 and sells at 55).
- **Held beats guessed.** A held line costs a minute of review. A wrong price or stock number costs a lot more.

## Project layout

```
product_sync/
  textnorm.py   name normalisation, token similarity
  matcher.py    matching, pack selection
  engine.py     validation and business rules
  sheets.py     defensive reading of the two files
  writer.py     cell-level write and full verification
  report.py     the reconciliation workbook
  ledger.py     double-apply guard
  aliases.py    remembered human decisions
  llm.py        optional suggestions (off by default, never changes the Excel)
tests/          126 tests, including a fuzz test with random junk input
deploy/         cron wrapper, Dockerfile at the repo root
docs/           EDGE_CASES.md: every handled case and the test that covers it
```

## Running it on a server

Cron: `deploy/run_daily.sh` picks up `inbox/products.xlsx` and the newest `inbox/farmer*`, runs the sync, archives processed
files, and posts to `ALERT_WEBHOOK_URL` if you set one.

```
30 18 * * *  /opt/product-sync/deploy/run_daily.sh >> /opt/product-sync/logs/cron.log 2>&1
```

Docker (state lives in the mounted folder because `--config` points there):

```bash
docker build -t product-sync .
echo '{}' > data/config.json
docker run --rm -v "$PWD/data:/data" product-sync \
  --product /data/products.xlsx --farmer /data/farmer.xlsx --config /data/config.json --out-dir /data/out
```

## Optional: AI suggestions for held lines

`--llm` asks a model about lines in the review and unmatched piles. Set `LLM_PROVIDER` (`anthropic` or `openai`), `LLM_MODEL`
and the provider's API key as environment variables. Only product names, units and pack sizes are sent. The answer appears
in the report as an unverified suggestion and never changes the product file. It is off by default.

## Tests

```bash
python -m unittest discover -s tests
```

126 tests cover parsing, matching, business rules, whole runs on real workbooks, and a fuzz test that checks bad input is
flagged rather than crashing the tool.

## Known limits

- Only `.xlsx` and `.xlsm` product files. The farmer file can also be CSV.
- A typo inside a word of three letters or fewer goes to review instead of matching. This is deliberate.
- openpyxl drops images, charts and pivot tables on save. The tool warns if the workbook contains any.
- The optional LLM step has been tested with a fake API only.

Every handled edge case and the test that covers it is listed in [docs/EDGE_CASES.md](docs/EDGE_CASES.md). Thresholds, synonyms,
column-name aliases and rules live in `config.json`.

---

Built by [Dhruv Thakurella](https://github.com/druv-1122).
