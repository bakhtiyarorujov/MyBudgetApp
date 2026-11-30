from .base import *  # noqa

DEBUG = True
if not ALLOWED_HOSTS:
    ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
if not SECRET_KEY:
    SECRET_KEY = "dev-only-insecure-key"
