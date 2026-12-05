"""migrate.py - runner migrasi skema SQLite untuk DKE.

Versi skema disimpan di `PRAGMA user_version`. Langkah migrasi ada di folder `migrations/`:

    migrations/001_baseline.sql        # versi 1 = skema saat sistem ini dibuat
    migrations/002_nama_perubahan.sql  # atau .py dengan fungsi upgrade(conn)

Aturan:
  * Nomor berurutan tanpa celah (001, 002, ...). Satu langkah = satu berkas = naik satu versi.
  * Tiap langkah berjalan dalam SATU transaksi (BEGIN IMMEDIATE ... COMMIT). Bila gagal,
    langkah itu dibatalkan seluruhnya dan user_version tidak naik.
  * Selama langkah berjalan PRAGMA foreign_keys dimatikan (syarat membangun ulang tabel),
    lalu `PRAGMA foreign_key_check` dijalankan sebelum COMMIT; pelanggaran membatalkan langkah.
  * Berkas .sql berisi pernyataan biasa; JANGAN menulis BEGIN/COMMIT/PRAGMA di dalamnya.
    Berkas .py harus punya `upgrade(conn)` dan tidak boleh memanggil commit()/rollback().
  * Database lama tanpa user_version yang bentuknya cocok dengan baseline hanya ditandai
    versi 1 (data tidak disentuh). Bentuk tidak cocok -> galat, tidak ada yang diubah.
"""
import argparse
import importlib.util
import os
import re
import sqlite3
import sys
from collections import namedtuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS_DIR = os.path.join(BASE_DIR, "migrations")
DEFAULT_DB = os.path.join(BASE_DIR, "instance", "dke.db")

Migration = namedtuple("Migration", "version name path kind")
_FILE_RE = re.compile(r"^(\d{3,})_([a-z0-9_]+)\.(sql|py)$")


class MigrationError(Exception):
    """Migrasi tidak dapat dijalankan atau gagal; basis data tetap pada versi terakhir yang utuh."""


# ---------------------------------------------------------------------------
# Penemuan berkas migrasi
# ---------------------------------------------------------------------------
def discover_migrations(directory=None):
    """Daftar Migration terurut. Galat bila nomor ganda atau ada celah (harus 1, 2, 3, ...)."""
    directory = directory or MIGRATIONS_DIR
    found = {}
    for fname in sorted(os.listdir(directory)):
        m = _FILE_RE.match(fname)
        if not m:
            continue
        version = int(m.group(1))
        if version in found:
            raise MigrationError(f"Nomor migrasi ganda {version:03d}: {found[version].name} dan {fname}")
        found[version] = Migration(version, fname, os.path.join(directory, fname), m.group(3))
    for expected, version in enumerate(sorted(found), start=1):
        if version != expected:
            raise MigrationError(f"Nomor migrasi harus berurutan tanpa celah: menunggu {expected:03d}, "
                                 f"ditemukan {version:03d}")
    return [found[v] for v in sorted(found)]


def latest_version(directory=None):
    migrations = discover_migrations(directory)
    return migrations[-1].version if migrations else 0


# ---------------------------------------------------------------------------
# Pembantu skema
# ---------------------------------------------------------------------------
def get_version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def user_tables(conn):
    """Tabel aplikasi (23 tabel Blueprint). Tabel virtual FTS5 dan tabel bayangannya (search_index_*) tidak dihitung:
    itu indeks turunan yang dibuat ulang dari tabel konten, bukan data."""
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
    virtual = [n for n, sql in rows if (sql or "").upper().startswith("CREATE VIRTUAL")]
    return [n for n, _ in rows if n not in virtual and not any(n.startswith(v + "_") for v in virtual)]


_NOISE_RE = re.compile(r"'(?:[^']|'')*'|--[^\n]*")


