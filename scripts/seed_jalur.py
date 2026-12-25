"""Tambahkan jalur contoh ke database yang sudah ada tanpa menyentuh data lain."""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from seed import seed_paths  # noqa: E402

with sqlite3.connect(os.path.join(ROOT, "instance", "dke.db")) as conn:
    seed_paths(conn)
conn.close()
print("Jalur contoh siap.")
