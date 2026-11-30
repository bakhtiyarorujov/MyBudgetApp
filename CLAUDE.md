# Budget

Single-user Django app for one private lender: loans to customers, monthly repayments, profit, and cash in AZN/USD/EUR. Deployed to PythonAnywhere (free account, SQLite).

## Where things live
- **Spec (source of truth):** `Budget new Django app spec.pdf` in the repo root. Its "Decisions (30 November 2026)" table overrides the rest. On data and behaviour the spec wins; on look and layout the Stitch screens win.
- **Stitch reference screens + DESIGN.md:** `design/stitch/` (static mockups, not served). Use them for layout, spacing, colours, type and components only. Their names, numbers, images and extra features (credit limits, risk grades, payment channels, reminders, ⌘K, notification bell, currency header chips) are mock content: do not build them.

## Run locally
```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # then set SECRET_KEY
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
make run                        # http://127.0.0.1:8000/
```
Settings: `config/settings/{base,dev,prod}.py` (default `dev`; the WSGI file defaults to `prod`).

## CSS (Tailwind v3, standalone CLI, no Node)
- `scripts/get-tailwind.sh` downloads the CLI to `bin/` (git-ignored).
- `make css` builds `static/css/app.css` (minified, **committed**). `make css-watch` while editing templates.
- Colours are CSS variables in `static/src/input.css` (`:root` light, `.dark` dark) mapped in `tailwind.config.js` as `rgb(var(--c-x) / <alpha-value>)`. Breakpoint `desk:` = 960px (sidebar above, bottom tab bar + cards below).
- No Tailwind CDN. htmx and Chart.js are vendored in `static/vendor/`.

## Translations
- `make messages` re-extracts strings into `locale/az/LC_MESSAGES/django.po` and compiles them (needs GNU gettext). Write every new visible string with `{% translate %}` / `gettext`, then fill the new `msgstr` entries. `.mo` files are not committed; the release script runs `compilemessages`.
- `apps/core/tests/test_translations.py` fails on any untranslated/fuzzy entry or broken `%(placeholder)s`, and renders the main pages in Azerbaijani (those tests skip when msgfmt is missing).

## Tests
`make test` (pytest + pytest-django + factory_boy). The Playwright end-to-end test (`apps/core/tests/test_e2e.py`) runs when `playwright` is installed (`pip install -r requirements-dev.txt`; set `E2E_CHROME=/path/to/chrome` if Playwright has no browser of its own) and is skipped otherwise. Every business rule in the spec gets a unit test; every page gets a logged-in 200 / logged-out redirect test. Run them before calling a phase done.

## Ground rules
- Python 3.12, Django 5.2 LTS, SQLite. Apps under `apps/` (accounts, customers, loans, treasury, reports, core). Templates in `templates/`, reusable pieces in `templates/components/`.
- Money is `DecimalField(14, 2)`. Loans and payments are AZN only; conversion is only for USD/EUR reserves.
- Business logic lives in each app's `services.py` / `selectors.py`, never in signals or views. Every balance comes from the `CashEntry` ledger. Every money write is inside `transaction.atomic()`.
- Monthly payment is typed by the user. "Paid late" is a manual checkbox. Only the latest payment of a loan can be deleted. Pots may go negative.
- Every visible string is translatable (EN + AZ). `TIME_ZONE = "Asia/Baku"`. `LoginRequiredMiddleware` protects everything except login (and `set_language`, so the login page can switch language).
- Light and dark mode from CSS variables. State-changing actions are POST + CSRF; destructive actions use the confirm modal.
- Secrets come from `.env` (see `.env.example`). `.gitignore` excludes `.env`, `db.sqlite3`, `media/`, `staticfiles/`, `.venv/`.
- Don't invent features that aren't in the spec. If unclear, take the smallest reasonable choice and note it.

## Build plan
1 Skeleton (done) · 2 Customers (done) · 3 Loans and payments (+PDF) (done) · 4 Treasury and rates (`fetch_rates`) (done) · 5 Dashboard and reports (done) · 6 Polish and AZ translations (done) · 7 `import_legacy`, PythonAnywhere files, `backup_db` (done). One phase at a time; commit and summarise at the end of each.

## Spec choices made so far (Phase 1)
- Nav links for pages not built yet render disabled (see `apps/core/context_processors.py`) and light up automatically when their URL names exist.
- Mobile tab bar: Dashboard, Customers, Loans, Payments + More (Reports, Treasury, Settings, language, sign out).
- Extra tokens beyond Stitch: `success`, `info` (+ `-container` / `on-*-container`) and `on-action` (text on the orange button: white in light, dark in dark mode).
- Settings page has language, theme and password change. "Default term" is added with the loan form (needs a User field).
- Top-bar search is the visual shell only; the htmx search endpoint (`core:search`) comes with Customers/Loans.

