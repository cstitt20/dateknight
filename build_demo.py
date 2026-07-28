"""Build the static GitHub Pages demo into docs/.

Copies the customer site and snapshots the published packages (with venue
details, minus internal CRM fields) into docs/seed_packages.json.
Re-run after publishing new packages, then commit docs/.
"""
import json
import os
import shutil

from server import db, pkg_to_dict, enrich_package

BASE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(BASE, "docs")


def build():
    os.makedirs(DOCS, exist_ok=True)
    for f in ("index.html", "styles.css", "app.js"):
        shutil.copy(os.path.join(BASE, f), os.path.join(DOCS, f))
    open(os.path.join(DOCS, ".nojekyll"), "w").close()

    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM packages WHERE published=1 ORDER BY created_at DESC"
        ).fetchall()
        pkgs = [enrich_package(pkg_to_dict(r), conn, staff=False) for r in rows]

    with open(os.path.join(DOCS, "seed_packages.json"), "w", encoding="utf8") as f:
        json.dump(pkgs, f, ensure_ascii=False)
    print(f"docs/ built — {len(pkgs)} packages snapshotted")


if __name__ == "__main__":
    build()
