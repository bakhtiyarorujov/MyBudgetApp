# Paste this into the WSGI file shown on the PythonAnywhere Web tab (replace what is there).
# Replace <username> with your PythonAnywhere username.
import os
import sys

path = "/home/<username>/budget"
if path not in sys.path:
    sys.path.insert(0, path)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(path, ".env"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
