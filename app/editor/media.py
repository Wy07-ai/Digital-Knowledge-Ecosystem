"""Unggah dan penyajian gambar Editor Konten.

Aturan (sesuai ketentuan teknis):
  * Gambar TIDAK disimpan sebagai blob di SQLite. Berkas ada di `UPLOAD_FOLDER` (bawaan instance/uploads/);
    tabel `media_files` hanya menyimpan metadata (pemilik, nama tersimpan, jenis, ukuran, dimensi, sha256).
  * Format divalidasi dari ISI berkas (tanda tangan/magic bytes + penguraian header ukuran), bukan hanya
    ekstensi atau Content-Type kiriman klien. Yang diterima: PNG, JPEG, GIF, WebP. SVG sengaja DITOLAK
    (bisa memuat skrip). Ekstensi nama berkas harus cocok dengan isinya.
  * Ukuran dibatasi per berkas (EDITOR_MAX_IMAGE_BYTES, bawaan 5 MB), per sisi dan per piksel (anti "bom
    dekompresi"), per pengguna (EDITOR_USER_QUOTA_BYTES, bawaan 50 MB) dan per waktu (EDITOR_UPLOADS_PER_10_MIN).
  * Nama di disk acak (32 hex dari `secrets`), nama asli hanya disimpan sebagai metadata teks. Tidak ada
    jalur dari pengguna yang dipakai untuk membuka berkas (nama diperiksa dengan regex sebelum dipakai).
  * Penyajian: tipe konten tetap dari tabel (bukan tebakan), `nosniff`, dan CSP `default-src 'none'; sandbox`
    sehingga berkas tidak bisa menjalankan apa pun walau dibuka langsung.
"""
import hashlib
import os
import re
import secrets
import struct
from datetime import datetime, timedelta, timezone

from flask import current_app

from ..utils import now_iso
from .sanitizer import MEDIA_NAME_RE

DEFAULT_MAX_IMAGE_BYTES = 5 * 1024 * 1024
DEFAULT_USER_QUOTA_BYTES = 50 * 1024 * 1024
DEFAULT_UPLOADS_PER_10_MIN = 30
MAX_SIDE_PX = 10_000
MAX_PIXELS = 40_000_000
MAX_ORIGINAL_NAME = 120

# jenis -> (ekstensi disimpan, ekstensi nama berkas yang cocok)
IMAGE_TYPES = {
    "image/png": ("png", {"png"}),
    "image/jpeg": ("jpg", {"jpg", "jpeg"}),
    "image/gif": ("gif", {"gif"}),
    "image/webp": ("webp", {"webp"}),
}
EXT_TO_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
ACCEPT_ATTR = ",".join(IMAGE_TYPES)  # untuk atribut accept pada <input type=file>


