# eBay Dead Stock Revival Planner

Find stale eBay / marketplace listings, diagnose **why** they are not selling,
and generate a prioritized markdown + relist action plan that **never drops a
price below your profit floor** — free, local, and open source. Python 3
standard library only: no installs, no account, no subscription.

## What it does

Every seller has listings that quietly stop selling while cash sits locked in
unsold stock. This planner imports your listings (CSV export or manual entry),
then for each one it:

- puts it in an **aging bucket** — Fresh (0–30 days), Watch (31–60),
  Stale (61–90), Dead (91–180), Clearance (180+),
- computes a transparent **health score (0–100)** from age, views/day,
  watcher rate, and sell-through,
- **diagnoses the real problem** — low views (title/photos/relist), views but
  no watchers (price/trust), watchers but no sales (send an offer), selling
  too slowly for the stock on hand (overstock), or healthy (leave it alone) —
  each with concrete next actions,
- suggests a **markdown price** from a per-bucket ladder (Watch 5%, Stale 10%,
  Dead 15%, Clearance 25%) that is **hard-capped at your profit floor**: the
  smallest price that still nets cost + your minimum margin after marketplace
  fees. If a listing is already at/below its floor, it tells you to
  relist/refresh instead of cutting the price into a loss,
- ranks everything into a **scheduled action plan** (capital tied up × bucket
  severity, batched by how many actions you can do per day), and
- shows a **dashboard**: total capital tied up, how much of it is Dead +
  Clearance, bucket breakdown, and your top capital traps.

## Who it benefits

eBay sellers, dropshippers, marketplace resellers, and small shops who want to
free up cash trapped in dead stock without paying for repricing SaaS — and
without panic-markdowning below cost.

## The problem / gap

Stale-listing repricing and relisting tools are paid SaaS (for example BinFlip
from $9.95/month, 3Dsellers, Ecomli Auto Pruner from $99/month, List Perfectly
$29+/month). eBay Seller Hub itself only offers manual, one-by-one relisting
with no diagnosis and no profit-floor protection. There was no free, local,
open-source planner that combines aging buckets, a why-it-is-not-selling
diagnosis, and floor-safe markdowns — so this project fills that gap. Your
data never leaves your machine.

## Features

- **Exact money math** — integer cents everywhere; fees default to eBay's
  common 13.25% + $0.30 and are configurable (`--fee-percent`, `--fixed-fee`,
  `--min-margin`).
- **Profit floor gross-up** — the floor price is computed to the exact cent,
  accounting for fee rounding.
- **CSV import with header aliases** — accepts eBay Seller Hub style headers
  (`Custom Label`, `Item Title`, `Current Price`, `Start Date`, …) as well as
  plain headers; deduplicates by SKU + channel (re-import updates in place);
  bad rows are skipped and counted, never fatal.
- **Exports** — enriched listings CSV, action-plan CSV you can work through in
  Seller Hub (with a `done` column), JSON, Markdown report, and a standalone
  HTML report.
- **Safe local store** — atomic JSON writes with a `.bak` backup and a
  timestamped history of imports, plans, and exports.
- **Demo dataset** — 14 realistic listings across every bucket and diagnosis,
  so you can see real output in seconds.

## How to use

No installation needed — just Python 3.10+.

```bash
# 1. See it work with the built-in demo data
python3 planner.py demo
python3 planner.py dashboard
python3 planner.py plan --actions-per-day 5

# 2. Or import your own listings (Seller Hub CSV export works)
python3 planner.py import my-listings.csv
python3 planner.py dashboard
python3 planner.py plan --actions-per-day 10

# 3. Export a report / Seller Hub checklist
python3 planner.py export --format md --output report.md
python3 planner.py export --format action-csv --output actions.csv
python3 planner.py export --format html --output report.html
```

Sample input and generated sample reports are in [`examples/`](examples/).

### Commands

| Command | What it does |
|---|---|
| `demo` | Load the built-in 14-listing demo dataset |
| `import <csv>` | Import/update listings from a CSV file |
| `add` | Add or update one listing via flags |
| `list` | List listings with bucket, health, diagnosis (`--bucket`, `--sort`) |
| `dashboard` | Capital tied up, buckets, top capital traps |
| `plan` | Prioritized, scheduled action plan (`--actions-per-day`, `--start-date`, `--format text/md/csv/json`) |
| `export` | Export as `csv`, `json`, `md`, `html`, or `action-csv` |
| `history` | Show import / plan / export history |

