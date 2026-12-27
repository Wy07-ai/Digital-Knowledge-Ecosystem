"""Rute modul Information System.

UC-IS-01 Registrasi  : GET/POST /infosys/register
UC-IS-02 Login       : GET/POST /infosys/login   (mendukung ?next=<halaman asal>; dibatasi, lihat throttle.py)
UC-IS-03 Logout      : POST     /infosys/logout  (GET hanya mengarahkan ke Beranda)

Control Panel (sidebar tab, aksen indigo; semua data HANYA milik g.user, lihat panel.py):
UC-IS-07 Ringkasan   : GET      /infosys/
UC-IS-04 Profil      : GET/POST /infosys/profil          (nama, bio, avatar_url)
UC-IS-05 Kata sandi  : POST     /infosys/profil/sandi
UC-IS-06 Log         : GET      /infosys/log?modul=&halaman=
                       GET      /infosys/log/ekspor       (CSV, hanya akun yang sedang masuk)
UC-IS-07 Statistik   : GET      /infosys/statistik
                       GET      /infosys/statistik/data   (JSON grafik, hanya akun yang sedang masuk)
                       GET      /infosys/statistik/ekspor (CSV, hanya akun yang sedang masuk)
UC-IS-08 Keamanan    : GET      /infosys/keamanan?halaman=   (riwayat login)
"""
import sqlite3

from flask import Response, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import DEFAULT_SETTINGS, MODULE_BY_KEY
from ..db import get_db
from ..utils import MSG_CSRF, csrf_valid, log_activity, login_required, now_iso, safe_next
from . import bp, panel, throttle
from .validation import (
    MSG_ACCOUNT_INACTIVE,
    MSG_EMAIL_TAKEN,
    MSG_LOGIN_FAILED,
    MSG_LOGIN_THROTTLED,
    normalize_email,
    normalize_name,
    validate_login,
    validate_register,
)

MODULE = "infosys"

# Hash tiruan: dipakai saat email tidak ditemukan agar waktu respons login tidak
# membocorkan apakah email itu terdaftar.
_DUMMY_HASH = generate_password_hash("dke-dummy-password")

# Tema/tampilan Guest (localStorage) dibawa ke akun baru bila nilainya sah.
_THEMES = ("light", "dark", "system")
_VIEWS = ("desktop", "mobile")


def _next_url():
    """Tujuan setelah login: dari query (GET) atau field tersembunyi (POST), hanya bila aman."""
    return safe_next(request.values.get("next"))


def _first_error_field(errors, order):
    return next((f for f in order if f in errors), None)


def _find_user_by_email(email):
    return get_db().execute(
        "SELECT * FROM users WHERE lower(email) = ?", (email,)
    ).fetchone()


# --------------------------------------------------------------------------
# Control Panel: kerangka tab (sidebar) dan pembantu
# --------------------------------------------------------------------------

PANEL_TABS = (
    # (kunci, endpoint, label, ikon, argumen URL)
    ("ringkasan", "infosys.index", "Ringkasan", "infosys", {}),
    ("log", "infosys.activity", "Log Aktivitas", "list", {}),
    ("statistik", "infosys.stats", "Statistik Semua Aplikasi", "chart", {}),
    # Profil, kata sandi, dan riwayat masuk pindah ke Pengaturan (bagian Akun dan Keamanan).
    ("pengaturan", "main.settings_section", "Pengaturan", "settings", {"section": "akun"}),
)


@bp.app_template_filter("waktu")
def _waktu_filter(value):
    return panel.format_time(value)


@bp.app_template_filter("aksi")
def _aksi_filter(value):
    return panel.action_label(value)


@bp.app_context_processor
def _panel_helpers():
    return {"PANEL_TABS": PANEL_TABS, "initials": panel.initials}


def _uid():
    """Satu-satunya sumber id pengguna untuk data panel: sesi, bukan input permintaan."""
    return g.user["id"]


def _panel(template, tab, title, status=200, **ctx):
    return render_template(template, tab=tab, page_title=title, **ctx), status


