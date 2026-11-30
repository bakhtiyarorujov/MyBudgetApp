#!/usr/bin/env bash
# Run on PythonAnywhere after pushing from your computer:  bash ~/budget/deploy/release.sh
# Then press Reload on the Web tab (or: touch the WSGI file, which the last line does for you).
set -euo pipefail

cd "$HOME/budget"
# shellcheck disable=SC1090
source "$HOME/.virtualenvs/budget/bin/activate"

git pull --ff-only
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py compilemessages
python manage.py collectstatic --noinput
python manage.py check --deploy --fail-level ERROR

WSGI="/var/www/${USER}_pythonanywhere_com_wsgi.py"
if [ -f "$WSGI" ]; then touch "$WSGI" && echo "Reloaded $WSGI"; else echo "Press Reload on the Web tab."; fi
