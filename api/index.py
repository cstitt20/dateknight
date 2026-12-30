"""Hosting entrypoint for platforms that load a WSGI app object."""
from server import app

_PREFIX = "/api/index"


class RestoreRewrittenPath:
    """Vercel rewrites send the function the destination path, not the visitor URL."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO") or ""
        if path == _PREFIX or path.startswith(_PREFIX + "/"):
            environ["PATH_INFO"] = path[len(_PREFIX):] or "/"
        return self.wsgi_app(environ, start_response)


app.wsgi_app = RestoreRewrittenPath(app.wsgi_app)

# Vercel / similar hosts look for `app`.
application = app
