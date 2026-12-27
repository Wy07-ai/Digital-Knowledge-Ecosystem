"""File produk digital (E-Book dan Template): validasi, penyimpanan, dan hak unduh.

Berkas disimpan di `UPLOAD_FOLDER/products/` dengan nama acak, terpisah dari gambar Editor Konten, dan HANYA
disajikan lewat rute unduh yang memeriksa hak akses. Satu produk = satu file (gabungkan banyak file ke ZIP);
mengunggah lagi menggantikan file lama, dan pembeli lama mendapat versi terbaru.
"""
import io
import os
import re
import secrets
import zipfile

from flask import current_app

from ..editor import media
from ..editor.media import UploadError
from ..utils import now_iso

DEFAULT_MAX_PRODUCT_FILE_BYTES = 25 * 1024 * 1024
MAX_NAME_LENGTH = 120
# Ekstensi yang diterima per jenis produk. Kursus tidak punya file (materinya di E-Learning).
ALLOWED_EXTENSIONS = {
    "ebook": ("pdf", "epub", "zip"),
    "template": ("zip", "pdf", "docx", "xlsx", "pptx"),
}
ALL_EXTENSIONS = ("pdf", "epub", "zip", "docx", "xlsx", "pptx")
ACCEPT_ATTR = ",".join("." + ext for ext in ALL_EXTENSIONS)
# Isi wajib di dalam arsip untuk format yang sebenarnya ZIP.
_ZIP_MEMBERS = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
_STORED_RE = re.compile(r"^[0-9a-f]{32}\.(?:%s)$" % "|".join(ALL_EXTENSIONS))


def max_bytes():
    return int(current_app.config.get("PRODUCT_FILE_MAX_BYTES", DEFAULT_MAX_PRODUCT_FILE_BYTES))


def max_request_bytes(max_images):
    """Batas seluruh isi form produk: file + thumbnail + galeri + 1 MB untuk isian teks."""
    return max_bytes() + media.limits()["max_bytes"] * (max_images + 1) + 1024 * 1024


def _folder():
    path = os.path.join(media.upload_dir(), "products")
    os.makedirs(path, exist_ok=True)
    return path


def file_path(stored_name):
    """Jalur di disk untuk nama tersimpan yang sah; None bila nama tidak sesuai pola."""
    if not _STORED_RE.match(stored_name or ""):
        return None
    return os.path.join(_folder(), stored_name)


def _content_matches(ext, data):
    if ext == "pdf":
        return data.startswith(b"%PDF-")
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        # Hanya daftar isi yang dibaca; arsip tidak pernah diekstrak.
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if ext == "epub":
                return ("mimetype" in names and archive.getinfo("mimetype").file_size < 100
                        and archive.read("mimetype").strip() == b"application/epub+zip")
    except Exception:  # arsip rusak, terenkripsi, atau metode kompresi tak dikenal
        return False
    return ext == "zip" or _ZIP_MEMBERS.get(ext) in names


def prepare(upload, product_type):
    """Validasi unggahan. Mengembalikan (nama_asli, ext, data), None bila kosong, atau UploadError."""
    if upload is None or not upload.filename:
        return None
    allowed = ALLOWED_EXTENSIONS.get(product_type)
    if allowed is None:
        raise UploadError("File produk hanya untuk E-Book dan Template. Materi kursus dikelola di E-Learning.")
    name = media.clean_original_name(upload.filename[-255:])
    raw_name = re.split(r"[\\/]", upload.filename)[-1]
    ext = os.path.splitext(raw_name)[1].lower().lstrip(".")
    if ext not in allowed:
        raise UploadError("Jenis file tidak didukung. Pakai " + ", ".join(e.upper() for e in allowed) + ".", 415)
    limit = max_bytes()
    data = upload.stream.read(limit + 1)
    if len(data) > limit:
        raise UploadError(f"Ukuran file melebihi batas {media.human_size(limit)}.", 413)
    if not data:
        raise UploadError("File kosong. Pilih file lain.")
    if not _content_matches(ext, data):
        raise UploadError(f"Isi file tidak sesuai dengan format {ext.upper()}.", 415)
    stem = os.path.splitext(name)[0] if name.lower().endswith("." + ext) else name
    return f"{stem[:MAX_NAME_LENGTH - len(ext) - 1] or 'produk'}.{ext}", ext, data


def write(prepared):
    """Tulis berkas ke disk dan kembalikan nama tersimpannya."""
    _name, ext, data = prepared
    stored = f"{secrets.token_hex(16)}.{ext}"
    final = os.path.join(_folder(), stored)
    with open(final + ".part", "xb") as handle:
        handle.write(data)
    os.replace(final + ".part", final)
    return stored


def remove(stored_name):
    path = file_path(stored_name)
    if path:
        try:
            os.remove(path)
        except OSError:
            current_app.logger.warning("File produk %s tidak bisa dihapus", stored_name, exc_info=True)


def get(db, product_id):
    return db.execute("SELECT * FROM product_files WHERE product_id = ?", (product_id,)).fetchone()


def record(db, product_id, prepared, stored_name, user_id):
    """Simpan metadata (tanpa commit). Mengembalikan nama berkas lama yang harus dihapus setelah commit."""
    old = get(db, product_id)
    db.execute(
        "INSERT INTO product_files (product_id, stored_name, original_name, size_bytes, uploaded_by, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(product_id) DO UPDATE SET stored_name = excluded.stored_name, "
        "original_name = excluded.original_name, size_bytes = excluded.size_bytes, "
        "uploaded_by = excluded.uploaded_by, created_at = excluded.created_at",
        (product_id, stored_name, prepared[0], len(prepared[2]), user_id, now_iso()),
    )
    return old["stored_name"] if old else None


def has_purchased(db, user_id, product_id):
    return db.execute(
        "SELECT 1 FROM orders o JOIN order_items oi ON oi.order_id = o.id "
        "WHERE o.user_id = ? AND o.status IN ('paid', 'completed') AND oi.product_id = ? LIMIT 1",
        (user_id, product_id),
    ).fetchone() is not None


def can_download(db, user, product):
    """Admin dan pemilik produk selalu boleh; pembeli boleh selama produk tidak dimoderasi admin."""
    if user["role"] == "admin" or product["creator_id"] == user["id"]:
        return True
    return product["moderation_status"] == "visible" and has_purchased(db, user["id"], product["id"])
