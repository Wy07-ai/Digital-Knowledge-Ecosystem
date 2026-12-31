"""Fungsi bantu yang dipakai lintas modul."""
import hmac
import re
import secrets
import unicodedata
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import urlencode, urlsplit

from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.routing import BuildError

from .db import get_db

# Rute login berada di blueprint infosys (dibuat di Prompt 5).
LOGIN_ENDPOINT = "infosys.login"
LOGIN_FALLBACK_PATH = "/infosys/login"


def now_iso():
    """Waktu saat ini (UTC) dalam format ISO-8601, mis. 2026-11-13T03:06:00+00:00."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Redirect aman dan login_required
# --------------------------------------------------------------------------
def is_safe_next(target):
    """True hanya untuk jalur lokal (mis. /forum/thread/3). Mencegah open redirect.

    Menolak URL absolut (https://...), protocol-relative (//evil.com),
    backslash, dan karakter kontrol yang diabaikan sebagian peramban.
    """
    if not target or not target.startswith("/") or target.startswith("//"):
        return False
    if any(ch in target for ch in "\\\r\n\t"):
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc


# Halaman autentikasi tidak boleh jadi tujuan "next" (mencegah putaran login -> login).
AUTH_PATHS = ("/infosys/login", "/infosys/register", "/infosys/logout")


def safe_next(target):
    """Kembalikan `target` bila aman dipakai sebagai tujuan setelah login, selain itu None.

    Aman = lolos is_safe_next() (jalur lokal saja) dan bukan halaman login/register/logout.
    """
    if not is_safe_next(target):
        return None
    path = urlsplit(target).path.rstrip("/")
    if path in AUTH_PATHS:
        return None
    return target


def _origin_path():
    """Halaman asal yang akan dituju setelah login, atau None bila tidak ada."""
    if request.method == "GET":
        return request.full_path.rstrip("?")
    # Untuk POST, kembali ke halaman pengirim (hanya bila di situs yang sama).
    if request.referrer:
        ref = urlsplit(request.referrer)
        if ref.netloc == request.host:
            path = ref.path + (f"?{ref.query}" if ref.query else "")
            return path
    return None


def _login_url(next_path):
    params = {"next": next_path} if next_path and is_safe_next(next_path) else {}
    try:
        return url_for(LOGIN_ENDPOINT, **params)
    except BuildError:  # rute login belum dibuat (skeleton Fase 0)
        query = f"?{urlencode(params)}" if params else ""
        return LOGIN_FALLBACK_PATH + query


def login_required(view):
    """Wajibkan login; Guest diarahkan ke /login?next=<halaman asal>."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            flash(MSG_LOGIN_REQUIRED, "warning")
            return redirect(_login_url(_origin_path()))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    """Khusus admin (users.role = 'admin'). Guest diarahkan ke login (seperti login_required);
    Member biasa mendapat 403. Pemeriksaan ada di server, bukan hanya menyembunyikan tautan."""

    @login_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------
# CSRF (token per sesi, tanpa ekstensi tambahan)
# --------------------------------------------------------------------------
CSRF_SESSION_KEY = "_csrf_token"
from .messages import MSG_CSRF, MSG_LOGIN_REQUIRED  # noqa: E402,F401  (kalimat ada di app/messages.py)


def csrf_token():
    """Token CSRF sesi ini (dibuat bila belum ada). Tersedia di template: {{ csrf_token() }}."""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def csrf_valid():
    """True bila field form `csrf_token` cocok dengan token di sesi (dibandingkan konstan-waktu)."""
    expected = session.get(CSRF_SESSION_KEY)
    sent = request.form.get("csrf_token", "")
    return bool(expected) and hmac.compare_digest(str(expected), str(sent))


# --------------------------------------------------------------------------
# Log aktivitas dan notifikasi
# (nama kolom sudah disesuaikan dengan schema.sql / Blueprint 3.3)
# --------------------------------------------------------------------------
def log_activity(module, action, detail=None, user_id=None, commit=True):
    """Catat satu baris ke activity_logs untuk pengguna yang sedang login.

    Beri commit=False bila dipanggil di dalam transaksi yang lebih besar
    (mis. checkout) agar ikut COMMIT/ROLLBACK bersama transaksinya.
    """
    if user_id is None and g.get("user") is not None:
        user_id = g.user["id"]
    if user_id is None:  # Guest tidak dicatat
        return
    db = get_db()
    db.execute(
        "INSERT INTO activity_logs (user_id, module_key, action, detail, ip_address, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, module, action, detail, request.remote_addr, now_iso()),
    )
    if commit:
        db.commit()


def notify(user_id, title, body=None, link=None, module=None, commit=True):
    """Buat notifikasi untuk user_id (tampil di lonceng Top-Bar)."""
    # Preferensi modul baru default aktif agar akun lama tetap menerima notifikasi.
    if module:
        from .module_settings import get_setting
        if get_setting(user_id, module, "notifications_enabled", default="1") == "0":
            return
    # schema.sql (Blueprint 3.3) hanya punya kolom `message` dan `link_url`,
    # jadi judul dan isi digabung menjadi satu pesan.
    message = f"{title}: {body}" if body else title
    db = get_db()
    db.execute(
        "INSERT INTO notifications (user_id, module_key, message, link_url, is_read, created_at) "
        "VALUES (?, ?, ?, ?, 0, ?)",
        (user_id, module, message, link, now_iso()),
    )
    if commit:
        db.commit()


# --------------------------------------------------------------------------
# Slug
# --------------------------------------------------------------------------
def slugify(text, max_length=80):
    """'Belajar Flask: Dasar-dasar!' -> 'belajar-flask-dasar-dasar'."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:max_length].strip("-")


# --------------------------------------------------------------------------
# Helper untuk template (Top-Bar): URL aman, URL login, ringkasan notifikasi
# --------------------------------------------------------------------------
def safe_url_for(endpoint, fallback, **values):
    """url_for() yang tidak error bila rute belum dibuat (mis. login di Fase 1 awal)."""
    try:
        return url_for(endpoint, **values)
    except BuildError:
        return fallback


def current_login_url():
    """URL login untuk Guest, membawa ?next=<halaman sekarang> (kecuali di halaman login sendiri)."""
    if request.endpoint in ("infosys.login", "infosys.register"):
        return _login_url(None)
    return _login_url(_origin_path())


def mark_notifications_read(user_id, notification_id=None):
    """Tandai notifikasi milik user_id sebagai dibaca (satu bila notification_id diisi, selain itu semua).

    Selalu memakai `WHERE user_id = ?`, sehingga id milik orang lain tidak berpengaruh.
    Mengembalikan jumlah notifikasi yang masih belum dibaca.
    """
    db = get_db()
    sql, params = "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", [user_id]
    if notification_id is not None:
        sql += " AND id = ?"
        params.append(notification_id)
    db.execute(sql, params)
    db.commit()
    return db.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (user_id,)
    ).fetchone()[0]


def notification_summary(limit=5):
    """Jumlah notifikasi belum dibaca dan `limit` notifikasi terbaru milik Member.

    Dikembalikan sebagai dict {"unread": int, "rows": [{id, message, link, is_read, module, when}]}.
    Hasil disimpan di g agar pemanggilan berulang dalam satu permintaan tidak mengulang kueri.
    """
    cached = g.get("_notif_summary")
    if cached is not None:
        return cached
    summary = {"unread": 0, "rows": []}
    if g.get("user") is not None:
        try:
            db = get_db()
            uid = g.user["id"]
            summary["unread"] = db.execute(
                "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (uid,)
            ).fetchone()[0]
            from . import MODULE_BY_KEY  # impor lokal: app/__init__ mengimpor utils lebih dulu
            from .main.launcher import friendly_when

            for row in db.execute(
                "SELECT id, module_key, message, link_url, is_read, created_at FROM notifications "
                "WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?", (uid, limit)
            ):
                link = row["link_url"] if is_safe_next(row["link_url"]) else None
                module = MODULE_BY_KEY.get(row["module_key"])
                summary["rows"].append({
                    "id": row["id"], "message": row["message"], "link": link,
                    "is_read": bool(row["is_read"]),
                    "module": module["name"] if module else None,
                    "when": friendly_when(row["created_at"]),
                })
        except Exception:  # tabel belum ada / DB belum di-seed: lonceng tetap tampil kosong
            pass
    g._notif_summary = summary
    return summary