def _csv_download(text, filename):
    resp = Response("\ufeff" + text, mimetype="text/csv; charset=utf-8")
    resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _url_with(endpoint, **params):
    return url_for(endpoint, **{k: v for k, v in params.items() if v not in (None, "", 1)})


def _pagination_ctx(endpoint, info, **params):
    """Tautan halaman sebelumnya/berikutnya + nomor yang ditampilkan (dengan elipsis)."""
    page, pages = info["page"], info["pages"]
    shown = sorted({1, pages, page - 1, page, page + 1} & set(range(1, pages + 1)))
    items, prev = [], 0
    for n in shown:
        if n - prev > 1:
            items.append(None)  # elipsis
        items.append(n)
        prev = n
    return {**info, "numbers": items,
            "url": lambda n: _url_with(endpoint, **params, halaman=n)}


@bp.route("/")
def index():
    if g.user is None:  # Guest: gerbang masuk Control Panel
        return render_template("infosys/index.html", page_title="Information System", tab=None)
    db, uid = get_db(), _uid()
    stats, courses = panel.user_stats(db, uid)
    logins = panel.fetch_logs(db, uid, 2, action="login")
    return _panel("infosys/index.html", "ringkasan", "Ringkasan", stats=stats, courses=courses,
                  recent=panel.fetch_logs(db, uid, 5), total_logs=panel.count_logs(db, uid),
                  previous_login=logins[1]["created_at"] if len(logins) > 1 else None)


# --------------------------------------------------------------------------
# UC-IS-04 Profil dan UC-IS-05 Ubah kata sandi: kini bagian Pengaturan terpadu
#   Profil      -> Pengaturan > Akun       (app/main/settings_hub.py)
#   Kata sandi  -> Pengaturan > Keamanan   (throttle dan validasi tetap dari paket ini)
# Alamat lama dialihkan permanen; 308 menjaga metode, jadi form lama yang masih terbuka tetap sampai.
# --------------------------------------------------------------------------
@bp.route("/profil", methods=["GET", "POST"])
def profile():
    return redirect(url_for("main.settings_section", section="akun"), code=308)


@bp.route("/profil/sandi", methods=["POST"])
def change_password():
    return redirect(url_for("main.settings_section", section="keamanan", _anchor="sandi"), code=308)


# --------------------------------------------------------------------------
# UC-IS-06 Log aktivitas (filter modul + paginasi)
# --------------------------------------------------------------------------
@bp.route("/log")
@login_required
def activity():
    db, uid = get_db(), _uid()
    raw = (request.args.get("modul") or "").strip()
    module = raw if raw in MODULE_BY_KEY else None      # nilai tak dikenal = tanpa filter
    info = panel.paginate(panel.count_logs(db, uid, module), panel.parse_page(request.args.get("halaman")))
    rows = panel.fetch_logs(db, uid, info["per_page"], info["offset"], module)
    return _panel("infosys/activity.html", "log", "Log Aktivitas", rows=rows, module=module,
                  invalid_filter=bool(raw) and module is None,
                  all_total=panel.count_logs(db, uid), counts=panel.module_counts(db, uid),
                  pager=_pagination_ctx("infosys.activity", info, modul=module))


@bp.route("/log/ekspor")
@login_required
def export_activity():
    raw = (request.args.get("modul") or "").strip()
    module = raw if raw in MODULE_BY_KEY else None
    filename = f"log-aktivitas-{module}.csv" if module else "log-aktivitas.csv"
    return _csv_download(panel.logs_csv(get_db(), _uid(), module), filename)


# --------------------------------------------------------------------------
# UC-IS-07 Statistik lintas modul
# --------------------------------------------------------------------------
@bp.route("/statistik")
@login_required
def stats():
    db, uid = get_db(), _uid()
    stats_, courses = panel.user_stats(db, uid)
    return _panel("infosys/stats.html", "statistik", "Statistik Semua Aplikasi",
                  stats=stats_, courses=courses, activity=panel.module_activity(db, uid),
                  charts=panel.chart_data(db, uid))


