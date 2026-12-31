"""Admin minimal (UC-AD-01 kelola konten, UC-AD-02 moderasi; prioritas C, Blueprint 6.5).

Satu halaman: GET /infosys/admin?tab=thread|balasan|akun&halaman=N
Ringkasan di atas daftar menampilkan angka seluruh platform (pengguna, konten, pesanan, kuis).

  * Thread  : daftar + hapus (halaman konfirmasi, lalu POST ber-CSRF). Balasan thread ikut terhapus (ON DELETE CASCADE).
  * Balasan : daftar + hapus. Anak balasan dinaikkan ke induk balasan itu; bila yang dihapus adalah solusi,
              thread kembali berstatus belum terjawab (aturan sama dengan hapus balasan oleh penulisnya).
  * Akun    : nonaktifkan / aktifkan (users.is_active). Semua akun aktif otomatis dapat memakai Editor Konten.

Aturan:
  * Semua rute memakai @admin_required: Guest -> login, Member biasa -> 403. Pemeriksaan di server.
  * Setiap POST memeriksa CSRF; SQL memakai parameter (?); satu aksi = satu transaksi.
  * Setiap aksi dicatat di activity_logs (user_id = admin yang bertindak, module_key = 'infosys',
    action = admin_delete_thread | admin_delete_reply | admin_deactivate_user | admin_activate_user).
  * Admin tidak bisa menonaktifkan dirinya sendiri maupun admin lain (tidak ada jalur kunci-keluar).
  * Forum tetap menolak admin mengubah/menghapus balasan orang lain; moderasi hanya lewat halaman ini,
    supaya setiap tindakan moderasi pasti tercatat.
"""
import sqlite3

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..editor.access import access_role
from ..editor.sanitizer import ContentTooLarge, to_text
from ..messages import MSG_CHANGE_FAILED, MSG_CONTENT_PREVIEW_LIMIT
from ..utils import MSG_CSRF, admin_required, csrf_valid, log_activity, notify, now_iso
from . import bp, panel
from .routes import MODULE, _pagination_ctx

ADMIN_PER_PAGE = 10
TABS = (("thread", "Topik"), ("balasan", "Balasan"), ("akun", "Akun"))
MODERATION_TYPES = (
    ("all", "Semua jenis"),
    ("product", "Produk"),
    ("course", "Kelas"),
    ("lesson", "Materi"),
    ("tutorial", "Tutorial"),
    ("article", "Artikel"),
    ("thread", "Topik Forum"),
    ("reply", "Balasan Forum"),
    ("document", "Dokumen"),
)
MODERATION_STATUSES = (
    ("all", "Semua status"),
    ("visible", "Tampil"),
    ("hidden", "Disembunyikan"),
    ("deleted", "Dihapus (soft delete)"),
)
MODERATION_STATUS_LABELS = dict(MODERATION_STATUSES[1:])
MODERATION_TYPE_LABELS = dict(MODERATION_TYPES[1:])

