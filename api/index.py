"""Vercel Python Function entrypoint for the Flask application."""
import os
import shutil


if os.environ.get("VERCEL") == "1":
    # Serverless project files are read-only; only /tmp is writable and is ephemeral.
    os.environ.setdefault("INSTANCE_PATH", "/tmp/dke-instance")
    os.environ.setdefault("DATABASE_PATH", "/tmp/dke.db")
    os.environ.setdefault("UPLOAD_FOLDER", "/tmp/dke-uploads")

database_path = os.environ.get("DATABASE_PATH", "/tmp/dke.db")
os.makedirs(os.path.dirname(os.path.abspath(database_path)), exist_ok=True)
os.makedirs(os.environ.get("UPLOAD_FOLDER", "/tmp/dke-uploads"), exist_ok=True)

if os.environ.get("VERCEL") == "1" and not os.path.exists(database_path):
    # Prefer a packaged database when the deployment includes one; otherwise create
    # the full demo schema/content in this function instance's temporary directory.
    bundled_database = os.path.join(os.path.dirname(os.path.dirname(__file__)), "instance", "dke.db")
    if os.path.isfile(bundled_database):
        shutil.copy2(bundled_database, database_path)
    else:
        import seed

        seed.main(["--db", database_path])

from run import app
