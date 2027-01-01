# 💰 Finance Dashboard

A personal finance dashboard for Israeli bank & credit-card transactions. It
**scrapes** your accounts (via [israeli-bank-scrapers](https://github.com/eshaham/israeli-bank-scrapers)),
lets you **categorise** spending with your own manually-defined categories, and
**visualises** income, expenses, savings and trends in an interactive
[Dash](https://dash.plotly.com/) web app.

![The dashboard: KPI tiles and the income vs expenses trend](docs/img/dashboard-dark.png)

<sub>All screenshots show made-up demo data (`tools/make_demo_data.py`).</sub>

---

## Two ways to use it

| | Desktop dashboard | Browser dashboard |
|---|---|---|
| Where it runs | On your computer, at `http://127.0.0.1:8050` | In a browser tab, from GitHub Pages — any device, your computer can be off |
| Fetch from the banks | ✅ | — (needs the desktop) |
| View, filter, categorise, comment, ignore, add entries | ✅ | ✅ |
| Investments and Net Value tabs | ✅ | ✅ (live prices are refreshed on the desktop) |
| Where the data lives | A `data/` folder (local, or linked into OneDrive) | The same folder, in your personal OneDrive |
| Cost | Free | Free |

Start with the desktop dashboard: it is the only part that can scrape, and it works
on its own. The browser dashboard is an optional second step that shows the same
data from anywhere.

![How the parts fit together: the home computer fetches from the banks into a OneDrive folder; the desktop and the browser dashboards both read and edit that folder](docs/img/architecture.svg)

## Features

- **Scrape** bank + credit-card accounts (Leumi, Beinleumi, Max, Visa Cal, American Express, …) with one **Fetch** button — incremental, so re-fetching only pulls new transactions. Each fetch re-reads the last few days (duplicates are skipped) and replaces stored *pending* rows with the provider's current list, so a charge is never counted next to its own settled version.
- **Automatic daily Fetch** while the desktop dashboard is running, with a brake that stops retrying a failing login.
- **Fetch summary** — a pop-up after every Fetch lists, per login, what was found, what was new and what failed (including "blocked by the provider's bot protection").
- **Manual categorisation** — click any slice to assign a category; rules are stored in `data/categories.json`.
- KPI cards, income-vs-expense trend, category breakdown, per-account spending, top expenses, and a summary table.
- **Ignore rules** to hide internal transfers / noise (by category or by individual transaction); credit-card settlement lines on the bank side are removed automatically.
- **Add** manual transactions (rent, cash, …).
- **Month alignment** — a salary or rent that lands a day or two across a month boundary is counted in the month it belongs to, without changing the stored date (see below).
- **Investments tab** — drag in your broker exports to track the portfolio: allocation, profit/loss, dividends, cash flows and XIRR (see below).
- **Net Value tab** — charts a hand-kept net-worth workbook.
- **Browser version** — the same app on GitHub Pages, reading your data from your own OneDrive (see below).
- Dark / light theme.

## Screenshots

| | |
|---|---|
| ![Income sources and expense categories as donut charts](docs/img/breakdown-dark.png) | ![Category details pop-up with a category dropdown per transaction](docs/img/category-details.png) |
| **Where the money goes** — click a slice to open its transactions | **Category details** — set a category or comment per row, for one transaction or for every one with that description |
| ![The same dashboard in light mode](docs/img/dashboard-light.png) | ![Sign-in screen of the browser version](docs/img/sign-in.png) |
| **Light mode** — one switch in the header | **Browser version** — what anyone without your Microsoft account sees |

## Try it with demo data

No bank logins needed: this builds the browser version locally and feeds it a
made-up data folder.

```bash
python3 tools/make_demo_data.py /tmp/finance-demo
```
```bash
python3 tools/build_web.py
```
```bash
python3 tools/web_dev_server.py /tmp/finance-demo
```
Then open <http://127.0.0.1:8770/?dev>. Edits you make are written into that demo folder.

## Project layout

```
transactions/
├── app.py                 # entry point:  python3 app.py
├── requirements.txt       # Python deps
├── data/                  # CSV source of truth + categories.json + ignore_data.json (git-ignored; may be a link into OneDrive)
├── dashboard/             # the Dash application (Python package)
│   ├── config.py          #   paths, constants, behaviour flags
│   ├── loader.py          #   load CSVs -> clean expense/income frames
│   ├── alignment.py       #   month alignment: once-a-month payments across a month boundary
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
│   ├── networth.py        #   Net Value tab: reads the net-worth workbook
│   ├── quotes.py          #   optional live market data (Yahoo Finance)
│   ├── state.py           #   reloadable app state
│   └── assets/            #   ui.css / ui.js (themes, motion), logo
├── src/                   # Node.js scraper (israeli-bank-scrapers + puppeteer)
│   ├── index.js
│   ├── scrape/scrapeWrapper.js      #   logs in, one account at a time
│   └── scrape/mergeTransactions.js  #   merges a fetch into the CSV (duplicates, pending rows)
├── scripts/
│   ├── apply-cal-login-fix.cjs      #   re-applies a Visa Cal login fix to the scraper library
│   └── config-vault.mjs             #   encrypts / decrypts / edits the bank-login config
├── web/                   # browser version: sign-in page, OneDrive access, in-tab Python start-up
├── .github/workflows/pages.yml      # builds and publishes the browser version
└── tools/                 # build_web.py, web_dev_server.py, data validation and offline checks
```

# Setup guide

## Reproduce the full setup in one pass

This is the setup the project is actually run with: the code in your own GitHub
repository, the data and encrypted logins in your personal OneDrive, the desktop
dashboard for Fetch, and the browser dashboard on GitHub Pages. The checklist below
is the short version; each step links to the part that explains it.

You need your **own copy of the repository** (a fork), not just a clone of this one:
GitHub Pages publishes from your repository, and the sign-in must use your own
Microsoft app registration.

| # | Step | Where | Details |
|---|---|---|---|
| 1 | Fork this repository on GitHub, then clone your fork | GitHub, terminal | Part 1, step 2 |
| 2 | `pip install -r requirements.txt` and `npm install` | terminal | Part 1, step 2 |
| 3 | Copy `.config.example.json` to `.config.json` and add your logins | editor | Part 1, step 3 |
| 4 | `python3 app.py`, open `http://127.0.0.1:8050`, press **Fetch** | terminal, browser | Part 1, step 4 |
| 5 | Move `data` into `OneDrive/FinanceDashboard/data`, link it back, encrypt the logins into OneDrive and delete the plain file | terminal | Part 2 |
| 6 | Register a Microsoft app (personal accounts, single-page application, redirect `https://<you>.github.io/<your-fork>/`) | entra.microsoft.com | Part 3, step 2 |
| 7 | Put the client id and your data folder path in `web/settings.js`, commit and push | editor, terminal | Part 3, step 3 |
| 8 | Repository **Settings → Pages → Source: GitHub Actions**, then re-run the publish run | GitHub | Part 3, step 4 |
| 9 | Open `https://<you>.github.io/<your-fork>/` and sign in: the dashboard loads from your OneDrive | browser | Part 3, step 5 |

The whole thing as commands, after the fork exists (replace the `<...>` parts; under
WSL `<OneDrive>` is `/mnt/c/Users/<you>/OneDrive`):

```bash
git clone https://github.com/<you>/<your-fork>.git && cd <your-fork>
pip install -r requirements.txt && npm install
cp .config.example.json .config.json          # then edit it: add your logins
python3 app.py                                # open http://127.0.0.1:8050, press Fetch, then stop it (Ctrl+C)

# data: into OneDrive, linked back
mkdir -p "<OneDrive>/FinanceDashboard"
mv data "<OneDrive>/FinanceDashboard/data"
ln -s "<OneDrive>/FinanceDashboard/data" data

# logins: encrypted, in OneDrive, next to (not inside) the data folder
node scripts/config-vault.mjs init            # save ~/.config/finance-dashboard/vault.key in your password manager
node scripts/config-vault.mjs encrypt .config.json "<OneDrive>/FinanceDashboard/.config.vault.json"
ln -s "<OneDrive>/FinanceDashboard/.config.vault.json" .config.vault.json
node scripts/config-vault.mjs keys .config.vault.json && rm .config.json

# browser version: after registering the app, set clientId and dataFolder
# ("FinanceDashboard/data") in web/settings.js
git commit -am "Use my app registration" && git push
# ...enable Pages (Source: GitHub Actions), re-run the publish run, sign in on the page...
python3 app.py
```

What ends up where:

| Thing | Location | In git? |
|---|---|---|
| Code, including `web/settings.js` with your client id | Your GitHub repository | Yes |
| Transactions, categories, rules | `OneDrive/FinanceDashboard/data` (linked as `data`) | No |
| Encrypted logins | `OneDrive/FinanceDashboard/.config.vault.json` (linked as `.config.vault.json`) | No |
| Key for the logins | `~/.config/finance-dashboard/vault.key` on your computer | No |

On a second computer, clone your fork, install, recreate the two links, and copy the
key file across; no data needs to be copied by hand.

## Part 1 — Desktop dashboard (required)

Works on Linux, macOS, and Windows through WSL.

### 1. Prerequisites
- Python 3.9+
- Node.js 20+
- Google Chrome / Chromium (the scraper drives a real browser). `npm install` downloads one
  under `~/.cache/puppeteer/` if you have none.

### 2. Get the code and install
```bash
git clone https://github.com/<you>/<your-fork>.git && cd <your-fork>
```
```bash
pip install -r requirements.txt
```
```bash
npm install
```
Always use plain `npm install`. It also re-applies a small login fix for Visa Cal;
`npm install <package>` or `npm update` skip that step (Fetch re-applies it anyway).

### 3. Add your bank and card logins
```bash
cp .config.example.json .config.json
```
Edit `.config.json`:

- One entry per login under `credentials`. `companyId` must be an
  `israeli-bank-scrapers` id (`leumi`, `beinleumi`, `visaCal`, `max`, `hapoalim`,
  `isracard`, `amex`, …); the full list is in the `_comment` block of the example file.
- Most providers take `username` + `password`. Some use other fields — for example
  American Express and Isracard take `id`, `card6Digits` and `password` (create a
  permanent password on the provider's site; a one-time SMS code cannot be used).
- **Every entry needs a `username`**, even when the provider does not log in with one:
  it names the data file (`transactions_<companyId>_<username>_<account>.csv`). Use a
  short label of letters and digits, **without underscores**.
- `options.startDate` is how far back the first Fetch of a new account goes.
- `options.executablePath` is the Chrome binary, e.g.
  `~/.cache/puppeteer/chrome/linux-<version>/chrome-linux64/chrome`.

`.config.json` holds passwords in plain text and is git-ignored. Part 2 shows how to
keep it encrypted instead.

### 4. Run it
```bash
python3 app.py
```
Open <http://127.0.0.1:8050> and press **Fetch**. The first Fetch pulls the full
history from `startDate` and can take several minutes; a pop-up then reports each
login. Later fetches continue from a week before the last stored transaction.

If a login fails, read the pop-up before retrying — repeated failed logins can lock
an account. "Blocked by the provider's bot protection" means the provider refused
the automated browser; retrying immediately does not help.

Environment overrides: `DASH_HOST`, `DASH_PORT`, `DASH_DEBUG=1`. The app does not
reload on code changes: restart it after editing Python files.

### Automatic Fetch

While the desktop dashboard is running it fetches by itself **once a day**, at the
first opportunity after 07:00 (so if the computer was off or asleep, it runs when
it is back). A line under the control bar shows the last Fetch, manual or automatic,
and the browser dashboard shows the same line.

Two rules protect your accounts from lockouts:

- only one automatic attempt per day, whatever the outcome — it never retries in a loop;
- a login that failed twice in a row is left out of automatic runs until you press
  **Fetch** yourself and it succeeds.

Settings: `FINANCE_AUTO_FETCH=0` turns it off, `FINANCE_AUTO_FETCH_HOUR=9` moves the
hour. To have it run every day, start the dashboard at login (for example a Startup
shortcut on Windows, a systemd user service on Linux, or a LaunchAgent on macOS).

### 5. Start categorising
Click a slice of the expense donut, pick a category for a row in the pop-up, and
choose whether it applies to every transaction with that description or only to
that one. See "How categorisation works" below.

### 6. Optional: Net Value tab
The tab reads a hand-kept net-worth workbook. Point `NETWORTH_FILE` at your copy:
```bash
NETWORTH_FILE=/path/to/Finance_summary.xlsx python3 app.py
```
The other `NETWORTH_*` settings are documented in `dashboard/config.py`.

## Part 2 — Keep the data and logins in OneDrive (optional, needed for Part 3)

This gives you an off-machine copy with version history, and it is what the browser
dashboard reads. Use a **personal** OneDrive, not a work or school one.

### 1. Move the data folder and link it back
With the dashboard stopped (`<OneDrive>` is your synced OneDrive folder, e.g.
`/mnt/c/Users/<you>/OneDrive` under WSL):
```bash
mkdir -p "<OneDrive>/FinanceDashboard" && mv data "<OneDrive>/FinanceDashboard/data"
```
```bash
ln -s "<OneDrive>/FinanceDashboard/data" data
```
In Windows Explorer, right-click that folder → **Always keep on this device**, so the
files are never cloud-only placeholders. Any folder in your OneDrive will do; the
browser dashboard (Part 3) is told where it is in `web/settings.js`.

### 2. Encrypt the logins
```bash
node scripts/config-vault.mjs init
```
creates a key at `~/.config/finance-dashboard/vault.key`. **Save a copy of that key in
your password manager**: without it the encrypted file cannot be opened.
```bash
mkdir -p "<OneDrive>/FinanceDashboard"
```
```bash
node scripts/config-vault.mjs encrypt .config.json "<OneDrive>/FinanceDashboard/.config.vault.json"
```
```bash
ln -s "<OneDrive>/FinanceDashboard/.config.vault.json" .config.vault.json
```
Check that it reads back (prints field names only, never values), then delete the
plain file:
```bash
node scripts/config-vault.mjs keys .config.vault.json
```
```bash
rm .config.json
```
Fetch now uses the encrypted file. To change a login later:
```bash
node scripts/config-vault.mjs edit .config.vault.json
```
It decrypts to memory-backed temporary storage, opens `$EDITOR` (nano by default) and
re-encrypts when you save.

Keep the encrypted file **outside** the folder you will share with the browser app in
Part 3, so that app cannot reach it at all.

## Part 3 — Browser dashboard on GitHub Pages (optional)

The page on GitHub Pages contains only code. After you sign in with your personal
Microsoft account it downloads your data folder from OneDrive into the browser tab,
runs the same Python app there, and saves your edits back to OneDrive. Nothing is
sent to GitHub. The page only lists, reads and writes the data folder named in
`web/settings.js`; the permission it asks for is explained in step 3.

### 1. Fork the repository
The site is published from your own repository, at
`https://<you>.github.io/<your-fork>/`. The repository can be public: it holds no data.

### 2. Register the app with Microsoft (free)
At <https://entra.microsoft.com> → **App registrations** → **New registration**:

- **Name:** `Finance Dashboard` (shown on the Microsoft approval screen).
- **Supported account types:** *Personal Microsoft accounts only*.
- **Redirect URI:** platform **Single-page application**, value
  `https://<you>.github.io/<your-fork>/` (with the trailing slash).
- No client secret and no extra API permissions are needed.

Copy the **Application (client) ID**. If Microsoft asks you to create a free Azure
account first, registering an app does not incur charges.

### 3. Put your client id and data folder in the code
In `web/settings.js`:

- replace the value of `clientId` with yours (it is an identifier, not a secret);
- set `dataFolder` to where your data folder is in OneDrive, as a path from the top
  of the OneDrive, for example `FinanceDashboard/data`.

Then commit and push:
```bash
git commit -am "Use my app registration" && git push
```

`scopes` in the same file decides how much of your OneDrive the sign-in may reach:

| `scopes` value | The sign-in can reach | `dataFolder` is |
|---|---|---|
| `Files.ReadWrite` (as shipped) | Your whole OneDrive | A path from the top of the OneDrive; the data can stay wherever you keep it |
| `Files.ReadWrite.AppFolder` | Only `Apps/Finance Dashboard/`, a folder OneDrive creates at the first sign-in | A path inside that folder, e.g. `data`; the data folder has to be moved there |

The first is simpler; the second is the narrower permission. With either, the page's
code only ever touches the data folder: every OneDrive request is checked to be an
address inside it before the sign-in token is attached, paths containing `..` and the
like are refused, and shortcuts to folders elsewhere are not followed
(`web/storage.js`, checked by `tools/check_storage.mjs`). Microsoft offers no
permission for "one folder of my choice", so with `Files.ReadWrite` this limit is
kept by the code, not by Microsoft.

### 4. Turn on GitHub Pages
In **your repository** (not your account settings): **Settings → Pages → Build and
deployment → Source: GitHub Actions**. Leave "Custom domain" empty. Then open the
**Actions** tab and re-run the "Publish browser dashboard" run if it failed before
Pages was enabled. Every later push that touches the dashboard republishes the site.

### 5. Sign in
Open `https://<you>.github.io/<your-fork>/`, click **Sign in with Microsoft** and
approve the request. The dashboard takes about 15–20 seconds to start. If the page
says the data folder was not found, check `dataFolder` in `web/settings.js` and that
OneDrive has finished uploading the folder.

If you chose `Files.ReadWrite.AppFolder`, the first sign-in creates
`Apps/Finance Dashboard/` in your OneDrive. Stop the desktop dashboard, move the data
folder into it, point the project's `data` link at the new place, and reload the page.

### Using both
- After a Fetch on the desktop, reload the browser page: it reads the data once at start-up.
- Edits in the browser are saved to OneDrive within a second ("Saved to OneDrive ✓").
  Restart or reload the desktop dashboard to see them there.
- If a file changed in OneDrive after the page loaded, the page does not overwrite it;
  it asks you to reload instead.
- **Fetch** and **Refresh live prices** only work on the desktop.

More detail on the browser version, and how to try it locally against a copy of your
data, is in [`web/README.md`](web/README.md).

## Troubleshooting

| Symptom | What to do |
|---|---|
| Fetch pop-up: "needs a username without underscores" | Add or fix `username` in that login's entry |
| A login is "blocked by the provider's bot protection" | Do not retry in a loop; try later, and check for a newer `israeli-bank-scrapers` release |
| Visa Cal login fails after changing npm packages | Run `npm install` (plain) or `node scripts/apply-cal-login-fix.cjs` |
| "Could not open the encrypted login config" | The key file is missing or does not match; restore `~/.config/finance-dashboard/vault.key` |
| Browser page: "OneDrive folder … was not found" | Check `dataFolder` in `web/settings.js` (Part 3 step 3) and wait for OneDrive to upload |
| Browser page: "These files changed elsewhere" | Reload the page; your last edit was not saved |
| Microsoft sign-in error about the redirect URI | The URI in the app registration must equal the page address exactly, including the trailing slash, and be of type *Single-page application* |
| Publish run fails at "deploy" | Pages source is not set to **GitHub Actions** in the repository settings |

## How categorisation works

Transactions are matched to categories by their description, using the rules in
`data/categories.json` (`{"description": {raw_text: category}}`). Unmapped
descriptions show up under their raw text so you can click and assign them.
Near-duplicate category names (e.g. `food`/`Food`, `groc`/`Groceries`) are
merged automatically — see `CANONICAL_CATEGORIES` in `dashboard/categorize.py`.

Behaviour flags live in `dashboard/config.py`:
- `FOREIGN_AS_VACATION` — treat foreign-currency spend as "Vacation" (default `True`, matches historical behaviour).
- `SMART_MATCH` — also match descriptions by a normalised key so slight variations still categorise (default `False`).

## Month alignment

A monthly payment does not always land in its own month. A salary for June can
arrive on 30 June or on 2 July; rent for February can leave on 30 January.
Counted by date alone, one month then shows the payment twice and the month
next to it not at all, which distorts income, spending and savings for both.

The dashboard corrects this with one rule that runs over every row of every
account. There is no list of categories or descriptions to maintain; the rule
ends up catching recurring payments because of how they look in the data.

A row is counted in the neighbouring month when all of these hold:

1. **Two here, none next door.** A month holds exactly two rows with the same
   description (income and expenses are looked at separately), and the month
   directly before or after holds none.
2. **Close to the boundary.** The row nearest to the empty month is within
   5 days of it.
3. **It is a monthly payment.** Of the 6 nearest other months, at least 4 hold
   exactly one row with that description, and the row is of the usual size for
   it (within 3 times the typical amount). A shop visited twice in one month
   with no monthly history is left alone, and so is everyday spending such as
   groceries, which appears many times a month.

A payment that is late two months running is followed too: each row shifts by
one month until the empty month is reached.

### What changes and what does not

- **The transaction files are never changed.** Every row keeps the date the
  bank or card company gave it. The dashboard only counts the row under a
  different month in the month and year filters, the charts and the averages.
- **The details table shows the real date.** A moved row carries the comment
  `Counted in Jul 2026 (automatic month alignment)`.
- **What was moved is written to `data/month_alignment.json`**, rebuilt from the
  data every time the desktop dashboard loads:

  ```json
  {
    "rule": {"boundary_days": 5, "surrounding_months": 6, "min_regular_months": 4, "amount_factor": 3},
    "keep_in_place": [],
    "moved": [
      {"account": "bank user 1234", "date": "2030-07-02", "description": "Salary",
       "amount": 9100.0, "identifier": "17", "counted_in": "2030-06"}
    ]
  }
  ```

- **To stop a description from being moved**, add it to `keep_in_place` in that
  file (for example `"keep_in_place": ["Salary"]`) and reload. That list is the
  only part of the file that is yours to edit; the rest is overwritten.
- The browser version applies the same rule and honours `keep_in_place`, but
  does not write the file.

### Limits

- A month can only be corrected once the second payment is on file. If
  December's salary arrives on 2 January, December shows no salary until that
  row has been fetched.
- A new recurring payment needs a few months of history before it qualifies.
- Matching is on the description text. If the bank changes the wording, the
  history starts again.
- Where the history itself has holes (several months with no such payment),
  the rule does not guess and leaves the rows where they are.

The thresholds are the `ALIGN_*` settings in `dashboard/config.py`.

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
  vanishing against the size of the portfolio. As an illustration, it might show
  price change contributing +15% and income a further +1%, for **+16% total**.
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
> quote for Israeli funds, which are often the larger part of a portfolio held
> through an Israeli broker, so the re-priced share can be small. It refreshes
> what you already know; it does not discover positions.

Symbols are recovered from the journal's foreign-purchase rows, with a small
alias table in `dashboard/quotes.py` for holdings bought before the window.
Anything unmappable stays blank, and no network access leaves the rest of the tab
unaffected.

### Why the journal cannot replace the holdings file

Reconstructing positions from the movements file alone was measured against the
holdings file as ground truth, and it does not hold up: a meaningful share of the
portfolio value cannot be reconstructed, positions bought before the export window
are missing entirely, and holdings that were built up over many years come out
well short of the real quantity. The `מ/מטח`/`ק/מטח` money-market switches also book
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
python3 tools/check_autofetch.py   # automatic Fetch: schedule, pausing, status line
python3 tools/check_alignment.py   # month alignment
node tools/check_storage.mjs       # browser version: OneDrive requests stay inside the data folder
```

## Security

- **Nothing private is in the repository.** `data/` (including everything uploaded to
  the Investments tab), every `.config.*` file, editor swap files, any `*.csv`, the
  built `site/` folder and local-only notes are git-ignored. Only the placeholder
  `.config.example.json` is tracked. The repository can be public; never commit a
  real config or exported data.
- **Logins.** `.config.json` stores passwords in plain text. Prefer the encrypted
  vault from Part 2 (AES-256-GCM; a wrong key or a modified file fails loudly). The
  key lives only on your machine.
- **During a Fetch** the Node scraper gets a one-off copy of the config in a private
  temp file (mode 0600, system temp dir), deleted as soon as the scrape finishes.
  Passwords, ids and provider error pages are removed from the log.
- **Browser version.** The published site is code only. Sign-in uses the OAuth
  authorization-code flow with PKCE directly against Microsoft, with no client secret
  and no third-party sign-in library. The permission requested is set in
  `web/settings.js`. As shipped it is `Files.ReadWrite`: the sign-in could reach your
  whole OneDrive, although the page's code only touches the data folder. With
  `Files.ReadWrite.AppFolder` the sign-in is limited to the page's own OneDrive folder
  and cannot see anything else (Part 3 step 3). The encrypted logins stay unreadable
  either way: their key is only on your computer. Tokens are kept in the tab's session
  storage and are gone when the tab closes. Anyone else opening the page gets a sign-in
  screen and nothing more.
- The page loads Python (Pyodide) and its packages from public CDNs at pinned
  versions. That is the trust boundary of the browser version: use the desktop
  dashboard only if you would rather not depend on it.
- Run with `DASH_DEBUG=1` only while developing (never expose the debug server).
