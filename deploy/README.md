# Deploying to PythonAnywhere (free account, SQLite)

The full walkthrough is in the spec ("Deploying to PythonAnywhere"). Short version:

## One time (Bash console)
```bash
git clone https://github.com/<you>/budget.git ~/budget
mkvirtualenv --python=python3.12 budget
pip install -r ~/budget/requirements.txt
cd ~/budget && cp .env.example .env     # then edit .env, see below
python manage.py migrate
python manage.py createsuperuser
python manage.py compilemessages
python manage.py collectstatic --noinput
```
`.env` on the server:
```
DJANGO_SETTINGS_MODULE=config.settings.prod
SECRET_KEY=<a long random string: python -c "import secrets; print(secrets.token_urlsafe(50))">
DEBUG=False
ALLOWED_HOSTS=<username>.pythonanywhere.com
CSRF_TRUSTED_ORIGINS=https://<username>.pythonanywhere.com
# optional: ADMIN_URL=some-hard-to-guess-path/
```
Web tab: Add a new web app → Manual configuration → Python 3.12. Virtualenv `/home/<username>/.virtualenvs/budget`,
source code `/home/<username>/budget`. Paste `deploy/pythonanywhere_wsgi.py` into the WSGI file (fix `<username>`).
Static files: URL `/static/` → `/home/<username>/budget/staticfiles`; URL `/media/` → `/home/<username>/budget/media`.
Turn on **Force HTTPS**, then Reload.

## Each release
Push from your computer, then on PythonAnywhere: `bash ~/budget/deploy/release.sh` (pull, install, migrate, compile messages, collect static, reload).
The built `static/css/app.css` is committed, so the server never needs Node or the Tailwind CLI.

## Scheduled tasks (Tasks tab)
| Time (daily) | Command |
|---|---|
| 03:00 | `/home/<username>/.virtualenvs/budget/bin/python /home/<username>/budget/manage.py backup_db` |
| 06:00 | `/home/<username>/.virtualenvs/budget/bin/python /home/<username>/budget/manage.py fetch_rates` |

`backup_db` writes `~/backups/db-YYYY-MM-DD.sqlite3` and keeps the newest 30.
A free account must be renewed with "Run until 3 months from today" on the Web tab.

## Moving your data from the old app
1. Copy the old app's `db.sqlite3` somewhere private (not `static/` or `media/`); the importer opens it read-only and never changes it.
2. Run the migrations on an empty database, then a test run that saves nothing:
   `python manage.py import_legacy --db /path/to/old/db.sqlite3 --dry-run`
3. Compare the printed totals with the old dashboard. For the backup that was checked, a correct run prints
   23 customers, 41 loans (33 active, 8 completed), 241 payments, 18 transfers, Available AZN 8,229.00, AZN reserve 5,695.00,
   USD/EUR 0.00 and remaining 44,197.00.
4. Run it for real without `--dry-run`. It refuses to run if the new database already has customers or loans (`--allow-existing` overrides).
5. On PythonAnywhere, upload the old file, run the same command, then delete the upload.

Notes it prints: Available AZN rebuilt from history was 8,179 while the old app showed 8,229, so one +50 adjustment entry (dated the day you run it) is added;
three payments are dated 1 December 2026 (in the future) and import as they are; loan start dates move from UTC to Baku time, so a loan created late in the
evening moves to the next day with its due dates. Old data has no late payments, and FIN, phone, city and loan purpose start empty.
`--schema` prints the old tables and columns.
