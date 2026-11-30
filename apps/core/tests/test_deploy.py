import json
import os
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

ROOT = Path(__file__).resolve().parents[3]


def make_db(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE t (x)"); db.execute("INSERT INTO t VALUES (42)")
    db.commit(); db.close()


# ───────── backup_db ─────────
def test_backup_copies_the_database_with_todays_date(tmp_path):
    src = tmp_path / "db.sqlite3"; make_db(src)
    call_command("backup_db", "--source", str(src), "--dest", str(tmp_path / "backups"))
    target = tmp_path / "backups" / f"db-{date.today():%Y-%m-%d}.sqlite3"
    assert target.exists()
    assert sqlite3.connect(target).execute("SELECT x FROM t").fetchone() == (42,)


def test_backup_keeps_only_the_newest_30(tmp_path):
    src = tmp_path / "db.sqlite3"; make_db(src)
    dest = tmp_path / "backups"; dest.mkdir()
    for i in range(1, 36):
        (dest / f"db-{date(2020, 1, 1) + timedelta(days=i):%Y-%m-%d}.sqlite3").write_bytes(b"old")
    (dest / "notes.txt").write_text("not a backup")
    call_command("backup_db", "--source", str(src), "--dest", str(dest))
    names = sorted(p.name for p in dest.glob("db-*.sqlite3"))
    assert len(names) == 30 and names[-1] == f"db-{date.today():%Y-%m-%d}.sqlite3"
    assert "db-2020-01-02.sqlite3" not in names and (dest / "notes.txt").exists()


def test_backup_same_day_twice_overwrites_and_leaves_no_temp_files(tmp_path):
    src = tmp_path / "db.sqlite3"; make_db(src)
    for _ in range(2):
        call_command("backup_db", "--source", str(src), "--dest", str(tmp_path / "b"))
    assert [p.name for p in (tmp_path / "b").iterdir()] == [f"db-{date.today():%Y-%m-%d}.sqlite3"]


def test_backup_custom_keep(tmp_path):
    src = tmp_path / "db.sqlite3"; make_db(src)
    dest = tmp_path / "b"; dest.mkdir()
    for i in range(5):
        (dest / f"db-2020-01-0{i + 1}.sqlite3").write_bytes(b"x")
    call_command("backup_db", "--source", str(src), "--dest", str(dest), "--keep", "2")
    assert len(list(dest.glob("db-*"))) == 2


def test_backup_errors_are_clear(tmp_path):
    with pytest.raises(CommandError, match="not found"):
        call_command("backup_db", "--source", str(tmp_path / "nope.sqlite3"), "--dest", str(tmp_path))
    src = tmp_path / "db.sqlite3"; make_db(src)
    with pytest.raises(CommandError, match="at least 1"):
        call_command("backup_db", "--source", str(src), "--dest", str(tmp_path), "--keep", "0")


def test_backup_does_not_touch_the_source(tmp_path):
    src = tmp_path / "db.sqlite3"; make_db(src)
    before = src.read_bytes()
    call_command("backup_db", "--source", str(src), "--dest", str(tmp_path / "b"))
    assert src.read_bytes() == before


# ───────── production settings ─────────
def settings_for(env_extra, code):
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.prod", **env_extra}
    return subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r);\n%s" % (str(ROOT), code)],
                          capture_output=True, text=True, env=env, cwd=ROOT)


PROD_ENV = {"SECRET_KEY": "x" * 60, "DEBUG": "True", "ALLOWED_HOSTS": "me.pythonanywhere.com",
            "CSRF_TRUSTED_ORIGINS": "https://me.pythonanywhere.com"}


def test_prod_settings_follow_the_spec():
    r = settings_for(PROD_ENV, "from django.conf import settings as s; import json; print(json.dumps({"
                     "'debug': s.DEBUG, 'hosts': s.ALLOWED_HOSTS, 'csrf': s.CSRF_TRUSTED_ORIGINS, 'ssl': s.SECURE_SSL_REDIRECT,"
                     "'sess': s.SESSION_COOKIE_SECURE, 'csrfc': s.CSRF_COOKIE_SECURE, 'tz': s.TIME_ZONE, 'admin': s.ADMIN_URL,"
                     "'mw': 'django.contrib.auth.middleware.LoginRequiredMiddleware' in s.MIDDLEWARE}))")
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got == {"debug": False, "hosts": ["me.pythonanywhere.com"], "csrf": ["https://me.pythonanywhere.com"], "ssl": True,
                   "sess": True, "csrfc": True, "tz": "Asia/Baku", "admin": "admin/", "mw": True}   # DEBUG=True in env is overridden


def test_prod_refuses_to_start_without_a_secret_key():
    r = settings_for({**PROD_ENV, "SECRET_KEY": ""}, "import config.settings.prod")
    assert r.returncode != 0 and "SECRET_KEY" in r.stderr


def test_admin_can_be_moved_off_the_default_path():
    r = settings_for({**PROD_ENV, "ADMIN_URL": "/secret-door/"}, "from django.conf import settings; print(settings.ADMIN_URL)")
    assert r.stdout.strip() == "secret-door/"


def test_deploy_check_has_no_errors():
    r = settings_for(PROD_ENV, "import django; django.setup(); from django.core.management import call_command; call_command('check', '--deploy', '--fail-level', 'ERROR')")
    assert r.returncode == 0, r.stderr


# ───────── deployment files ─────────
def test_wsgi_snippet_follows_the_spec():
    text = (ROOT / "deploy/pythonanywhere_wsgi.py").read_text()
    assert "sys.path" in text and "load_dotenv" in text and "config.settings.prod" in text and "get_wsgi_application()" in text
    compile(text, "wsgi", "exec")


def test_release_script_runs_the_spec_steps_in_order():
    text = (ROOT / "deploy/release.sh").read_text()
    steps = ["git pull", "pip install -r requirements.txt", "migrate", "compilemessages", "collectstatic --noinput"]
    positions = [text.index(s) for s in steps]
    assert positions == sorted(positions) and "set -euo pipefail" in text
    assert "node" not in text.lower() and "tailwind" not in text.lower()          # no Node/CLI on the server
    assert os.access(ROOT / "deploy/release.sh", os.X_OK)


def test_secrets_and_data_stay_out_of_git():
    ignored = (ROOT / ".gitignore").read_text().split()
    for item in [".env", "db.sqlite3", "media/", "staticfiles/", ".venv/"]:
        assert item in ignored
    assert (ROOT / ".env.example").exists()


def test_built_css_is_committed_and_no_cdn_in_templates():
    assert (ROOT / "static/css/app.css").stat().st_size > 10_000
    for tpl in (ROOT / "templates").rglob("*.html"):
        text = tpl.read_text()
        assert "cdn.tailwindcss.com" not in text and "cdn.jsdelivr" not in text, tpl


def test_vendored_js_files_exist():
    for f in ["htmx.min.js", "chart.umd.min.js"]:
        assert (ROOT / "static/vendor" / f).stat().st_size > 10_000
