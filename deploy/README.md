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
1. Copy the old app's `db.sqlite3` somewhere (do not point the importer at the live file on the old site).
2. `python manage.py import_legacy --db /path/to/old/db.sqlite3 --schema` prints the old tables' columns.
3. `python manage.py import_legacy --db /path/to/old/db.sqlite3 --dry-run` does everything, prints the summary and rolls back.
4. When the numbers match the old dashboard, run it again without `--dry-run`, on an empty new database.
