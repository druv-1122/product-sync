# product-sync

Applies a farmer extract (what was delivered, and at what price) to the product catalogue workbook.

| Catalogue field | Rule |
|---|---|
| Sale Price (`price`) | overwritten with the farmer's Sale Price |
| MRP (`mrp_price`) | overwritten with the farmer's MRP |
| Stock (`stock`) | existing stock **plus** the delivered quantity, counted in packs (see "Stock and packs") |
| every other cell, format, column width, filter | untouched, and checked after saving that it is |

Anything the tool is not sure about is left alone and written to a report for a person to decide.
A silent wrong update to stock or price is worse than a row that waits for a human.

## Run it

```bash
pip install -r requirements.txt          # only openpyxl; matching uses the standard library

python -m product_sync --product "Product Details XL.xlsx" --farmer "Farmer Extract XL.xlsx"
```

Outputs go to `output/`:

- `<product file>_UPDATED_<timestamp>.xlsx` – the updated catalogue (the input is never modified)
- `reconciliation_report_<timestamp>.xlsx` – what changed, what needs review, what did not match
- `run_summary_<timestamp>.json` – the same counts for scripts

Flags: `--dry-run` (report only), `--force` (skip the double-apply guard), `--config my.json`,
`--llm` (optional suggestions, below), `--learn <report>` (remember human decisions), `-v`.

Exit code: `0` all clean, `2` done but some lines need a person, `1` could not run, `3` blocked by the
double-apply guard.

## What the provided files looked like

Reading them before writing any matching logic changed the design:

- The catalogue has 814 products, not a handful. Names carry noise (`- Natural`, `(Day After Delivery)`,
  trailing and double spaces), several names in one cell (`Palak / Spinach`), Hindi variant names,
  mixed ids (`0x4r`, `MTIyMw==`), units like `ltr`, `Punnet` and one cell that says `250gm`, three
  blank formatted rows, one item code used twice, and 374 rows in a category called "Not Used".
- The farmer extract has more than quantity and price. **Pack Size** and **Count of Pack**
  (`Delivered / Pack Size`) say which pack was delivered and how many. Yellow Capsicum: 2 kg in
  0.25 kg packs = 8 packs. Cost price against sale price shows that the prices are **per pack**.
- The same product is sold in several packs (Rose Apple 500 g and 1 kg, Yellow Capsicum 250 g and 500 g),
  so matching the name is only half of the job. The pack has to match as well.

## Stock and packs

Stock in this catalogue counts sellable packs. Adding "2 kg" to the stock of a 250 g pack would
understate it four times over, and the farmer file already says 8. So with `rules.stock_mode = "packs"`
(the default) stock rises by **Count of Pack** (or Delivered / Pack Size if the count is blank), and the
prices are written exactly as given because they are per pack. If the two disagree (Count of Pack is not
Delivered / Pack Size) the stock is held for review and the prices still apply.

If the business really means "add the Delivered Quantity as typed", set `rules.stock_mode` to
`"literal"` in your config. For the provided file the two modes differ on three lines
(Yellow Capsicum, Beetroot, Rose Apple); for every Piece and Bundle line they are identical.

## How a line gets matched

1. **Normalise.** Lowercase, drop words that carry no identity (`Natural`, `Fresh`, `(Day After Delivery)`),
   fold plurals (`Leaves` -> `leaf`), map other names to one (`Spinach`, Hindi `पालक` -> `palak`), and pull a size
   out of the name if there is one (`Cauliflower, 1 pc`).
2. **Split a catalogue name into variants.** `Palak / Spinach` and `Guava - Safeda (Prayagraj/Allahabad)` are several
   names in one cell. A farmer writing just `Guava` should still find it. A match through one of these chunks
   only counts if it is nearly the whole name the farmer wrote, so `Mint Leaves` does not match a product that
   happens to contain the word `Leaves`, and `Beetroot Ooty` does not match a beetroot *drink*.
3. **Score.** Order-insensitive token overlap (a Dice coefficient), tokens allowed to be a typo apart
   (`Brocoli` ~ `Broccoli`). Words of three letters or fewer, and anything with digits, must match exactly so
   `red`/`rod` and `500`/`600` do not blur. A spacing check handles `Ridgegourd`.
4. **Decide.** >= 0.90 and clearly ahead of the runner-up: matched. 0.60 to 0.90, or two products too close:
   review. Below 0.60: unmatched, with the closest rows listed anyway.
5. **Pick the pack.** The farmer's Pack Size (0.25 kg) is compared with each catalogue pack (250 gm) after unit
   conversion. One hit: matched. No hit while the catalogue has packs in that unit family: **held**, saying which
   packs exist, so a different pack is never overwritten. No pack information at all and several packs:
   held with a suggestion, never guessed.

