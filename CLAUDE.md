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

## Tests
`make test` (pytest + pytest-django + factory_boy). Every business rule in the spec gets a unit test; every page gets a logged-in 200 / logged-out redirect test. Run them before calling a phase done.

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
1 Skeleton (done) · 2 Customers (done) · 3 Loans and payments (+PDF) · 4 Treasury and rates (`fetch_rates`) · 5 Dashboard and reports · 6 Polish and AZ translations · 7 `import_legacy`, PythonAnywhere files, `backup_db`. One phase at a time; commit and summarise at the end of each.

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
