.PHONY: css css-watch run test migrate messages

TAILWIND = ./bin/tailwindcss
PY = .venv/bin/python

css:
	$(TAILWIND) -c tailwind.config.js -i static/src/input.css -o static/css/app.css --minify

css-watch:
	$(TAILWIND) -c tailwind.config.js -i static/src/input.css -o static/css/app.css --watch

run:
	$(PY) manage.py runserver

migrate:
	$(PY) manage.py migrate

test:
	.venv/bin/pytest

# Extract new strings into locale/az/LC_MESSAGES/django.po, then compile (needs GNU gettext: apt install gettext)
messages:
	$(PY) manage.py makemessages -l az --ignore=".venv/*" --ignore="design/*" --ignore="bin/*" --ignore="staticfiles/*" --no-obsolete
	$(PY) manage.py compilemessages -l az --ignore=".venv"