People teach it: type the right `item_code` into the yellow **Chosen key** column of the report, run
`python -m product_sync --learn <report.xlsx> --product <product file>`, and the name is remembered in
`aliases.csv` for every later run.

## Result on the provided files

| Farmer line | Outcome | Why |
|---|---|---|
| Palak | applied | stock 990 -> 1035 (45 bundles); prices already 29 / 30 |
| Yellow Capsicum | applied to the 250 gm row (22014) | price 69 -> 55, MRP 70 -> 55, stock 0 -> 8 packs |
| Raw Banana | applied | price 25 -> 21, MRP already 25, stock 1 -> 5 |
| Papaya | applied | stock 3 -> 8, prices unchanged; noted: farmer says kg, catalogue sells by piece |
| Rose Apple | **held for review** | farmer pack is 0.25 kg; catalogue only has 500 g and 1 kg |
| Cauliflower, Lettuce Green, Mint Leaves | unmatched | not in the catalogue (also searched for Hindi/alternate names) |
| Beetroot Ooty | unmatched | only a beetroot *drink* exists |

Seven cells changed in total, out of 817 x 14.

## Other decisions where the brief left room

- **Weight line for a piece-sold product** (Papaya: kg vs Piece): applied with a note. `rules.unit_mismatch_policy`
  = `review` holds these instead.
- **Duplicate farmer lines** for one product: different prices -> held. Fully identical lines -> held (looks like
  a paste error and would double-count). Different quantities at the same price -> summed.
- **Sale price above MRP** after the update: both prices held, stock still applied.
- **Blank or unreadable delivered quantity**: stock untouched, row flagged. Blank is not assumed to be zero.
- **No price columns in the farmer file**: stock-only run with a warning.
- **Catalogue row in category "Not Used"**: updated, with a note to check it is the live product.

[`docs/EDGE_CASES.md`](docs/EDGE_CASES.md) lists every handled case and the test that covers it.

## Why it is safe to automate

- It edits the original workbook cell by cell (not a pandas rebuild), so other sheets, filters, text-typed ids
  and so on survive.
- After saving it reopens input and output and compares **every cell's value, number format, font, fill,
  border and alignment, plus column widths, freeze panes and filter range**. Any unintended difference deletes the
  output and fails the run.
- A ledger stops a delivery being added twice: feeding a previous output back in with the same farmer file is
  refused (exit 3).
- Failures end in a short message and a non-zero exit code; the traceback goes to `logs/product_sync.log`.
- Credentials are read only from environment variables, and only by the optional `--llm` step.

## Running it on a server

Cron (`deploy/run_daily.sh` picks up `inbox/products.xlsx` and the newest `inbox/farmer*`, archives processed
files, and posts to `ALERT_WEBHOOK_URL` if set):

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

## Optional LLM suggestions

`--llm` asks a model about lines in the review and unmatched piles. Set `LLM_PROVIDER` (`anthropic` or `openai`),
`LLM_MODEL`, and `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. Only product names, units and pack sizes are sent. The answer
appears in the report as an unverified suggestion and **never** changes the product file; a suggested key that
was not offered is discarded. It is off by default, and the tool is fully functional without it. That path is
covered by tests with a fake transport only; I did not call a live API.

## Settings

`config.json` holds column-name aliases (`Delivered Qnty`, `Delivered Quantity`, ...), thresholds, noise words,
synonyms and the rules above. Header rows need not be on row 1, columns can be in any order, and a misspelled
header such as `Delivred Qty` is still found.

## Tests

```bash
python -m unittest discover -s tests
```

126 tests: parsing, matching, business rules, whole runs on real workbooks, and a fuzz test that throws random
junk at the pipeline to check it flags rather than crashes.

## Limits I know about

- Only `.xlsx`/`.xlsm` product files (the provided `.xls` files are in fact xlsx inside; for a true old-format `.xls`,
  Save As `.xlsx` first). The farmer file can also be CSV.
- openpyxl drops images, charts and pivot tables on save. The tool warns if the workbook has any; the provided one does not.
- A typo inside a very short word (`Yamm` for `Yam`) goes to review rather than matching. Deliberate.
- Timing: the provided files take under a second for a dry run and about 4 s for a full run (most of that is the
  cell-by-cell check of the output). On a deliberately nasty synthetic file (5,000 products, 1,500 lines) a full run
  takes about 25 s. For a much larger catalogue the next step would be an inverted index on tokens.
- Prices are assumed to be per pack, which the cost price column supports but nobody confirmed.

## About the sample data

`sample_data/` holds a 25-row slice of the product sheet plus the nine-line farmer extract. The tests build their
own variations on top of it. The full-size catalogue and the real run are not part of the code folder.