class UploadError(ValueError):
    """Unggahan ditolak; pesannya ramah dan aman ditampilkan ke pengguna. `status` = kode HTTP."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def limits():
    cfg = current_app.config
    return {
        "max_bytes": int(cfg.get("EDITOR_MAX_IMAGE_BYTES", DEFAULT_MAX_IMAGE_BYTES)),
        "quota": int(cfg.get("EDITOR_USER_QUOTA_BYTES", DEFAULT_USER_QUOTA_BYTES)),
        "per_10_min": int(cfg.get("EDITOR_UPLOADS_PER_10_MIN", DEFAULT_UPLOADS_PER_10_MIN)),
    }


def upload_dir():
    path = current_app.config.get("UPLOAD_FOLDER") or os.path.join(current_app.instance_path, "uploads")
    os.makedirs(path, exist_ok=True)
    return path


def human_size(num):
    return f"{num / (1024 * 1024):.0f} MB" if num >= 1024 * 1024 else f"{max(1, num // 1024)} KB"


# --------------------------------------------------------------------------
# Deteksi jenis dan ukuran dari isi berkas
# --------------------------------------------------------------------------
def _png(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or len(data) < 24:
        return None
    width, height = struct.unpack(">II", data[16:24])
    return "image/png", width, height


def _gif(data):
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 10:
        return None
    width, height = struct.unpack("<HH", data[6:10])
    return "image/gif", width, height


def _jpeg(data):
    if data[:3] != b"\xff\xd8\xff":
        return None
    i, n = 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:           # bantalan
            i += 1
            continue
        if marker in (0x01,) or 0xD0 <= marker <= 0xD9:   # penanda tanpa panjang
            i += 2
            continue
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 9 > n:
                return None
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return "image/jpeg", width, height
        i += 2 + length
    return None


def _webp(data):
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    kind = data[12:16]
    if kind == b"VP8 ":
        width, height = struct.unpack("<HH", data[26:30])
        return "image/webp", width & 0x3FFF, height & 0x3FFF
    if kind == b"VP8L":
        if data[20] != 0x2F:
            return None
        bits = struct.unpack("<I", data[21:25])[0]
        return "image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X":
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return "image/webp", width, height
    return None


def sniff_image(data):
    """(mime, lebar, tinggi) dari isi berkas, atau None bila bukan gambar yang didukung/rusak."""
    for probe in (_png, _jpeg, _gif, _webp):
        try:
            found = probe(data)
        except (struct.error, IndexError):
            found = None
        if found:
            return found
    return None


def clean_original_name(name):
    """Nama asli untuk metadata: hanya bagian nama berkas, tanpa kontrol/jalur, dipangkas."""
    base = re.split(r"[\\/]", str(name or ""))[-1]
    base = re.sub(r"[\x00-\x1f\x7f<>\"']", "", base).strip()
    return base[:MAX_ORIGINAL_NAME] or "gambar"


# --------------------------------------------------------------------------
# Validasi + simpan
# --------------------------------------------------------------------------
def read_limited(stream, max_bytes):
    """Baca paling banyak max_bytes + 1 byte; lebih dari max_bytes berarti terlalu besar."""
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UploadError(f"Ukuran gambar melebihi batas {human_size(max_bytes)}.", 413)
    return data


def validate_upload(filename, data):
    """Kembalikan (mime, ext, lebar, tinggi) bila gambar sah, selain itu UploadError."""
    cfg = limits()
    if not data:
        raise UploadError("Berkas kosong. Pilih gambar lain.")
    if len(data) > cfg["max_bytes"]:
        raise UploadError(f"Ukuran gambar melebihi batas {human_size(cfg['max_bytes'])}.", 413)
    ext = os.path.splitext(clean_original_name(filename))[1].lower().lstrip(".")
    if ext not in {e for _, exts in IMAGE_TYPES.values() for e in exts}:
        raise UploadError("Format tidak didukung. Pakai gambar PNG, JPG, GIF, atau WebP.", 415)
    found = sniff_image(data)
    if found is None:
        raise UploadError("Isi berkas bukan gambar yang valid. Pakai gambar PNG, JPG, GIF, atau WebP.", 415)
    mime, width, height = found
    if ext not in IMAGE_TYPES[mime][1]:
        raise UploadError("Ekstensi berkas tidak cocok dengan isinya. Simpan ulang gambar dengan format yang benar.", 415)
    if width < 1 or height < 1 or width > MAX_SIDE_PX or height > MAX_SIDE_PX or width * height > MAX_PIXELS:
        raise UploadError(f"Dimensi gambar terlalu besar (maksimal {MAX_SIDE_PX} px per sisi).", 413)
    return mime, IMAGE_TYPES[mime][0], width, height


def check_quota(db, user_id, new_bytes):
    cfg = limits()
    window = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
    recent = db.execute(
        "SELECT COUNT(*) FROM media_files WHERE owner_id = ? AND created_at >= ?", (user_id, window)).fetchone()[0]
    if recent >= cfg["per_10_min"]:
        raise UploadError("Terlalu banyak unggahan dalam waktu singkat. Coba lagi beberapa menit lagi.", 429)
    used = db.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM media_files WHERE owner_id = ?", (user_id,)).fetchone()[0]
    if used + new_bytes > cfg["quota"]:
        raise UploadError(f"Kuota penyimpanan gambar Anda ({human_size(cfg['quota'])}) sudah penuh.", 413)


def save_image(db, user_id, filename, data):
    """Validasi, tulis berkas ke disk, catat metadata. Mengembalikan dict gambar. Tidak melakukan commit
    sebelum berkas tertulis; bila INSERT gagal, berkas dihapus lagi."""
    mime, ext, width, height = validate_upload(filename, data)
    check_quota(db, user_id, len(data))
    stored = f"{secrets.token_hex(16)}.{ext}"
    assert MEDIA_NAME_RE.match(stored)
    folder = upload_dir()
    final = os.path.join(folder, stored)
    tmp = final + ".part"
    with open(tmp, "xb") as handle:
        handle.write(data)
    os.replace(tmp, final)
    try:
        cur = db.execute(
            "INSERT INTO media_files (owner_id, stored_name, original_name, mime_type, size_bytes, width, height, "
            "sha256, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, stored, clean_original_name(filename), mime, len(data), width, height,
             hashlib.sha256(data).hexdigest(), now_iso()))
        db.commit()
    except Exception:
        db.rollback()
        try:
            os.remove(final)
        except OSError:
            pass
        raise
    return {"id": cur.lastrowid, "name": stored, "mime": mime, "size": len(data), "width": width, "height": height}


def media_path(stored_name):
    """Jalur berkas di disk untuk nama tersimpan yang sah; None bila nama tidak sesuai pola."""
    if not MEDIA_NAME_RE.match(stored_name or ""):
        return None
    return os.path.join(upload_dir(), stored_name)
