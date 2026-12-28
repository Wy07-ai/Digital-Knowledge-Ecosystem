"""Titik masuk aplikasi DKE.

Jalankan dengan:  python run.py
Variabel lingkungan:
    DKE_SECRET_KEY  WAJIB saat debug mati (bawaan). Buat dengan:
                    python -c "import secrets; print(secrets.token_hex(32))"
    FLASK_DEBUG=1   nyalakan mode debug (bawaan: 0 = mati). Hanya untuk komputer sendiri:
                    debugger Flask dapat menjalankan kode dari peramban. Dengan debug aktif,
                    DKE_SECRET_KEY boleh kosong (dipakai kunci bawaan khusus pengembangan).
    HOST, PORT      alamat dan port (bawaan 127.0.0.1:5000)
    DKE_HTTPS=1     cookie sesi Secure (hanya bila dilayani lewat https://)
    DKE_BEHIND_PROXY=1  percayai X-Forwarded-For/-Proto dari reverse proxy (DKE_PROXY_HOPS=jumlah proxy)
"""
import os
import shutil
import sys

from flask.helpers import get_debug_flag

# Vercel serverless: filesystem is read-only except /tmp. Set paths and seed DB if needed.
if os.environ.get("VERCEL") == "1":
    os.environ.setdefault("INSTANCE_PATH", "/tmp/dke-instance")
    os.environ.setdefault("DATABASE_PATH", "/tmp/dke.db")
    os.environ.setdefault("UPLOAD_FOLDER", "/tmp/dke-uploads")

    database_path = os.environ.get("DATABASE_PATH", "/tmp/dke.db")
    os.makedirs(os.path.dirname(os.path.abspath(database_path)), exist_ok=True)
    os.makedirs(os.environ.get("UPLOAD_FOLDER", "/tmp/dke-uploads"), exist_ok=True)

    if not os.path.exists(database_path):
        bundled_database = os.path.join(os.path.dirname(__file__), "instance", "dke.db")
        if os.path.isfile(bundled_database):
            shutil.copy2(bundled_database, database_path)
        else:
            try:
                import seed
                seed.main(["--db", database_path])
            except Exception as exc:  # noqa: BLE001
                print(f"[DKE] Gagal seeding database di Vercel: {exc}", file=sys.stderr)

from app import ConfigError, create_app

try:
    app = create_app()
except ConfigError as exc:
    sys.exit(f"\n[DKE] Aplikasi tidak dijalankan.\n\n{exc}\n")

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    debug = get_debug_flag()  # bawaan False; hanya menyala bila FLASK_DEBUG=1 diset eksplisit
    if debug and host not in LOOPBACK_HOSTS:
        print(f"[DKE] PERINGATAN: debug aktif dan HOST={host} terjangkau jaringan. "
              "Debugger Flask memungkinkan eksekusi kode dari peramban. Matikan FLASK_DEBUG.",
              file=sys.stderr)
    app.run(host=host, port=int(os.environ.get("PORT", "5000")), debug=debug)