@bp.route("/statistik/data")
@login_required
def stats_data():
    resp = jsonify(panel.chart_data(get_db(), _uid()))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/statistik/ekspor")
@login_required
def export_stats():
    return _csv_download(panel.stats_csv(get_db(), _uid()), "statistik.csv")


# --------------------------------------------------------------------------
# UC-IS-08 Keamanan (riwayat login): kini Pengaturan > Keamanan; ?halaman= ikut dibawa
# --------------------------------------------------------------------------
@bp.route("/keamanan")
def security():
    page = panel.parse_page(request.args.get("halaman"))
    return redirect(url_for("main.settings_section", section="keamanan", **({"halaman": page} if page > 1 else {})),
                    code=301)


# --------------------------------------------------------------------------
# UC-IS-01 Registrasi
# --------------------------------------------------------------------------
@bp.route("/register", methods=["GET", "POST"])
def register():
    next_url = _next_url()
    if g.user is not None:
        return redirect(next_url or url_for("main.index"))

    if request.method == "GET":
        return render_template("infosys/register.html", page_title="Daftar",
                               next_url=next_url, values={}, errors={}, focus="name")

    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("infosys.register", next=next_url) if next_url
                        else url_for("infosys.register"))

    name = normalize_name(request.form.get("name"))
    email = normalize_email(request.form.get("email"))
    password = request.form.get("password", "")
    confirm = request.form.get("confirm", "")

    errors = validate_register(name, email, password, confirm)
    status = 400
    if not errors and _find_user_by_email(email) is not None:
        errors["email"] = MSG_EMAIL_TAKEN
        status = 409

    if errors:
        focus = _first_error_field(errors, ("name", "email", "password", "confirm"))
        # Kata sandi tidak pernah dikirim balik ke HTML.
        return render_template("infosys/register.html", page_title="Daftar", next_url=next_url,
                               values={"name": name, "email": email}, errors=errors,
                               focus=focus), status

    theme = request.form.get("pref_theme")
    view = request.form.get("pref_view")
    theme = theme if theme in _THEMES else DEFAULT_SETTINGS["theme"]
    view = view if view in _VIEWS else DEFAULT_SETTINGS["view_mode"]

    db = get_db()
    try:
        # users + user_settings + activity_logs dalam SATU transaksi: gagal satu, batal semua.
        cur = db.execute(
            "INSERT INTO users (full_name, email, password_hash, role, is_active, created_at) "
            "VALUES (?, ?, ?, 'member', 1, ?)",
            (name, email, generate_password_hash(password), now_iso()),
        )
        user_id = cur.lastrowid
        db.execute(
            "INSERT INTO user_settings (user_id, theme, view_mode, landing_mode, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, theme, view, DEFAULT_SETTINGS["landing_mode"], now_iso()),
        )
        log_activity(MODULE, "register", "Akun baru dibuat", user_id=user_id, commit=False)
        db.commit()
    except sqlite3.IntegrityError:
        # Dua pendaftaran email yang sama bersamaan: UNIQUE(email) di database menang.
        db.rollback()
        return render_template("infosys/register.html", page_title="Daftar", next_url=next_url,
                               values={"name": name, "email": email},
                               errors={"email": MSG_EMAIL_TAKEN}, focus="email"), 409
    except sqlite3.Error:
        db.rollback()
        flash("Akun belum bisa dibuat. Coba lagi sebentar lagi.", "error")
        return render_template("infosys/register.html", page_title="Daftar", next_url=next_url,
                               values={"name": name, "email": email}, errors={},
                               focus="name"), 503

    # Alur Blueprint: Registrasi, lalu login. Email diisikan otomatis di halaman login.
    session["login_prefill_email"] = email
    flash("Akun berhasil dibuat. Masuk dengan email dan kata sandi Anda.", "success")
    return redirect(url_for("infosys.login", next=next_url) if next_url
                    else url_for("infosys.login"))