_MODERATION_UNION = """
    SELECT p.id, p.name AS title, 'product' AS kind, 'ecommerce' AS module_key,
           p.creator_id AS owner_id, u.full_name AS owner_name, p.moderation_status, p.moderation_reason,
           p.created_at, NULL AS parent_id
      FROM products p LEFT JOIN users u ON u.id = p.creator_id
    UNION ALL
    SELECT c.id, c.title, 'course', 'elearning', c.creator_id, u.full_name,
           c.moderation_status, c.moderation_reason, c.created_at, NULL
      FROM courses c LEFT JOIN users u ON u.id = c.creator_id
    UNION ALL
    SELECT l.id, l.title, 'lesson', 'elearning', c.creator_id, u.full_name,
           l.moderation_status, l.moderation_reason, c.created_at, l.course_id
      FROM lessons l JOIN courses c ON c.id = l.course_id
      LEFT JOIN users u ON u.id = c.creator_id
    UNION ALL
    SELECT t.id, t.title, 'tutorial', 'etutorial', t.creator_id, u.full_name,
           t.moderation_status, t.moderation_reason, t.created_at, NULL
      FROM tutorials t LEFT JOIN users u ON u.id = t.creator_id
    UNION ALL
    SELECT a.id, a.title, 'article', 'portal', COALESCE(a.creator_id, a.author_id), u.full_name,
           a.moderation_status, a.moderation_reason, a.published_at, NULL
      FROM articles a LEFT JOIN users u ON u.id = COALESCE(a.creator_id, a.author_id)
    UNION ALL
    SELECT t.id, t.title, 'thread', 'forum', t.user_id, u.full_name,
           t.moderation_status, t.moderation_reason, t.created_at, NULL
      FROM threads t LEFT JOIN users u ON u.id = t.user_id
    UNION ALL
    SELECT p.id, substr(replace(p.body, char(10), ' '), 1, 120), 'reply', 'forum', p.user_id, u.full_name,
           p.moderation_status, p.moderation_reason, p.created_at, p.thread_id
      FROM posts p LEFT JOIN users u ON u.id = p.user_id
    UNION ALL
    SELECT d.id, d.title, 'document', d.module_key, d.author_id, u.full_name,
           d.moderation_status, d.moderation_reason, d.updated_at, NULL
      FROM content_documents d LEFT JOIN users u ON u.id = d.author_id
"""

_MODERATION_ITEM_QUERIES = {
    "product": "SELECT p.id, p.name AS title, p.creator_id AS owner_id, u.full_name AS owner_name, "
               "'ecommerce' AS module_key, NULL AS parent_id, p.moderation_status, p.moderation_reason "
               "FROM products p LEFT JOIN users u ON u.id = p.creator_id WHERE p.id = ?",
    "course": "SELECT c.id, c.title, c.creator_id AS owner_id, u.full_name AS owner_name, "
              "'elearning' AS module_key, NULL AS parent_id, c.moderation_status, c.moderation_reason "
              "FROM courses c LEFT JOIN users u ON u.id = c.creator_id WHERE c.id = ?",
    "lesson": "SELECT l.id, l.title, c.creator_id AS owner_id, u.full_name AS owner_name, "
              "'elearning' AS module_key, l.course_id AS parent_id, l.moderation_status, l.moderation_reason "
              "FROM lessons l JOIN courses c ON c.id = l.course_id "
              "LEFT JOIN users u ON u.id = c.creator_id WHERE l.id = ?",
    "tutorial": "SELECT t.id, t.title, t.creator_id AS owner_id, u.full_name AS owner_name, "
                "'etutorial' AS module_key, NULL AS parent_id, t.moderation_status, t.moderation_reason "
                "FROM tutorials t LEFT JOIN users u ON u.id = t.creator_id WHERE t.id = ?",
    "article": "SELECT a.id, a.title, COALESCE(a.creator_id, a.author_id) AS owner_id, u.full_name AS owner_name, "
               "'portal' AS module_key, NULL AS parent_id, a.moderation_status, a.moderation_reason "
               "FROM articles a LEFT JOIN users u ON u.id = COALESCE(a.creator_id, a.author_id) WHERE a.id = ?",
    "thread": "SELECT t.id, t.title, t.user_id AS owner_id, u.full_name AS owner_name, "
              "'forum' AS module_key, NULL AS parent_id, t.moderation_status, t.moderation_reason "
              "FROM threads t LEFT JOIN users u ON u.id = t.user_id WHERE t.id = ?",
    "reply": "SELECT p.id, substr(replace(p.body, char(10), ' '), 1, 120) AS title, "
             "p.user_id AS owner_id, u.full_name AS owner_name, 'forum' AS module_key, "
             "p.thread_id AS parent_id, p.moderation_status, p.moderation_reason "
             "FROM posts p LEFT JOIN users u ON u.id = p.user_id WHERE p.id = ?",
    "document": "SELECT d.id, d.title, d.author_id AS owner_id, u.full_name AS owner_name, "
                "d.module_key, NULL AS parent_id, d.moderation_status, d.moderation_reason "
                "FROM content_documents d LEFT JOIN users u ON u.id = d.author_id WHERE d.id = ?",
}

