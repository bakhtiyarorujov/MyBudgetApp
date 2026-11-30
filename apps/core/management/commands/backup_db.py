import sqlite3
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Copy db.sqlite3 to ~/backups/db-YYYY-MM-DD.sqlite3 and keep the newest 30. Run daily from the PythonAnywhere Tasks tab."

    def add_arguments(self, parser):
        parser.add_argument("--dest", default=str(Path.home() / "backups"), help="Backup folder (default ~/backups)")
        parser.add_argument("--source", help="SQLite file to back up (default: the configured database)")
        parser.add_argument("--keep", type=int, default=30, help="How many backups to keep (default 30)")

    def handle(self, *args, **o):
        db = settings.DATABASES["default"]
        if "sqlite3" not in db["ENGINE"]:
            raise CommandError("backup_db only supports SQLite")
        source = Path(o["source"] or db["NAME"])
        if not source.exists():
            raise CommandError(f"Database file not found: {source}")
        if o["keep"] < 1:
            raise CommandError("--keep must be at least 1")
        dest = Path(o["dest"]).expanduser()
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / f"db-{date.today():%Y-%m-%d}.sqlite3"
        tmp = target.with_suffix(".tmp")
        # SQLite's online backup API gives a consistent copy even while the site is running
        src, out = sqlite3.connect(f"file:{source}?mode=ro", uri=True), sqlite3.connect(tmp)
        try:
            src.backup(out)
        finally:
            out.close()
            src.close()
        tmp.replace(target)
        backups = sorted(dest.glob("db-????-??-??.sqlite3"))
        for old in backups[: max(len(backups) - o["keep"], 0)]:
            old.unlink()
        self.stdout.write(self.style.SUCCESS(f"Backup written to {target} ({min(len(backups), o['keep'])} kept)"))
