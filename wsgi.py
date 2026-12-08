"""Production WSGI entry point: ``gunicorn wsgi:app``."""

from app import app

application = app