_MODERATION_TABLES = {
    "product": "products",
    "course": "courses",
    "lesson": "lessons",
    "tutorial": "tutorials",
    "article": "articles",
    "thread": "threads",
    "reply": "posts",
    "document": "content_documents",
}


def _short(text, limit=80):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _body_excerpt(text, limit):
    try:
        return _short(to_text(text), limit)
    except ContentTooLarge:
        current_app.logger.warning("Isi Forum terlalu besar untuk cuplikan moderasi")
        return MSG_CONTENT_PREVIEW_LIMIT


def _csrf_ok():
    if csrf_valid():
        return True
    flash(MSG_CSRF, "error")
    return False


def _admin_url(tab="thread"):
    return url_for("infosys.admin", tab=tab if tab != "thread" else None)


def _confirm(*, title, lead, subject, notes, action_url, confirm_label, cancel_url, danger=True):
    return render_template(
        "infosys/admin_confirm.html", tab="admin", page_title=title, title=title, lead=lead,
        subject=subject, notes=notes, action_url=action_url, confirm_label=confirm_label,
        cancel_url=cancel_url, danger=danger)


# --------------------------------------------------------------------------
# Daftar (UC-AD-01)
# --------------------------------------------------------------------------
_CONTENT_COUNTS = (
    ("Artikel", "SELECT COUNT(*) FROM articles WHERE moderation_status = 'visible'"),
    ("Kelas", "SELECT COUNT(*) FROM courses WHERE moderation_status = 'visible'"),
    ("Produk", "SELECT COUNT(*) FROM products WHERE moderation_status = 'visible'"),
    ("Tutorial", "SELECT COUNT(*) FROM tutorials WHERE moderation_status = 'visible'"),
    ("Topik", "SELECT COUNT(*) FROM threads WHERE moderation_status = 'visible'"),
)
_CONTENT_COLORS = ("#4F46E5", "#0D9488", "#F59E0B", "#7C3AED", "#047857")


def _count(db, sql):
    return db.execute(sql).fetchone()[0]


def platform_overview(db):
    """Angka seluruh platform untuk halaman admin. Bukan data satu akun."""
    content = [(label, _count(db, sql)) for label, sql in _CONTENT_COUNTS]
    by_status = {row["status"]: row["n"] for row in db.execute(
        "SELECT status, COUNT(*) AS n FROM orders GROUP BY status")}
    stats = {
        "users": _count(db, "SELECT COUNT(*) FROM users"),
        "active_users": _count(db, "SELECT COUNT(*) FROM users WHERE is_active = 1"),
        "content": sum(n for _label, n in content),
        "orders": _count(db, "SELECT COUNT(*) FROM orders"),
        "quizzes": _count(db, "SELECT COUNT(*) FROM quizzes WHERE deleted_at IS NULL"),
    }
    charts = {
        "content": panel._chart_series(
            "content", [label for label, _n in content], [n for _label, n in content], _CONTENT_COLORS),
        "orders": panel._chart_series(
            "orders", [label for _key, label, _color in panel._ORDER_SERIES],
            [by_status.get(key, 0) for key, _label, _color in panel._ORDER_SERIES],
            [color for _key, _label, color in panel._ORDER_SERIES], "pesanan"),
    }
    return stats, charts


_QUERIES = {
    "thread": (
        "SELECT COUNT(*) FROM threads",
        "SELECT t.id, t.title, t.created_at, u.full_name AS author_name, c.name AS category_name, "
        "(SELECT COUNT(*) FROM posts p WHERE p.thread_id = t.id) AS reply_count "
        "FROM threads t JOIN users u ON u.id = t.user_id LEFT JOIN categories c ON c.id = t.category_id "
        "ORDER BY datetime(t.created_at) DESC, t.id DESC LIMIT ? OFFSET ?"),
    "balasan": (
        "SELECT COUNT(*) FROM posts",
        "SELECT p.id, p.body, p.created_at, p.thread_id, t.title AS thread_title, u.full_name AS author_name "
        "FROM posts p JOIN threads t ON t.id = p.thread_id JOIN users u ON u.id = p.user_id "
        "ORDER BY datetime(p.created_at) DESC, p.id DESC LIMIT ? OFFSET ?"),
    "akun": (
        "SELECT COUNT(*) FROM users",
        "SELECT id, full_name, email, role, is_active, created_at, last_login_at FROM users "
        "ORDER BY id LIMIT ? OFFSET ?"),
}