## Spec choices made in Phase 2 (Customers)
- Loan-derived customer columns (active loans, totals, delayed, revenue, reliability, collection rate) come from `customers/selectors.with_loan_stats`, which returns zeros until the Loan model exists. Phase 3 replaces that one function with real aggregates; the tabs (Active / Delayed / Paid off / No loans) already filter on those columns.
- Archiving is a checkbox on the edit form (no separate URL in the spec). Archived customers are hidden from the list, summary and search but their profile URL still works.
- FIN: 7 letters/digits, upper-cased; unique only when set (conditional constraint).
- Search is case-insensitive for ASCII only (SQLite `icontains`); Azerbaijani letters such as ə, ı match by exact case.
- Status tabs and pagination are normal links; the search box and sort use htmx and update the URL. CSV export follows the current filters and neutralises spreadsheet formulas.

## Spec choices made in Phase 3 (Loans and payments)
- `treasury.CashEntry` exists now (loans and payments write to the ledger); the rest of treasury (investments, cash out, transfers, rates, page) is Phase 4. `treasury.selectors.balance()` / `available_lending()` are the only balance readers.
- One health rule: `loans.services.loan_health()` (active / delayed / completed / cancelled). The list, tabs, stats and customer figures all call it (customer "delayed" goes through `loans.selectors.delayed_loan_ids()`). A late-ticked payment or an overdue unpaid installment on an active loan means Delayed.
- Overdue = unpaid installment with due date before today on an active loan. Due soon = within 7 days (spec assumption), active loans only. Completed/cancelled loans show unpaid installments as Upcoming.
- Only active loans take payments. Cancelled is terminal (no reopen); only a completed loan can be reopened. Cancel keeps all cash history. Delete is offered only when a loan has no payments.
- Editing a loan: principal and start date update the same disbursement entry; payments' stored due dates follow a changed start date; the term can't go below the payments already recorded, and setting it equal to them completes the loan.
- Loan codes: `L-<year of creation>-NNN`, running number per year.
- Customer figures: cancelled loans are excluded from loaned / remaining / monthly / revenue (revenue = monthly × term − principal, i.e. expected, not realised); payments already received still count as paid. Reliability = no late payment and nothing delayed.
- "Due this month" = installments due this month on non-cancelled loans (unpaid ones only while active); "received" = those with a payment. The Phase 5 dashboard card reuses `loans.selectors.monthly_due`.
- Record-payment modal is an htmx-loaded `<dialog>`; without JS `/payments/new/` renders a normal page. Choosing a loan in the picker reloads the modal for that loan.
- PDF statement uses bundled DejaVu fonts (`apps/loans/fonts/`) so Azerbaijani letters print; amounts say "AZN" because DejaVu has no ₼ glyph.

## Spec choices made in Phase 4 (Treasury and exchange rates)
- Investments and cash outs only target the three reserves (AZN, USD, EUR); Available AZN changes only through loans, payments and transfers (and the import adjustment in Phase 7). Pots may go negative and show in red.
- Transfer form: amount sent + rate + a "Flip rate" button (`1 FROM = x TO` or `1 TO = x FROM`). The received amount is computed (rounded half-up to cents) and shown live; the stored `rate` is always `to_amount ÷ from_amount`. Changing a pot or flipping reloads the modal and pre-fills today's rate (through AZN) when one is stored. Transfers have no edit or delete (not in the spec); use the admin for corrections.
- Rates: `treasury/rates.py`. CBAR first (Value ÷ Nominal), then open.er-api.com (inverted), else the last stored rate stays in use. A fetch saves both currencies or neither. One row per currency per day (`update_or_create`). `manage.py fetch_rates` exits with an error (visible in the PythonAnywhere task log) when both sources fail.
- Manual rate entry is on the Treasury page (`treasury:manual_rate`, POST). It is not in the spec's URL map; the spec only says rates can be entered by hand there.
- The ledger's running balance is a window sum per pot over (date, id); the pot filter keeps it correct. Selectors for Phase 5: `treasury.selectors.pots()`, `reserves_in_azn()`, `azn_per_unit()`.

