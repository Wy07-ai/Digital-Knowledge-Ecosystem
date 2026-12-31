"""Pengaturan terpadu: SATU halaman dengan sidebar bagian (Akun, Keamanan, Tampilan, Notifikasi, Belajar, Belanja, Konten).

Menggantikan pengaturan yang dulu terpencar di 8 tempat: panel Pengaturan umum, tab Pengaturan di lima aplikasi
(E-Commerce, E-Learning, E-Tutorial, Portal, Forum), Profil, dan Pengaturan Keamanan.

  GET  /pengaturan                 Tampilan (alias /pengaturan/tampilan; Guest boleh)
  GET  /pengaturan/<bagian>        akun | keamanan | tampilan | notifikasi | belajar | belanja | konten
  POST /pengaturan/<bagian>        simpan; kolom tersembunyi `form` memilih form bila satu bagian punya beberapa

Bagian selain Tampilan hanya untuk Member (Guest diarahkan ke halaman masuk, lalu kembali ke sini).
Logika tiap pengaturan TIDAK ditulis ulang di sini: validasi, penyimpanan, dan log aktivitas tetap dikerjakan
fungsi milik aplikasinya (elearning.read_settings_form, ecommerce.read_settings_form, forum.save_notify, dst.).
Alamat lama (/infosys/profil, /infosys/keamanan, /<aplikasi>/pengaturan) dialihkan ke bagian yang sesuai.
Impor aplikasi dilakukan di dalam fungsi agar tidak membuat impor melingkar dengan blueprint masing-masing.
"""
import sqlite3
from collections import namedtuple

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import get_db
from ..messages import MSG_FORM_INVALID
from ..module_settings import MSG_SAVE_FAILED, msg_saved
from ..utils import MSG_CSRF, csrf_valid, log_activity, login_required, notify
from . import bp

Section = namedtuple("Section", "key label icon blurb member_only")

SECTIONS = (
    Section("akun", "Akun", "user", "Nama, bio, foto profil, dan privasi profil Forum.", True),
    Section("keamanan", "Keamanan", "shield", "Kata sandi dan riwayat masuk akun Anda.", True),
    Section("tampilan", "Tampilan", "sliders",
            "Tema, ukuran teks, kerapatan, aksesibilitas, tata letak, dan ukuran huruf tutorial.", False),
    Section("notifikasi", "Notifikasi", "bell", "Pemberitahuan yang Anda terima.", True),
    Section("belajar", "Belajar", "elearning", "Kecepatan video dan target belajar harian.", True),
    Section("belanja", "Belanja", "ecommerce", "Alamat penerima dan metode pembayaran favorit.", True),
    Section("konten", "Konten", "portal", "Kategori favorit untuk beranda Portal.", True),
)
SECTION_BY_KEY = {s.key: s for s in SECTIONS}
DEFAULT_SECTION = "tampilan"


def section_label(key):
    found = SECTION_BY_KEY.get(key)
    return found.label if found else "Pengaturan"


def _uid():
    return g.user["id"]


def _to_section(key, **params):
    return redirect(url_for("main.settings_section", section=key, **params))


def _db_failed(log_message, *args):
    get_db().rollback()
    current_app.logger.exception(log_message, *args)
    flash(MSG_SAVE_FAILED, "error")


# --------------------------------------------------------------------------
# Konteks tiap bagian (data untuk template settings/_<bagian>.html)
# --------------------------------------------------------------------------
def _ctx_akun():
    from ..forum.routes import forum_settings_values, privacy_choices
    u = g.user
    privacy, _ = forum_settings_values(_uid())
    return {"values": {"name": u["full_name"], "bio": u["bio"] or "", "avatar_url": u["avatar_url"] or ""},
            "pf_errors": {}, "focus": None,
            "privacy": privacy, "privacy_choices": privacy_choices(), "privacy_error": None}