Every command supports `--help`, plus shared options `--store`,
`--fee-percent`, `--fixed-fee`, `--min-margin`, and `--today` (for
reproducible reports).

```bash
python3 planner.py add --sku ABC-1 --title "Blue Widget" --price 39.99 \
  --cost 18.00 --listed-date 2026-10-01 --quantity 20 --views 420 --watchers 38
python3 planner.py list --bucket Dead --sort capital
python3 planner.py plan --fee-percent 13.25 --fixed-fee 0.30 --min-margin 15
```

### CSV format

Required columns: SKU, title, price, listed date. Recommended: cost, quantity,
views, watchers, sales. Example (Seller Hub style headers):

```csv
Custom Label,Item Title,Current Price,Unit Cost,Quantity Available,Total Views,Watchers,Units Sold,Start Date
ABC-1,Blue Widget,39.99,18.00,20,420,38,25,2026-12-02
```

## How scoring and the profit floor work

**Health score (0–100)** = age points (Fresh 30 → Clearance 0) + views/day
(up to 30) + watcher rate (up to 20) + sell-through (up to 20). Grades:
A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, F below that. The formula is in
`dead_stock/engine.py` — no black box.

**Profit floor**: the smallest price `P` such that
`P − fee(P) ≥ cost × (1 + min margin)`, where `fee(P)` is the percentage fee
(rounded half-up to the cent) plus the fixed fee. Example with defaults: a
$40.00-cost item has a floor of **$51.07** — it nets exactly $44.00
(cost + 10%) after 13.25% + $0.30 fees, and $51.06 would net $43.99.
Markdowns are capped at this floor, always.

**Plan ranking**: capital tied up (cost × quantity) weighted by bucket
severity (Fresh ×1, Watch ×1.5, Stale ×2.5, Dead ×4, Clearance ×6), so the
actions that free the most trapped cash come first. Healthy listings are
excluded — do not markdown a seller.

## Demo

```bash
python3 planner.py demo
python3 planner.py dashboard
python3 planner.py plan --actions-per-day 5
```

The demo loads 14 listings (3 Fresh, 3 Watch, 3 Stale, 3 Dead, 2 Clearance)
with $5,339.00 of capital tied up, $2,326.00 of it in Dead + Clearance. The
top action is a Dead-bucket overstock markdown from $119.99 to $101.99 —
safely above its $78.96 floor. One demo listing is already below its floor
and correctly gets a "relist, do not markdown" action; another's 15% ladder
price is capped exactly at its $51.07 floor. Dates are generated relative to
today, so the demo always shows the same buckets and numbers.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

83 tests cover exact-cent fee/floor math, bucket boundaries, scoring, every
diagnosis branch, markdown capping at the floor, plan ranking/scheduling, CSV
aliases/dedup/bad rows, store atomicity/backup, exports, and CLI end-to-end.

## Technologies

Python 3 standard library only (`argparse`, `csv`, `json`, `dataclasses`,
`datetime`, `decimal`, `unittest`). No third-party dependencies.

## Project structure

```
planner.py                 CLI entry point
dead_stock/
  money.py                 integer-cents money, fee + profit-floor math
  models.py                Listing and Config
  engine.py                buckets, health score, diagnosis, repricing, plan
  csv_io.py                CSV import with header aliases
  reports.py               text / CSV / JSON / Markdown / HTML reports
  store.py                 atomic JSON store with .bak backup + history
  demo.py                  14-listing demo dataset
  cli.py                   argparse subcommands
examples/                  sample CSV + generated sample reports
tests/                     unittest suite (83 tests)
```

## Author

**Hasnaat Anjum** — AI Automation, Frontend Development, SEO & Digital
Marketing, eBay Dropshipping.

- GitHub: https://github.com/hasnaat-anjum
- LinkedIn: https://www.linkedin.com/in/hasnaat-anjum

## License

MIT — see [LICENSE](LICENSE).
