"""Hosting entrypoint for platforms that load a WSGI app object."""
import re
import traceback

from flask import Flask

try:
    from server import app
except Exception as exc:
    # Temporary boot diagnostic. Message is redacted before it is returned.
    _boot_error = f"{type(exc).__name__}: {exc}"
    _boot_error = re.sub(r"postgres(?:ql)?://\S+", "[database-url]", _boot_error)
    _boot_trace = traceback.format_exc()
    _boot_trace = re.sub(r"postgres(?:ql)?://\S+", "[database-url]", _boot_trace)
    app = Flask(__name__)

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def _boot_failed(path):
        return (
            "BOOT_ERROR\n" + _boot_error + "\n" + _boot_trace[-1500:],
            500,
            {"Content-Type": "text/plain; charset=utf-8"},
        )

# Vercel / similar hosts look for `app`.
application = app