def _ctx_keamanan():
    from ..infosys import panel
    from ..infosys.routes import _pagination_ctx
    db = get_db()
    total = panel.count_logs(db, _uid(), action="login")
    info = panel.paginate(total, panel.parse_page(request.args.get("halaman")))
    rows = panel.fetch_logs(db, _uid(), info["per_page"], info["offset"], action="login")
    ips = {r["ip_address"] for r in rows if r["ip_address"]}
    return {"pw_errors": {}, "focus": None, "rows": rows, "total": total, "many_ips": len(ips) > 1,
            "pager": _pagination_ctx("main.settings_section", info, section="keamanan")}


def _ctx_tampilan():
    from ..etutorial.routes import FONT_CHOICES, get_font_size
    return {"font": get_font_size(), "font_choices": FONT_CHOICES, "font_error": None}


def _ctx_notifikasi():
    from ..forum.routes import forum_settings_values
    from ..module_settings import get_setting
    db = get_db()
    return {"notify_on": forum_settings_values(_uid())[1],
            "module_notify": {key: get_setting(_uid(), key, "notifications_enabled", "1", db=db) != "0"
                              for key in ("forum", "elearning")}}


def _ctx_belajar():
    from ..elearning import routes as el
    return {"values": el.get_settings(_uid()), "errors": {}, "speeds": el.SPEED_CHOICES,
            "speed_label": el.speed_label, "goal_min": el.GOAL_MIN, "goal_max": el.GOAL_MAX,
            "goal_step": el.GOAL_STEP}


def _ctx_belanja():
    from ..ecommerce import routes as ec
    return {"values": ec._ecommerce_settings(_uid()), "errors": {}, "payment_methods": ec.PAYMENT_METHODS}


def _ctx_konten():
    from ..portal import routes as pt
    categories = pt.get_categories(get_db())
    return {"categories": categories, "preferred": pt.get_preferred({c["slug"] for c in categories})}


CONTEXTS = {"akun": _ctx_akun, "keamanan": _ctx_keamanan, "tampilan": _ctx_tampilan,
            "notifikasi": _ctx_notifikasi, "belajar": _ctx_belajar, "belanja": _ctx_belanja, "konten": _ctx_konten}


# --------------------------------------------------------------------------
# Penyimpanan (POST). Mengembalikan response (redirect) atau (perubahan_konteks, status) untuk menampilkan galat.
# --------------------------------------------------------------------------
def _post_akun():
    form = request.form.get("form", "profil")
    if form == "privasi":
        from ..forum.routes import save_privacy
        try:
            ok = save_privacy(_uid(), request.form.get("profile_privacy"))
        except sqlite3.Error:
            _db_failed("Gagal menyimpan privasi Forum user_id=%s", _uid())
            return _to_section("akun")
        if not ok:
            return {"privacy_error": "Pilih salah satu opsi privasi yang tersedia."}, 400
        flash(msg_saved("Forum"), "success")
        return _to_section("akun")
    return _post_profil()