@bp.route("/admin")
@admin_required
def admin():
    tab = (request.args.get("tab") or "thread").strip().lower()
    if tab not in _QUERIES:
        tab = "thread"
    db = get_db()
    count_sql, list_sql = _QUERIES[tab]
    total = db.execute(count_sql).fetchone()[0]
    info = panel.paginate(total, panel.parse_page(request.args.get("halaman")), ADMIN_PER_PAGE)
    rows = [dict(r) for r in db.execute(list_sql, (info["per_page"], info["offset"])).fetchall()] if total else []
    for r in rows:
        if "body" in r:
            r["excerpt"] = _body_excerpt(r["body"], 100)
        if tab == "akun":
            r["effective_role"] = (
                "Nonaktif" if not r["is_active"] and r["role"] != "admin"
                else {"admin": "Admin", "creator": "Kreator", "member": "Member"}[access_role(r)]
            )
    overview, charts = platform_overview(db)
    return render_template(
        "infosys/admin.html", tab="admin", page_title="Admin", admin_tab=tab, admin_tabs=TABS, rows=rows,
        pager=_pagination_ctx("infosys.admin", info, tab=tab if tab != "thread" else None),
        noun={"thread": "topik", "balasan": "balasan", "akun": "akun"}[tab],
        overview=overview, charts=charts)


@bp.route("/admin/konten")
@admin_required
def admin_moderation():
    db = get_db()
    kind = (request.args.get("jenis") or "all").strip().lower()
    status = (request.args.get("status") or "all").strip().lower()
    if kind not in {"all", *MODERATION_TYPE_LABELS}:
        kind = "all"
    if status not in {"all", *MODERATION_STATUS_LABELS}:
        status = "all"
    clauses, params = [], []
    if kind != "all":
        clauses.append("kind = ?")
        params.append(kind)
    if status != "all":
        clauses.append("moderation_status = ?")
        params.append(status)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = db.execute(f"SELECT COUNT(*) FROM ({_MODERATION_UNION}) AS moderated{where}", params).fetchone()[0]
    info = panel.paginate(total, panel.parse_page(request.args.get("halaman")), 20)
    rows = db.execute(
        f"SELECT * FROM ({_MODERATION_UNION}) AS moderated{where} "
        "ORDER BY datetime(created_at) DESC, kind, id DESC LIMIT ? OFFSET ?",
        (*params, info["per_page"], info["offset"]),
    ).fetchall() if total else []
    return render_template(
        "infosys/moderation.html", tab="admin", page_title="Moderasi Konten",
        rows=rows, kind=kind, status=status, moderation_types=MODERATION_TYPES,
        moderation_statuses=MODERATION_STATUSES, type_labels=MODERATION_TYPE_LABELS,
        status_labels=MODERATION_STATUS_LABELS,
        pager=_pagination_ctx(
            "infosys.admin_moderation", info,
            jenis=kind if kind != "all" else None, status=status if status != "all" else None,
        ),
    )


