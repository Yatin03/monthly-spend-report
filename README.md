<p align="center">
  <img src="frontend/public/icon.svg" alt="Monthly Spend Report logo" width="96" height="96">
</p>

<h1 align="center">Monthly Spend Report</h1>

<p align="center">
  See where your money goes, what changed since last month, and why.
</p>

<p align="center">
  <a href="https://github.com/Yatin03/monthly-spend-report/actions/workflows/ci.yml"><img src="https://github.com/Yatin03/monthly-spend-report/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI status"></a>
  <a href="https://github.com/Yatin03/monthly-spend-report/releases"><img src="https://img.shields.io/github/v/release/Yatin03/monthly-spend-report" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-17363f" alt="MIT licence"></a>
  <img src="https://img.shields.io/badge/macOS-13%2B-17363f" alt="macOS 13 or newer">
</p>

Monthly Spend Report reads your bank and credit card statements on your own Mac and explains the
difference between two months, down to each transaction.

![The Monthly Spend Report overview with fictional data](docs/demo.png)

## Install

You need a Mac with Apple silicon and macOS 13 or newer. With [Homebrew](https://brew.sh):

```sh
brew tap Yatin03/monthly-spend-report https://github.com/Yatin03/monthly-spend-report
brew install --cask Yatin03/monthly-spend-report/monthly-spend-report
```

Or download `Monthly-Spend-Report.zip` from the
[latest release](https://github.com/Yatin03/monthly-spend-report/releases/latest), open it and move
the app to Applications.

The app is not signed with an Apple developer account, so macOS blocks it the first time. Try to
open it once, then choose **Open Anyway** in **System Settings > Privacy & Security**.

To build it yourself instead, you need [uv](https://docs.astral.sh/uv/). macOS does not block an app
you built on the same Mac:

```sh
git clone https://github.com/Yatin03/monthly-spend-report.git
cd monthly-spend-report
packaging/build-app.sh --install
```

Then open **Monthly Spend Report** from Applications. To look around first, choose **Sample > Open Sample
Data** in the menu bar. It has 12 fictional months across two banks and two cards, kept in memory
only.

If you prefer a terminal and your own browser:

```sh
uv tool install .
spendreport --demo
```

## Use it

| Command | What it does |
| --- | --- |
| `spendreport` | Opens the dashboard |
| `spendreport import <files>` | Reviews and saves statements from the terminal |
| `spendreport anonymise <file>` | Makes a fake copy of a statement that keeps only its layout |
| `spendreport --demo` | Opens the dashboard with fictional data |

For the best result, import every account for at least two full months. Monthly Spend Report compares complete
months only.

Add as many statement files at once as you like. Monthly Spend Report reads each one straight away and fills in
the bank, account type and dates. It asks only for what the file does not say, and you can correct
anything before you save.

The Overview answers these questions:

- **How much each month?** A chart of every month, for all accounts together or the one you choose.
- **What changed?** Compare any two months, or any two statements from the same card or account.
- **Where did most of it go?** A pie or bar chart by category or merchant.
- **How did it flow?** Three flow diagrams: money in and out, account to category, and category to
  merchant. Choose a band to see its transactions.
- **What am I paying quietly?** Subscriptions and their price rises, card and bank fees, and hidden
  charges such as GST on fees, forex markup, surcharges and convenience fees. Only charges printed
  on a statement can be found. A cost mixed into a price or an exchange rate cannot.
- **Which card paid?** A pie or bar chart by card and account. Every payment in the app also shows its card.

Common Indian merchants are recognised by name. Anything else stays Uncategorised until you set a
category in Label payments, which lists them by name with the biggest first. Your own choices always
come first.

**Make a backup** in Settings saves everything in one file, encrypted with a password you choose. Restore
it there on this Mac or another one. The database itself cannot be copied to another Mac, because its key
stays in this Mac's Keychain. The app does not keep the backup password, and nothing can recover it.

Imported something wrong? **Settings, Reset a month** deletes one month's transactions and lists the
statements to import again. Days of those statements in other months are kept.

## Supported formats

| Format | Status |
| --- | --- |
| CSV and TXT from any bank | Supported. Unusual columns can be mapped once and are remembered |
| Excel `.xlsx` from any bank | Supported, first sheet only |
| Excel `.xls` | Not supported. Save it as `.xlsx` or CSV |
| PDF with text, locked or not | Supported when it has a table of transactions. Check the review: layouts differ |
| Scanned PDF | Not supported |

PDF card statements print the dues, and Monthly Spend Report reads them. CSV and Excel exports rarely do. Type
them under **Change the name, type or dates** to check the statement and see what you owe.

If a PDF is not read correctly, `spendreport anonymise <file>` makes a fake copy with the same layout
that is safe to share once you have checked it.

## How the money is counted

- Paying a card bill, or moving money between your own accounts, is a transfer and not spending.
  Both sides are matched when the amount is equal, the dates are within three days, both
  descriptions read like a transfer, and there is only one possible match.
- A card payment without its other side is left out of spending and listed in Check these.
- Refunds and cashback reduce spending. They are not income.
- A purchase converted to EMI is not counted. Its instalments are.
- Overlapping statements do not repeat transactions. Two identical purchases both stay.
- A statement is "Verified" only when its printed totals match its rows exactly.

## Privacy

- Everything runs on your Mac. There is no telemetry and there are no external requests.
- The app and the command line share one database. The dashboard listens on 127.0.0.1 only and refuses requests from other websites.
- The database is encrypted with SQLCipher. Its key is in your macOS Keychain. If you lose that
  key, the data cannot be recovered.
- Statement files are read once and not kept.
- Account, card and phone numbers are never shown, exported or logged. The encrypted database keeps
  only their last four digits, to tell your accounts apart.
- PDF passwords are used to open the file and are never saved.
- Logs hold counts only.
- An exported CSV is not encrypted. Look after it.

`spendreport anonymise` shows the whole result before saving. Read it before you share it. A PDF is
rebuilt from its words and their positions only. Pictures, barcodes, QR codes, links and document
details are left out. If the PDF is locked, you are asked for its password, which is not stored.

## Add a bank

Bank wording for fees lives in `src/monthly_spend_report/core/fees.py`; add yours if one is missed.

CSV, Excel and most text PDFs need no code. If the columns are not recognised, map them on the Import screen. To
make a layout work for everyone, add its column names to `_KEYWORDS` in
`src/monthly_spend_report/parsers/table.py` and a fictional sample to `tests/test_statements.py`. Bank names are
in `src/monthly_spend_report/parsers/identify.py`, and PDF tables are read in `src/monthly_spend_report/parsers/pdftable.py`.

A parser turns a file's bytes into a `ParsedStatement` (`src/monthly_spend_report/core/types.py`), with signed
`Decimal` amounts where money out is negative. It does not match, categorise or save anything.
Call it from `parse_file` in `src/monthly_spend_report/parsers/__init__.py`.

Never commit a real statement. Run `spendreport anonymise` and check the result first.

## Work on it

```sh
uv sync
uv run ruff check src tests && uv run mypy && uv run pytest
cd frontend && npm ci && npm test && npm run build && npm run e2e
```

The built UI in `src/monthly_spend_report/static` is committed so that installing does not need Node. Run
`npm run build` after changing the UI.

MIT licence.