def _post_profil():
    from ..infosys.validation import normalize_avatar_url, normalize_bio, normalize_name, validate_profile
    values = {"name": normalize_name(request.form.get("name")),
              "bio": normalize_bio(request.form.get("bio")),
              "avatar_url": normalize_avatar_url(request.form.get("avatar_url"))}
    errors = validate_profile(values["name"], values["bio"], values["avatar_url"])
    if errors:
        flash(MSG_FORM_INVALID, "error")
        focus = next((f for f in ("name", "bio", "avatar_url") if f in errors), None)
        return {"values": values, "pf_errors": errors, "focus": focus}, 400

    u = g.user
    current = {"name": u["full_name"], "bio": u["bio"] or "", "avatar_url": u["avatar_url"] or ""}
    changed = [label for key, label in (("name", "nama"), ("bio", "bio"), ("avatar_url", "foto profil"))
               if values[key] != current[key]]
    if not changed:
        flash("Tidak ada perubahan untuk disimpan.", "info")
        return _to_section("akun")

    db = get_db()
    try:
        db.execute("UPDATE users SET full_name = ?, bio = ?, avatar_url = ? WHERE id = ?",
                   (values["name"], values["bio"] or None, values["avatar_url"] or None, _uid()))
        log_activity("infosys", "update_profile", "Profil diperbarui: " + ", ".join(changed), commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        flash("Profil belum bisa disimpan. Coba lagi sebentar lagi.", "error")
        return {"values": values}, 503
    flash("Profil berhasil disimpan.", "success")
    return _to_section("akun")


def _post_keamanan():
    from ..infosys import throttle
    from ..infosys.validation import (MSG_CURRENT_WRONG, MSG_PASSWORD_LOCKED, validate_password_change)
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    errors = validate_password_change(current, new, confirm)

    # Pembatas yang sama dengan login (throttle.py): hitungan dari activity_logs per akun dan per IP.
    if not errors and throttle.password_change_blocked(_uid()):
        errors["current_password"] = MSG_PASSWORD_LOCKED
    elif not errors and not check_password_hash(g.user["password_hash"], current):
        errors["current_password"] = MSG_CURRENT_WRONG
        log_activity("infosys", "password_change_failed", "Kata sandi saat ini salah")

    if errors:
        locked = throttle.password_change_blocked(_uid())   # termasuk kegagalan yang baru dicatat
        flash(MSG_PASSWORD_LOCKED if locked else MSG_FORM_INVALID, "error")
        focus = next((f for f in ("current_password", "new_password", "confirm_password") if f in errors), None)
        # Kata sandi tidak pernah dikirim balik ke HTML.
        return {"pw_errors": errors, "focus": focus}, (429 if locked else 400)

    db = get_db()
    try:
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), _uid()))
        log_activity("infosys", "change_password", "Kata sandi diubah", commit=False)
        notify(_uid(), "Kata sandi diubah",
               "Jika bukan Anda yang melakukannya, segera ubah kata sandi lagi.",
               link=url_for("main.settings_section", section="keamanan"), module="infosys", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        flash("Kata sandi belum bisa diubah. Coba lagi sebentar lagi.", "error")
        return {}, 503
    flash("Kata sandi berhasil diubah.", "success")
    return _to_section("keamanan", _anchor="sandi")


def _post_tampilan():
    """Satu-satunya form di bagian ini: ukuran huruf tutorial (tema dan lainnya tersimpan langsung oleh display.js)."""
    from ..etutorial import routes as et
    font = request.form.get("font_size", "").strip()
    if font not in et.FONT_LABEL:
        return {"font_error": "Pilih salah satu ukuran huruf yang tersedia."}, 400
    response = redirect(url_for("main.settings_section", section="tampilan", _anchor="ukuran-huruf-tutorial"))
    if g.user is not None:
        try:
            et.save_font_size(_uid(), font)
        except sqlite3.Error:
            _db_failed("Gagal menyimpan font_size user_id=%s", _uid())
            return response
    else:
        et.set_font_cookie(response, font)
    flash(msg_saved("E-Tutorial", f"Ukuran huruf tutorial: {et.FONT_LABEL[font].lower()}."), "success")
    return response


def _post_notifikasi():
    from ..forum.routes import save_notify
    from ..module_settings import get_setting, set_setting
    module_values = {key: request.form.get("notifications_" + key,
                                           get_setting(_uid(), key, "notifications_enabled", "1"))
                     for key in ("forum", "elearning")}
    if any(value not in ("0", "1") for value in module_values.values()):
        flash("Pilihan notifikasi aplikasi tidak dikenali.", "error")
        return _to_section("notifikasi")
    reply_value = request.form.get("notify_reply")
    if reply_value not in ("0", "1"):
        flash("Pilihan notifikasi Forum tidak dikenali.", "error")
        return _to_section("notifikasi")
    try:
        db = get_db()
        for key, value in module_values.items():
            set_setting(_uid(), key, "notifications_enabled", value, db=db, commit=False)
        db.commit()
        ok = save_notify(_uid(), reply_value)
    except sqlite3.Error:
        _db_failed("Gagal menyimpan notifikasi Forum user_id=%s", _uid())
        return _to_section("notifikasi")
    if not ok:
        flash("Pilihan tidak dikenali. Pilih salah satu opsi yang tersedia.", "error")
        return _to_section("notifikasi")
    flash(msg_saved("Forum"), "success")
    return _to_section("notifikasi")


def _post_belajar():
    from ..elearning import routes as el
    values, errors, goal = el.read_settings_form(request.form)
    if errors:
        return {"values": values, "errors": errors}, 400
    try:
        el.save_settings(_uid(), values["speed"], goal)
    except sqlite3.Error:
        _db_failed("Gagal menyimpan pengaturan E-Learning user_id=%s", _uid())
        return _to_section("belajar")
    flash(msg_saved("E-Learning"), "success")
    return _to_section("belajar")


def _post_belanja():
    from ..ecommerce import routes as ec
    values, errors = ec.read_settings_form(request.form)
    if errors:
        return {"values": values, "errors": errors}, 400
    try:
        ec._save_ecommerce_settings(_uid(), values["address"], values["payment_method"])
    except sqlite3.Error:
        _db_failed("Gagal menyimpan pengaturan E-Commerce untuk user_id=%s", _uid())
        return _to_section("belanja")
    flash(msg_saved("E-Commerce"), "success")
    return _to_section("belanja")


def _post_konten():
    from ..portal import routes as pt
    categories = pt.get_categories(get_db())
    action = request.form.get("action", "save")
    if action not in ("save", "reset"):
        abort(400)
    # Slug yang tidak dikenal (formulir lama atau diubah manual) diabaikan; urutan mengikuti kategori.
    submitted = {s.strip().lower() for s in request.form.getlist("categories")}
    chosen = [] if action == "reset" else [c["slug"] for c in categories if c["slug"] in submitted]
    try:
        pt.save_preferred(_uid(), chosen)
    except sqlite3.Error:
        _db_failed("Gagal menyimpan preferensi Portal user_id=%s", _uid())
        return _to_section("konten")
    if chosen:
        names = ", ".join(c["name"] for c in categories if c["slug"] in chosen)
        flash(msg_saved("Portal", f"Beranda Portal kini mendahulukan: {names}."), "success")
    else:
        flash("Preferensi dihapus. Beranda Portal kembali diurutkan dari yang terbaru.", "success")
    return _to_section("konten")


HANDLERS = {"akun": _post_akun, "keamanan": _post_keamanan, "tampilan": _post_tampilan,
            "notifikasi": _post_notifikasi, "belajar": _post_belajar, "belanja": _post_belanja, "konten": _post_konten}


# --------------------------------------------------------------------------
# Rute
# --------------------------------------------------------------------------
def _render(section, status=200, **changes):
    ctx = CONTEXTS[section]()
    ctx.update(changes)
    meta = SECTION_BY_KEY[section]
    title = "Pengaturan" if request.endpoint == "main.settings_page" else "Pengaturan " + meta.label
    return render_template("main/settings_hub.html", page_title=title, section=section,
                           meta=meta, sections=SECTIONS, **ctx), status


@bp.route("/pengaturan")
def settings_page():
    """Pintu masuk Pengaturan (juga tautan roda gigi di bilah atas): bagian Tampilan, terbuka untuk Guest."""
    return _render(DEFAULT_SECTION)


@bp.route("/pengaturan/<section>", methods=["GET", "POST"])
def settings_section(section):
    meta = SECTION_BY_KEY.get(section)
    if meta is None:
        abort(404)
    if meta.member_only:
        denied = login_required(lambda: None)()    # Guest: pesan + arahkan ke masuk, lalu kembali ke halaman ini
        if denied is not None:
            return denied
    if request.method == "POST":
        if not csrf_valid():
            flash(MSG_CSRF, "error")
            return _to_section(section)
        result = HANDLERS[section]()
        if isinstance(result, tuple):
            changes, status = result
            return _render(section, status, **changes)
        return result
    return _render(section)
