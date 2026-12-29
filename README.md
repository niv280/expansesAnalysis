# 💰 Finance Dashboard

A personal finance dashboard for Israeli bank & credit-card transactions. It
**scrapes** your accounts (via [israeli-bank-scrapers](https://github.com/eshaham/israeli-bank-scrapers)),
lets you **categorise** spending with your own manually-defined categories, and
**visualises** income, expenses, savings and trends in an interactive
[Dash](https://dash.plotly.com/) web app.

---

## Features

- **Scrape** bank + credit-card accounts (Leumi, Beinleumi, Max, Visa Cal, …) with one **Fetch** button — incremental, so re-fetching only pulls new transactions. Each fetch re-reads the last few days (duplicates are skipped) and replaces stored *pending* rows with the provider's current list, so a charge is never counted next to its own settled version.
- **Manual categorisation** — click any slice to assign a category; rules are stored in `data/categories.json`.
- KPI cards, income-vs-expense trend, category breakdown, per-account spending, top expenses, and a summary table.
- **Ignore rules** to hide internal transfers / noise (by category or by individual transaction).
- **Add** manual transactions (rent, cash, …).
- **Investments tab** — drag in your broker exports to track the portfolio: allocation, profit/loss, dividends, cash flows and XIRR (see below).
- Dark / light theme.

## Project layout

```
transactions/
├── app.py                 # entry point:  python3 app.py
├── requirements.txt       # Python deps (6 libraries)
├── data/                  # CSV source of truth + categories.json + ignore_data.json
├── dashboard/             # the Dash application (Python package)
│   ├── config.py          #   paths, constants, behaviour flags
│   ├── loader.py          #   load CSVs -> clean expense/income frames
│   ├── categorize.py      #   category rules + JSON store
│   ├── filters.py         #   the single filter/categorise/ignore pipeline
│   ├── metrics.py         #   KPI + summary calculations
│   ├── charts.py          #   Plotly figure builders
│   ├── theme.py           #   dark/light palette
│   ├── layout.py          #   page layout + modals
│   ├── callbacks.py       #   all Dash callbacks
│   ├── scraper.py         #   Fetch orchestration -> Node scraper
│   ├── investments.py     #   broker-export parsing, storage + investment metrics
│   ├── invest_charts.py   #   Plotly figures for the Investments tab
│   ├── quotes.py          #   optional live market data (Yahoo Finance)
│   └── state.py           #   reloadable app state
├── src/                   # Node.js scraper (israeli-bank-scrapers + puppeteer)
│   ├── index.js
│   ├── scrape/scrapeWrapper.js      #   logs in, one account at a time
│   └── scrape/mergeTransactions.js  #   merges a fetch into the CSV (duplicates, pending rows)
└── tools/                 # data validation / comparison / backfill scripts
```

## Getting started

### Prerequisites
- Python 3.9+
- Node.js 20+ (for the scraper) — `npm install` once to fetch its dependencies.
- Google Chrome / Chromium (puppeteer uses it to scrape).

### Install
```bash
pip install -r requirements.txt      # Python dashboard
npm install                          # Node scraper
```

### Configure your accounts
Copy the example config and fill in your credentials:
```bash
cp .config.example.json .config.json
```
`.config.json` holds bank/credit-card credentials and is **git-ignored**. Set
`options.executablePath` to your Chrome binary if scraping can't find it. Each
`companyId` must be an `israeli-bank-scrapers` id (`leumi`, `beinleumi`, `visaCal`,
`max`, `hapoalim`, `isracard`, …) — the full list and the per-provider credential
fields are in the `_comment` block of `.config.example.json`.

The **Net Value** tab reads a hand-kept net-worth workbook; point `NETWORTH_FILE`
at your own copy (the default is a machine-specific OneDrive path). The other
`NETWORTH_*` knobs (start date, quote cache TTL, NVDA history range, split unit
factor) are documented in `dashboard/config.py`.

> ⚠️ Credentials are stored in plaintext on your machine. Keep the file private
> and never commit it. See "Security" below.

### Run
```bash
python3 app.py
```
Then open <http://127.0.0.1:8050> and press **Fetch** to scrape new transactions.

Environment overrides: `DASH_HOST`, `DASH_PORT`, `DASH_DEBUG=1`.

## How categorisation works

Transactions are matched to categories by their description, using the rules in
`data/categories.json` (`{"description": {raw_text: category}}`). Unmapped
descriptions show up under their raw text so you can click and assign them.
Near-duplicate category names (e.g. `food`/`Food`, `groc`/`Groceries`) are
merged automatically — see `CANONICAL_CATEGORIES` in `dashboard/categorize.py`.

Behaviour flags live in `dashboard/config.py`:
- `FOREIGN_AS_VACATION` — treat foreign-currency spend as "Vacation" (default `True`, matches historical behaviour).
- `SMART_MATCH` — also match descriptions by a normalised key so slight variations still categorise (default `False`).

## Investments tab

Unlike the spending tabs, this one is **not** scraped — you drop broker exports
onto it. Two export types are recognised, auto-detected from their header row:

| Export | Hebrew title | What it provides |
|---|---|---|
| Movements | `תנועות היסטוריות` | dividends, fees, interest, trades, deposits/withdrawals |
| Holdings | `נתוני חשבון` / `יתרות מקוונות` | current quantity, price, **cost basis**, weight per security |

**Either file loads on its own**, and the tab shows what that file can support —
the rest of the panels say what is missing rather than displaying zeros. But they
answer different questions, so drop in **both** for the full picture:

| | Movements only | Holdings only | Both |
|---|---|---|---|
| Dividends, fees, interest, cash flows | ✅ | — | ✅ |
| Portfolio value, allocation, P/L, holdings table | — | ✅ | ✅ |
| Dividend yield, XIRR | — | — | ✅ |

The split exists because the movements file only reaches back as far as your
broker exports (typically 3 years), so positions opened earlier have no purchase
rows in it — the holdings file is the only trustworthy source of cost basis.
Yield and XIRR need both: the income from one, the current value from the other.

Imports accumulate rather than replace. Movements are merged and de-duplicated
into `data/investments/journal.csv`, so each new export extends your history.
Holdings are stored one snapshot per as-of date under
`data/investments/snapshots/` — once you have two, the portfolio value-over-time
chart appears. Originals are kept in `data/investments/raw/`.

**What you get:** account value, cost basis, unrealised P/L, return on cost,
trailing-12-month dividends and yield, net deposits, fees, and an estimated XIRR;
allocation by asset class, largest positions, P/L per position, dividends per
month and per holding, and deposits/withdrawals over time (with in/out/net
totals that stay visible as you page through the table).

### Understanding your yield

Two charts answer "how am I actually doing", and they answer different questions:

- **How the return was earned** — a waterfall splitting total return into capital
  appreciation, dividends net of tax, interest, and fees. It starts at zero
  rather than at the cost basis, so the small components stay legible instead of
  vanishing against a multi-million base. For a portfolio like the sample one it
  shows price change contributing +17.44% and income a further +0.97%, for
  **+18.41% total** — i.e. dividends are worth about a point of return a year.
- **Return on cost by position** — percentage return per holding. The P/L chart
  next to it is in shekels and is therefore dominated by your biggest positions;
  this one shows which *picks* worked, regardless of size.

A third answers "what passive income can I expect":

- **Expected dividend income** — forward income per calendar month from the
  positions you hold today. Each holding's trailing-twelve-month dividend *per
  share* (from live market data) is multiplied by your current quantity, and the
  months come from each security's real payment dates — so the chart is lumpy
  (US ETFs cluster in Mar/Jun/Sep/Dec) rather than a flat twelfth of the annual
  figure. The withholding rate is derived from **your own** dividend history, not
  assumed, so the net figure reflects the treaty rate your broker actually
  applied. An **Expected / Month** KPI and per-holding `Div/yr ₪` and
  `Div Yield %` columns come from the same calculation.
  > Requires *Refresh live prices*. Israeli money-market and accumulating funds
  > are excluded because they do not distribute at all — that is correct, not a
  > gap. It is an estimate: companies cut and raise dividends.

The first two are exact, straight from the broker's cost basis. Note the periods differ:
capital appreciation is all-time on today's positions, while dividends, interest
and fees only cover the imported journal — the chart says so beneath itself.

**Reading the return numbers.** *Return on cost* comes straight from the broker
and is exact. *XIRR* (money-weighted annual return) needs an opening balance, and
for positions predating the export window there is none — it is estimated from
their cost basis, which understates what they were worth then and so flatters the
number. The **Deposits & withdrawals** table at the bottom shows exactly which
rows fed the calculation, so you can check it.

### Knowing when your data is out of date

A holdings snapshot is a point-in-time file, so it starts going stale the moment
the market moves. A status strip above the KPI cards shows all three sources at a
glance — **Holdings** (snapshot date + age), **Movements** (latest movement),
**Live prices** (positions priced, share of value, when fetched) — with a green,
amber or red dot each. Past 14 days the holdings pill turns amber and a banner
tells you to download a fresh `נתוני חשבון`; past 45 days both turn red.
Thresholds are `SNAPSHOT_FRESH_DAYS` / `SNAPSHOT_STALE_DAYS` in
`dashboard/investments.py`.

### Live prices (optional)

*Refresh live prices* pulls quotes from Yahoo Finance and does two things:

1. Fills the `Day %` and `vs 52w High %` columns — the broker export reports a
   0.00% daily change for US-listed holdings, since Tel Aviv publishes those only
   after its own session.
2. Adds a **Live Value** KPI: foreign positions re-priced at
   `qty × live price × live USD/ILS`, with Tel Aviv listings keeping their
   snapshot price. The card shows the drift against the snapshot and **what share
   of the portfolio is actually live**, because that blend is only partial.

> ⚠️ Live prices **cannot** substitute for a holdings export. Yahoo has no usable
> quote for Israeli funds — roughly 63% of a typical portfolio here — so the
> re-priced share is small (~35% in practice). It refreshes what you already
> know; it does not discover positions.

Symbols are recovered from the journal's foreign-purchase rows, with a small
alias table in `dashboard/quotes.py` for holdings bought before the window.
Anything unmappable stays blank, and no network access leaves the rest of the tab
unaffected.

### Why the journal cannot replace the holdings file

Reconstructing positions from the movements file alone was measured against the
holdings file as ground truth, and it does not hold up: **12% of portfolio value
is unreconstructable**, 7 of 20 positions are missing entirely (they predate the
export window), and the largest ETFs come out ~30% short — VOO reconstructs at
147 shares against 209 held. The `מ/מטח`/`ק/מטח` money-market switches also book
gross legs that produce phantom positions. A silently-wrong number is worse than
a blank panel, so the tab asks for the holdings file instead of guessing.

## Tools (`tools/`)

Read-only data helpers for keeping your history complete:
```bash
python3 tools/validate_data.py     # find date gaps / missing history
python3 tools/compare_data.py      # compare existing data vs a fresh scrape
python3 tools/merge_missing.py     # backfill missing transactions
```

Offline checks (synthetic data, no bank login):
```bash
node tools/check_merge.mjs         # the scraper's CSV merge
python3 tools/check_pending.py     # pending-row handling, fetch planning, Fetch summary
```

## Security

- `.config.json` (credentials) and `data/` — including everything you upload to
  the Investments tab — are git-ignored. So are every other `.config.*` file,
  editor swap files (`*.swp`/`*.swo`), any `*.csv`, and the local-only `legacy/`
  and `tools/*.md` notes. Only the placeholder `.config.example.json` is tracked;
  this repository is public, so never commit a real config or exported data.
- Passwords are stored **in plaintext** — this is a local, single-user tool.
  Consider filesystem encryption or an OS keychain if you need stronger
  protection.
- Each **Fetch** hands the Node scraper a one-off copy of the config (the
  credentials plus the planned per-account start dates). That copy is written
  to a private temp file (mode 0600, system temp dir), never into the project
  tree, and is deleted as soon as the scrape finishes.
- Run with `DASH_DEBUG=1` only while developing (never expose the debug server).