## Spec choices made in Phase 5 (Dashboard and reports)
- All numbers come from `apps/reports/selectors.py` (read-only). Total portfolio = remaining on active loans + Available AZN + AZN reserve + USD × rate + EUR × rate. If a USD/EUR pot holds money but no rate is stored, foreign reserves are left out and the dashboard says so (no guessing).
- "Due this week" lists unpaid next installments that are overdue or due within 7 days (overdue first) with a Record payment button. "Due this month" reuses `loans.selectors.monthly_due`.
- Dashboard cash-flow chart: received = payments by the month they were paid; expected = installments by the month they fall due (paid ones at what was paid, unpaid ones at the monthly payment while the loan is active; cancelled loans and unpaid installments of manually completed loans are left out).
- Report definitions: Revenue = total repayable − principal of non-cancelled loans that *started* in the period (this is the spec's revenue formula, not cash profit actually collected; Stitch's "profit collected" wording was not followed). On-time rate = payments not late ÷ payments paid in the period. Net invested = investments − cash outs in the period, USD/EUR converted at the stored rate of that day (nearest earlier rate). Average loan size and term are over loans started in the period. Total portfolio is "right now" regardless of period.
- Time charts show the period's months, padded to at least 6 and capped at 36. Portfolio history at each month end = remaining on loans + ledger cash (foreign pots at that day's rate). A payment doesn't change it (cash up, remaining down); it moves when a loan starts (its revenue appears), cash is added, or a loan is closed.
- "Cash per currency" is a doughnut of the four pots converted to AZN. The 28-day heatmap counts payments received plus loans issued per day.
- Charts: `static/js/charts.js` reads colours from the CSS variables and redraws on `themechange`; series order orange, purple, gold, grey; tooltips show the change vs the previous month; the expand button makes a card full screen (Esc closes). Chart.js is vendored, no CDN.
- The report CSV is the monthly table (month, revenue, disbursed, collected, on-time and late payment counts) for the chosen period.
- Reports page has "Custom" with a from/to form; "Custom" with no dates starts from this month.

## Spec choices made in Phase 6 (Polish and Azerbaijani)
- All visible strings are in `locale/az/LC_MESSAGES/django.po` (336 entries, plural form `n != 1`). There was no earlier .po to reuse, so every string is new. The error page `500.html` is static English on purpose (it must not depend on the app).
- Accessibility, against the spec's 4.5:1 rule (checked by `apps/core/tests/test_contrast.py` for both themes): text on the orange primary button is now dark brown (`on-action` #2B0F00, 6.3:1) in both themes, because white on #FF6B00 is only 2.9:1. Orange text uses `primary` (#A04100), and green text uses a new `success-strong` token (#047857 light) instead of the bright `success` fill colour. Skip link, `<main id>`, form errors wired with `aria-invalid`/`aria-describedby`, error toasts as `role="alert"`, a hidden data table behind every chart.
- Settings now has "Default loan term" (`User.default_term`, 1–60, default 12); it pre-fills the New loan form.
- Mobile cards, empty states, toasts and confirm modals were already in place from earlier phases and were re-checked at 420px.

## Phase 7 (import and deployment)
- **Deployment files** are in `deploy/`: `pythonanywhere_wsgi.py` (paste into the Web tab's WSGI file), `release.sh` (pull, pip install, migrate, compilemessages, collectstatic, `check --deploy`, reload) and `README.md` (one-time setup, scheduled tasks, import steps). `ADMIN_URL` in `.env` moves the admin off `/admin/`.
- **`manage.py backup_db`** uses SQLite's online backup API (consistent even while the site runs), writes `~/backups/db-YYYY-MM-DD.sqlite3`, and keeps the newest 30 (`--dest`, `--keep`, `--source`).
- **`manage.py import_legacy --db old.sqlite3`** (`apps/core/management/commands/import_legacy.py`, written against the real old schema) follows the spec's mapping table. Flags: `--schema` (print the old tables' columns), `--dry-run` (full import, print the summary, roll back), `--allow-existing`. It opens the old file read-only, runs in one transaction, refuses a database that already has customers or loans, keeps the old 6-character loan IDs as codes, numbers payments by date (amount = the loan's monthly payment, `is_late` = not `is_not_delayed`), keeps each customer's original "since" date, converts UTC timestamps (loan start dates included) to Baku dates, maps CSH to Available AZN, and adds one `adjustment` entry so LENDING equals the old `loan_availablecash.balance`.
- **Checked against the real backup** (`backup/db.sqlite3`, git-ignored, never modified): 23 customers, 41 loans (33 active / 8 completed), 241 payments, 18 transfers, Available AZN 8,229 (one +50 adjustment), AZN reserve 5,695, USD/EUR 0, remaining on active loans 44,197. After a real import into a scratch database the new app's own figures agree (remaining 44,197, 33 active, 8 completed, 0 delayed) and every list, detail, dashboard and report page returns 200. Three payments are dated 2026-12-01 (in the future); they import as they are and the command reports them.
- `check --deploy` reports only `security.W004` (HSTS), which was left off on purpose (not in the spec; switching to plain HTTP later would lock browsers out). Failed-login lockout (`django-axes`) is the spec's optional item and was not added.