# --------------------------------------------------------------------------
# UC-IS-02 Login
# --------------------------------------------------------------------------
@bp.route("/login", methods=["GET", "POST"])
def login():
    next_url = _next_url()
    if g.user is not None:
        return redirect(next_url or url_for("main.index"))

    if request.method == "GET":
        email = session.pop("login_prefill_email", "")
        return render_template("infosys/login.html", page_title="Masuk", next_url=next_url,
                               values={"email": email}, errors={},
                               focus="password" if email else "email")

    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("infosys.login", next=next_url) if next_url
                        else url_for("infosys.login"))

    email = normalize_email(request.form.get("email"))
    password = request.form.get("password", "")

    # 2b) Pembatas percobaan (throttle.py): terlalu banyak kegagalan untuk email ini atau dari IP ini
    # dalam jendela waktu -> 429, bahkan bila kata sandinya benar. Berlaku sama untuk email terdaftar
    # dan tidak, jadi tidak membocorkan akun. Percobaan yang ditolak tidak dicatat (jendela tidak
    # diperpanjang oleh percobaan baru).
    if throttle.login_blocked(email):
        flash(MSG_LOGIN_THROTTLED, "error")
        return render_template("infosys/login.html", page_title="Masuk", next_url=next_url,
                               values={"email": email}, errors={}, focus="email"), 429

    # 3) Validasi format. 3a) Format salah: pesan di bawah kolom.
    errors = validate_login(email, password)
    if errors:
        focus = _first_error_field(errors, ("email", "password"))
        return render_template("infosys/login.html", page_title="Masuk", next_url=next_url,
                               values={"email": email}, errors=errors, focus=focus), 400

    # 4) Cocokkan hash. Selalu jalankan satu pemeriksaan hash (waktu respons seragam).
    user = _find_user_by_email(email)
    password_ok = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, password)

    if user is None or not password_ok:
        # 4a) Toast error + fokus kembali ke kolom kata sandi. Pesan sama untuk email
        # tak dikenal dan kata sandi salah (tidak membocorkan akun mana yang ada). Kegagalan dicatat
        # untuk kedua kasus (login_failed) agar hitungan pembatas dan waktu respons tetap seragam.
        throttle.record_login_failure(email, user["id"] if user else None)
        flash(MSG_LOGIN_FAILED, "error")
        return render_template("infosys/login.html", page_title="Masuk", next_url=next_url,
                               values={"email": email}, errors={}, focus="password"), 401

    if not user["is_active"]:  # dicek setelah kata sandi benar agar status akun tidak bocor
        flash(MSG_ACCOUNT_INACTIVE, "error")
        return render_template("infosys/login.html", page_title="Masuk", next_url=next_url,
                               values={"email": email}, errors={}, focus="email"), 403

    # 5) Buat sesi baru (session.clear() membuang data sesi lama, termasuk token CSRF lama)
    # dan catat activity_logs.
    session.clear()
    session["user_id"] = user["id"]
    db = get_db()
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso(), user["id"]))
    log_activity(MODULE, "login", "Berhasil masuk", user_id=user["id"], commit=False)
    db.commit()

    flash(f"Selamat datang kembali, {user['full_name'].split()[0]}.", "success")
    # 5a) Dikembalikan ke halaman asal; selain itu ke Beranda 6 kotak.
    return redirect(next_url or url_for("main.index"))


# --------------------------------------------------------------------------
# UC-IS-03 Logout
# --------------------------------------------------------------------------
@bp.route("/logout", methods=["GET", "POST"])
def logout():
    if request.method == "GET":
        # Membuka URL ini langsung TIDAK mengeluarkan siapa pun (cegah logout lewat tautan/gambar
        # dari situs lain). Tombol "Keluar" di Top-Bar memakai POST.
        return redirect(url_for("main.index"))

    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("main.index"))

    if g.user is not None:
        log_activity(MODULE, "logout", "Keluar dari akun", commit=True)   # sebelum sesi dihapus
        session.clear()
        flash("Anda sudah keluar. Sampai jumpa lagi.", "success")
    return redirect(url_for("main.index"))
