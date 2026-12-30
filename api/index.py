"""Hosting entrypoint for platforms that load a WSGI app object."""
from server import app

# Vercel / similar hosts look for `app`.
application = app
