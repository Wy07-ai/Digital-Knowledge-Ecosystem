"""API pengaturan global Member: POST /api/settings/global.

Dipanggil oleh static/js/theme.js, display.js, dan settings.js saat Member mengubah pengaturan di panel Pengaturan.
Guest tidak memakai endpoint ini (disimpan di localStorage).
Body JSON (sebagian atau semua kolom):
    {"theme": "light|dark|system", "view_mode": "desktop|mobile",
     "landing_mode": "launcher|last_module",
     "text_size": "small|normal|large|xlarge", "density": "comfortable|compact",
     "reduce_motion": true|false, "high_contrast": true|false}
Empat kolom terakhir adalah preferensi Tampilan dan Aksesibilitas (static/js/display.js); tema dan tampilan
(desktop/mobile) tetap dari theme.js; landing_mode dari settings.js. Semuanya diatur dari satu tempat: panel Pengaturan.

POST /api/notifications/read menandai notifikasi Member sebagai dibaca (dipanggil notif.js):
    {"id": <id notifikasi>}  atau  {"all": true}   ->  {"ok": true, "unread": <sisa belum dibaca>}
"""
import sqlite3

from flask import g, jsonify, request

from .. import db
from ..messages import (
    MSG_API_LOGIN_REQUIRED, MSG_DATA_INVALID, MSG_JSON_REQUIRED, MSG_REQUEST_REJECTED, MSG_SAVE_FAILED,
)
from ..utils import mark_notifications_read, now_iso
from . import bp

# Daftar putih kolom -> nilai yang diizinkan. Nama kolom TIDAK pernah berasal dari input.
ALLOWED = {
    "theme": ("light", "dark", "system"),
    "view_mode": ("desktop", "mobile"),
    "landing_mode": ("launcher", "last_module"),
    "text_size": ("small", "normal", "large", "xlarge"),
    "density": ("comfortable", "compact"),
}
# Kolom ber-nilai boolean JSON (true/false, bukan 0/1/teks); disimpan sebagai INTEGER 0/1.
BOOLEAN_FIELDS = ("reduce_motion", "high_contrast")


def _json_error(message, status):
    resp = jsonify(ok=False, error=message)
    resp.status_code = status
    return resp


def _api_guard():
    """Penjaga bersama endpoint JSON Member: kembalikan respons error, atau None bila lolos."""
    if g.get("user") is None:
        return _json_error(MSG_API_LOGIN_REQUIRED, 401)

    # Perlindungan CSRF ringan tanpa token: hanya JSON same-origin. Browser tidak bisa
    # mengirim Content-Type application/json lintas situs tanpa preflight CORS (yang
    # tidak kita aktifkan); Sec-Fetch-Site menolak permintaan lintas situs secara eksplisit.
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return _json_error(MSG_REQUEST_REJECTED, 403)
    if not request.is_json:
        return _json_error(MSG_JSON_REQUIRED, 415)
    return None


@bp.post("/api/notifications/read")
def read_notifications():
    denied = _api_guard()
    if denied is not None:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return _json_error("Data notifikasi belum sesuai. Muat ulang halaman lalu coba lagi.", 400)
    if data.get("all") is True:
        notification_id = None
    else:
        notification_id = data.get("id")
        if not isinstance(notification_id, int) or isinstance(notification_id, bool):
            return _json_error("Pilih notifikasi yang akan ditandai dibaca.", 400)
    try:
        unread = mark_notifications_read(g.user["id"], notification_id)
    except sqlite3.Error:
        return _json_error("Notifikasi belum bisa diperbarui. Coba lagi sebentar lagi.", 503)
    resp = jsonify(ok=True, unread=unread)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/api/settings/global")
def update_global_settings():
    denied = _api_guard()
    if denied is not None:
        return denied

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return _json_error(MSG_DATA_INVALID, 400)

    unknown = sorted(set(data) - set(ALLOWED) - set(BOOLEAN_FIELDS))
    if unknown:
        return _json_error(f"Pengaturan tidak dikenal: {', '.join(unknown)}.", 400)
    for key, value in data.items():
        if key in BOOLEAN_FIELDS:
            if not isinstance(value, bool):
                return _json_error(f"Nilai {key} belum sesuai. Pilih aktif atau nonaktif.", 400)
        elif not isinstance(value, str) or value not in ALLOWED[key]:
            return _json_error(f"Nilai {key} belum sesuai. Pilih salah satu: {', '.join(ALLOWED[key])}.", 400)

    columns = list(data)                                   # sudah lolos daftar putih
    placeholders = ", ".join("?" for _ in columns)
    updates = ", ".join(f"{c} = excluded.{c}" for c in columns + ["updated_at"])
    try:
        conn = db.get_db()
        conn.execute(
            f"INSERT INTO user_settings (user_id, {', '.join(columns)}, updated_at) "
            f"VALUES (?, {placeholders}, ?) "
            f"ON CONFLICT(user_id) DO UPDATE SET {updates}",
            [g.user["id"], *[int(data[c]) if c in BOOLEAN_FIELDS else data[c] for c in columns], now_iso()],
        )
        conn.commit()
    except sqlite3.Error:
        return _json_error(MSG_SAVE_FAILED, 503)

    resp = jsonify(ok=True, saved=data)
    resp.headers["Cache-Control"] = "no-store"
    return resp