def _normalize_sql(sql):
    """Buang komentar dan rapikan spasi, supaya perbedaan format tidak dianggap perbedaan skema."""
    sql = _NOISE_RE.sub(lambda m: m.group(0) if m.group(0).startswith("'") else " ", sql)
    sql = re.sub(r'(?i)\b(CREATE TABLE)\s+"([A-Za-z_][A-Za-z0-9_]*)"', r"\1 \2", sql)
    parts = re.split(r"('(?:[^']|'')*')", sql)
    for index in range(0, len(parts), 2):
        parts[index] = re.sub(r"\s+([,)])", r"\1", parts[index])
    sql = "".join(parts)
    return re.sub(r"\s+", " ", sql).strip()


def _without_check_constraints(sql):
    """Normalize legacy table SQL while ignoring CHECK clauses absent in early databases."""
    sql = _NOISE_RE.sub(lambda match: match.group(0) if match.group(0).startswith("'") else " ", sql)
    result = []
    index = 0
    while index < len(sql):
        if sql[index] == "'":
            end = index + 1
            while end < len(sql):
                if sql[end] == "'":
                    if end + 1 < len(sql) and sql[end + 1] == "'":
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
            result.append(sql[index:end])
            index = end
            continue

        match = re.match(r"(?i)CHECK\b", sql[index:])
        if match and (index == 0 or not (sql[index - 1].isalnum() or sql[index - 1] == "_")):
            end = index + match.end()
            while end < len(sql) and sql[end].isspace():
                end += 1
            if end < len(sql) and sql[end] == "(":
                depth = 1
                end += 1
                while end < len(sql) and depth:
                    if sql[end] == "'":
                        end += 1
                        while end < len(sql):
                            if sql[end] == "'":
                                if end + 1 < len(sql) and sql[end + 1] == "'":
                                    end += 2
                                    continue
                                end += 1
                                break
                            end += 1
                    elif sql[end] == "(":
                        depth += 1
                        end += 1
                    elif sql[end] == ")":
                        depth -= 1
                        end += 1
                    else:
                        end += 1
                if depth == 0:
                    index = end
                    continue
        result.append(sql[index])
        index += 1
    parts = re.split(r"('(?:[^']|'')*')", "".join(result))
    for index in range(0, len(parts), 2):
        parts[index] = re.sub(r",\s*(?=\))", "", parts[index])
    return _normalize_sql("".join(parts))


def schema_signature(conn):
    """{(jenis, nama): sql ternormalisasi} untuk semua tabel, indeks, dan trigger buatan pengguna.

    Mencakup tipe, NOT NULL, DEFAULT, CHECK, UNIQUE, FK, indeks, dan trigger (mis. penjaga indeks pencarian FTS5),
    bukan hanya nama kolom. Tabel bayangan FTS5 (search_index_*) ikut tercatat karena SQLite menyimpannya sebagai tabel.
    """
    rows = conn.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE type IN ('table', 'index', 'trigger') AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL")
    return {(t, n): _normalize_sql(s) for t, n, s in rows}


def schema_differences(actual, wanted):
    """Daftar perbedaan: item `wanted` yang hilang atau berbeda di `actual` (item ekstra diabaikan)."""
    problems = []
    for key, sql in sorted(wanted.items()):
        if key not in actual:
            problems.append(f"{key[0]} {key[1]}: tidak ada")
        elif actual[key] != sql:
            problems.append(f"{key[0]} {key[1]}: definisi berbeda dari skema acuan")
    return problems


