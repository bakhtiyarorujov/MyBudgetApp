.PHONY: css css-watch run test migrate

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