def _moderation_item(db, kind, content_id):
    row = db.execute(_MODERATION_ITEM_QUERIES[kind], (content_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def _moderation_owner_link(kind, item):
    if kind == "product":
        return url_for("ecommerce.product_edit", product_id=item["id"])
    if kind == "course":
        return url_for("elearning.creator_edit_course", course_id=item["id"])
    if kind == "lesson":
        return url_for("elearning.creator_edit_course", course_id=item["parent_id"])
    if kind == "tutorial":
        return url_for("etutorial.creator_edit_tutorial", tutorial_id=item["id"])
    if kind == "article":
        return url_for("portal.creator_edit_article", article_id=item["id"])
    if kind in ("thread", "reply"):
        link = url_for("forum.thread", thread_id=item["id"] if kind == "thread" else item["parent_id"])
        return link + (f"#balasan-{item['id']}" if kind == "reply" else "")
    return url_for("editor.edit", doc_id=item["id"])


@bp.route("/admin/konten/<content_type>/<int:content_id>/<action>", methods=["GET", "POST"])
@admin_required
def moderate_content(content_type, content_id, action):
    if content_type not in _MODERATION_TABLES or action not in ("hide", "restore", "delete"):
        abort(404)
    db = get_db()
    item = _moderation_item(db, content_type, content_id)
    back = url_for("infosys.admin_moderation")
    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for(
                "infosys.moderate_content", content_type=content_type, content_id=content_id, action=action))
        reason = " ".join((request.form.get("reason") or "").split())
        if action in ("hide", "delete") and not reason:
            flash("Alasan belum diisi. Tulis alasan untuk menyembunyikan atau menghapus konten.", "error")
            return redirect(url_for(
                "infosys.moderate_content", content_type=content_type, content_id=content_id, action=action))
        if len(reason) > 500:
            flash("Alasan maksimal 500 karakter.", "error")
            return redirect(url_for(
                "infosys.moderate_content", content_type=content_type, content_id=content_id, action=action))
        if action == "delete" and request.form.get("confirm_delete") != "1":
            flash("Konfirmasi penghapusan wajib dicentang.", "error")
            return redirect(url_for(
                "infosys.moderate_content", content_type=content_type, content_id=content_id, action=action))
        expected = "visible" if action == "hide" else "hidden" if action == "restore" else item["moderation_status"]
        allowed = (
            (action == "hide" and item["moderation_status"] == "visible")
            or (action == "restore" and item["moderation_status"] == "hidden")
            or (action == "delete" and item["moderation_status"] in ("visible", "hidden"))
        )
        if not allowed:
            flash("Status konten sudah berubah atau aksi tidak tersedia.", "error")
            return redirect(back)
        next_status = {"hide": "hidden", "restore": "visible", "delete": "deleted"}[action]
        next_reason = reason if action in ("hide", "delete") else None
        try:
            changed = db.execute(
                f"UPDATE {_MODERATION_TABLES[content_type]} "
                "SET moderation_status = ?, moderation_reason = ? "
                "WHERE id = ? AND moderation_status = ?",
                (next_status, next_reason, content_id, expected),
            )
            if changed.rowcount != 1:
                db.rollback()
                flash("Status konten baru saja berubah. Muat ulang daftar dan coba lagi.", "error")
                return redirect(back)
            action_label = {
                "hide": "admin_hide_content",
                "restore": "admin_restore_content",
                "delete": "admin_soft_delete_content",
            }[action]
            verb = {"hide": "disembunyikan", "restore": "ditampilkan kembali", "delete": "dihapus (soft delete)"}[action]
            detail = f"{content_type} #{content_id} \"{_short(item['title'], 120)}\" {verb}"
            if reason:
                detail += f"; alasan: {reason}"
            log_activity(item["module_key"], action_label, detail, commit=False)
            if item["owner_id"] is not None:
                title = {
                    "hide": "Konten disembunyikan admin",
                    "restore": "Konten ditampilkan kembali",
                    "delete": "Konten dihapus admin",
                }[action]
                message = f"{item['title']}."
                if reason:
                    message += f" Alasan: {reason}"
                notify(
                    item["owner_id"], title, message,
                    link=_moderation_owner_link(content_type, item), module=item["module_key"], commit=False,
                )
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception(
                "Admin gagal memoderasi konten jenis=%s id=%s aksi=%s", content_type, content_id, action)
            flash(MSG_CHANGE_FAILED, "error")
            return redirect(back)
        flash(f"Konten berhasil {verb}.", "success")
        return redirect(back)

    action_labels = {"hide": "Sembunyikan", "restore": "Tampilkan kembali", "delete": "Hapus"}
    return render_template(
        "infosys/moderation_action.html", tab="admin", page_title=action_labels[action],
        item=item, content_type=content_type, type_label=MODERATION_TYPE_LABELS[content_type],
        action=action, action_label=action_labels[action], cancel_url=back,
    )


# --------------------------------------------------------------------------
# Hapus thread (UC-AD-02)
# --------------------------------------------------------------------------
def _thread_or_404(db, thread_id):
    row = db.execute(
        "SELECT t.id, t.title, u.full_name AS author_name, "
        "(SELECT COUNT(*) FROM posts p WHERE p.thread_id = t.id) AS reply_count "
        "FROM threads t JOIN users u ON u.id = t.user_id WHERE t.id = ?", (thread_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@bp.route("/admin/thread/<int:thread_id>/hapus", methods=["GET", "POST"])
@admin_required
def admin_delete_thread(thread_id):
    _thread_or_404(get_db(), thread_id)
    return redirect(url_for(
        "infosys.moderate_content", content_type="thread", content_id=thread_id, action="delete"))


# --------------------------------------------------------------------------
# Hapus balasan (UC-AD-02)
# --------------------------------------------------------------------------
def _post_or_404(db, post_id):
    row = db.execute(
        "SELECT p.id, p.thread_id, p.parent_post_id, p.body, t.title AS thread_title, t.accepted_post_id, "
        "u.full_name AS author_name FROM posts p JOIN threads t ON t.id = p.thread_id "
        "JOIN users u ON u.id = p.user_id WHERE p.id = ?", (post_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@bp.route("/admin/balasan/<int:post_id>/hapus", methods=["GET", "POST"])
@admin_required
def admin_delete_post(post_id):
    _post_or_404(get_db(), post_id)
    return redirect(url_for(
        "infosys.moderate_content", content_type="reply", content_id=post_id, action="delete"))


# --------------------------------------------------------------------------
# Nonaktifkan / aktifkan akun (UC-AD-02)
# --------------------------------------------------------------------------
def _set_user_status(user_id, make_active):
    db = get_db()
    user = db.execute("SELECT id, full_name, email, role, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        abort(404)
    back = _admin_url("akun")
    endpoint = "infosys.admin_activate_user" if make_active else "infosys.admin_deactivate_user"
    verb = "aktifkan" if make_active else "nonaktifkan"

    # Penjaga: tak ada jalur kunci-keluar. Dicek di GET maupun POST.
    if not make_active and user["id"] == g.user["id"]:
        flash("Anda tidak bisa menonaktifkan akun Anda sendiri.", "error")
        return redirect(back)
    if not make_active and user["role"] == "admin":
        flash("Akun admin tidak bisa dinonaktifkan lewat halaman ini.", "error")
        return redirect(back)
    if bool(user["is_active"]) == make_active:
        flash(f"Akun {user['full_name']} sudah {'aktif' if make_active else 'nonaktif'}.", "info")
        return redirect(back)

    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for(endpoint, user_id=user_id))
        try:
            db.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if make_active else 0, user_id))
            log_activity(MODULE, "admin_activate_user" if make_active else "admin_deactivate_user",
                         f"Akun #{user_id} {user['full_name']} ({user['email']})", commit=False)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Admin gagal mengubah status akun id=%s", user_id)
            flash(MSG_CHANGE_FAILED, "error")
            return redirect(back)
        flash(f"Akun {user['full_name']} di{verb}.", "success")
        return redirect(back)

    if make_active:
        notes = ["Pengguna bisa masuk lagi dengan kata sandinya."]
    else:
        notes = ["Pengguna tidak bisa masuk, dan sesi yang sedang berjalan langsung berakhir.",
                 "Topik dan balasannya tetap ada. Akun bisa diaktifkan kembali kapan saja."]
    return _confirm(
        title=f"{verb.capitalize()} akun ini?", lead="Akun:", subject=f"{user['full_name']} ({user['email']})",
        notes=notes, action_url=url_for(endpoint, user_id=user_id),
        confirm_label=f"Ya, {verb} akun", cancel_url=back, danger=not make_active)


@bp.route("/admin/akun/<int:user_id>/nonaktifkan", methods=["GET", "POST"])
@admin_required
def admin_deactivate_user(user_id):
    return _set_user_status(user_id, make_active=False)


@bp.route("/admin/akun/<int:user_id>/aktifkan", methods=["GET", "POST"])
@admin_required
def admin_activate_user(user_id):
    return _set_user_status(user_id, make_active=True)