# ---------------------------------------------------------------------------
# Menjalankan satu langkah
# ---------------------------------------------------------------------------
def _statements(sql):
    """Pecah skrip SQL menjadi pernyataan satu per satu (tanpa executescript, yang memaksa COMMIT)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                yield buf
            buf = ""
    if buf.strip() and _normalize_sql(buf):
        yield buf  # sisa tanpa titik koma di akhir


def _load_upgrade(path):
    spec = importlib.util.spec_from_file_location("dke_migration_" + os.path.basename(path)[:-3], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "upgrade", None)):
        raise MigrationError(f"{os.path.basename(path)}: harus mendefinisikan upgrade(conn)")
    return module.upgrade


def _run_body(conn, migration):
    if migration.kind == "sql":
        with open(migration.path, encoding="utf-8") as f:
            for stmt in _statements(f.read()):
                conn.execute(stmt)
    else:
        _load_upgrade(migration.path)(conn)


def _apply_step(conn, migration, expected_before, body=None):
    """Satu transaksi: jalankan isi, naikkan user_version, periksa FK, COMMIT. Gagal -> ROLLBACK."""
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.Error as exc:
        raise MigrationError(f"Tidak bisa memulai transaksi untuk {migration.name} "
                             f"(database terkunci?): {exc}") from exc
    try:
        # Setelah kunci tulis didapat: pastikan tidak ada proses lain yang sudah menaikkan versi.
        if get_version(conn) != expected_before:
            raise MigrationError(f"{migration.name}: versi database berubah oleh proses lain; jalankan ulang")
        (body or _run_body)(conn, migration)
        conn.execute(f"PRAGMA user_version = {int(migration.version)}")  # ikut transaksi (ikut batal bila gagal)
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise MigrationError(f"{migration.name}: {len(violations)} pelanggaran foreign key setelah migrasi")
        conn.execute("COMMIT")
    except BaseException as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(exc, MigrationError):
            raise
        if isinstance(exc, Exception):
            hint = ""
            if "fts5" in str(exc).lower():
                hint = (" SQLite pada Python ini tidak mendukung FTS5. Pakai Python resmi (python.org) atau SQLite lebih baru;"
                        " sementara itu pencarian tetap berjalan dengan cadangan LIKE.")
            raise MigrationError(f"{migration.name} gagal dan dibatalkan: {exc}.{hint}".replace("..", ".")) from exc
        raise


# ---------------------------------------------------------------------------
# API utama
# ---------------------------------------------------------------------------
def migrate(conn, directory=None, log=None):
    """Terapkan migrasi yang belum dijalankan. Mengembalikan daftar versi yang diterapkan.

    Aman dipanggil berulang: bila sudah terbaru, tidak ada yang dilakukan dan hasilnya [].
    """
    log = log or (lambda msg: None)
    migrations = discover_migrations(directory)
    latest = migrations[-1].version if migrations else 0

    conn.commit()
    old_isolation = conn.isolation_level
    fk_was_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    conn.isolation_level = None                      # kendali transaksi di tangan runner
    conn.execute("PRAGMA foreign_keys = OFF")        # tidak berlaku di dalam transaksi, jadi diset dulu
    applied = []
    try:
        version = get_version(conn)
        if version > latest:
            raise MigrationError(
                f"Database berversi {version}, lebih baru dari migrasi terbaru di kode ({latest}). "
                "Perbarui kode aplikasi; jangan jalankan migrasi mundur.")

        if version == 0 and user_tables(conn):
            version = _stamp_legacy(conn, migrations, log)
            applied.append(version)

        for migration in migrations:
            if migration.version <= version:
                continue
            log(f"  menerapkan {migration.name} ...")
            _apply_step(conn, migration, expected_before=version)
            version = migration.version
            applied.append(version)
        return applied
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        conn.execute(f"PRAGMA foreign_keys = {'ON' if fk_was_on else 'OFF'}")
        conn.isolation_level = old_isolation


def _stamp_legacy(conn, migrations, log):
    """Database lama tanpa user_version: tandai sebagai versi 1 bila bentuknya cocok dengan baseline."""
    if not migrations or migrations[0].kind != "sql":
        raise MigrationError("migrations/001_*.sql (baseline) tidak ditemukan")
    baseline = migrations[0]

    ref = sqlite3.connect(":memory:")
    try:
        with open(baseline.path, encoding="utf-8") as f:
            for stmt in _statements(f.read()):
                ref.execute(stmt)
        wanted = {k: v for k, v in schema_signature(ref).items() if k[0] == "table"}
    finally:
        ref.close()

    actual = schema_signature(conn)
    problems = schema_differences(actual, wanted)
    rebuild = []
    if problems:
        incompatible = []
        for key, sql in wanted.items():
            if key not in actual:
                incompatible.append(key[1])
            elif (
                actual[key] != sql
                and _normalize_sql(actual[key]) == _without_check_constraints(actual[key])
                and _without_check_constraints(actual[key]) == _without_check_constraints(sql)
            ):
                rebuild.append(key[1])
            elif actual[key] != sql:
                incompatible.append(key[1])
        if incompatible:
            problems = [problem for problem in problems
                        if problem.split(":", 1)[0].split(" ", 1)[-1] in incompatible]
        else:
            problems = []
            log("  database lama cocok dengan baseline tanpa CHECK: constraint baseline dipulihkan")
        if problems:
            rebuild = []
    if problems:
        raise MigrationError(
            "Database lama tanpa versi skema, tetapi bentuknya tidak cocok dengan baseline (versi 1):\n  - "
            + "\n  - ".join(problems)
            + "\nTidak ada yang diubah. Pulihkan dari cadangan, atau jalankan `python seed.py --reset` "
              "bila datanya boleh hilang.")

    log("  database lama cocok dengan baseline: ditandai versi 1 (data lama dipertahankan)")

    def apply_legacy_baseline(connection, migration):
        for table in rebuild:
            _rebuild_legacy_table(connection, table, wanted[("table", table)])
        _run_body(connection, migration)

    _apply_step(conn, baseline, expected_before=0, body=apply_legacy_baseline)
    return baseline.version


def _rebuild_legacy_table(conn, table, definition):
    """Restore missing baseline CHECK constraints by rebuilding a compatible legacy table in-place."""
    temp = f"__dke_legacy_{table}"
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (temp,)).fetchone():
        raise MigrationError(f"Tabel sementara {temp} sudah ada; tidak ada yang diubah.")

    objects = conn.execute(
        "SELECT type, sql FROM sqlite_master WHERE tbl_name = ? "
        "AND type IN ('index', 'trigger') AND sql IS NOT NULL",
        (table,),
    ).fetchall()
    columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]
    match = re.match(rf"(?i)^(CREATE TABLE\s+){re.escape(table)}\b", definition)
    if match is None:
        raise MigrationError(f"Definisi tabel baseline {table} tidak dapat dipakai untuk pemulihan.")
    create_sql = f"{match.group(1)}{temp}" + definition[match.end():]
    conn.execute(create_sql)
    column_list = ", ".join(f'"{column}"' for column in columns)
    conn.execute(
        f'INSERT INTO "{temp}" ({column_list}) SELECT {column_list} FROM "{table}"'
    )
    conn.execute(f'DROP TABLE "{table}"')
    conn.execute(f"ALTER TABLE {temp} RENAME TO {table}")
    for _kind, sql in objects:
        conn.execute(sql)


def main(argv=None):
    """CLI untuk memperbarui database aplikasi tanpa menghapus data lama."""
    parser = argparse.ArgumentParser(description="Migrasikan skema database DKE tanpa menghapus data.")
    parser.add_argument("--db", default=DEFAULT_DB,
                        help="jalur berkas SQLite (bawaan: instance/dke.db)")
    args = parser.parse_args(argv)
    db_path = os.path.abspath(args.db)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = None
    try:
        conn = sqlite3.connect(db_path, timeout=30)
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA foreign_keys = ON")
        print(f"Database: {db_path}")
        before = get_version(conn)
        latest = latest_version()
        applied = migrate(conn, log=lambda message: print(message))
        after = get_version(conn)
        if applied:
            print(f"Migrasi selesai: versi skema {before} -> {after} (terbaru: {latest}).")
        else:
            print(f"Skema sudah versi terbaru ({latest}); tidak ada yang dijalankan.")
        return 0
    except (MigrationError, sqlite3.Error, OSError) as exc:
        print(f"Migrasi GAGAL: {exc}", file=sys.stderr)
        if conn is not None:
            try:
                version = get_version(conn)
            except sqlite3.Error:
                version = "tidak dapat dibaca"
            print(f"Versi skema tetap {version}; langkah yang gagal dibatalkan.", file=sys.stderr)
        return 1
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
