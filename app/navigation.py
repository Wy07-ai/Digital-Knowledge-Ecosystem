"""Hierarki halaman DKE untuk navigasi 3 level (Blueprint 5.2).

Level 1  tombol "Kembali"  -> induk langsung halaman ini di hierarki (BUKAN riwayat browser)
Level 2  breadcrumb         -> seluruh rantai induk, setiap jenjang bisa diklik
Level 3  Top-Bar            -> daftar aplikasi dan tombol DKE (Beranda), lihat templates/_components

Hierarki dideklarasikan SATU KALI di tabel NAV di bawah. Template tidak perlu memanggil
breadcrumb() atau back_link() sendiri: base.html menampilkannya otomatis lewat variabel `nav`
(lihat inject_globals di app/__init__.py).

Cara menambah halaman baru (misalnya detail kelas E-Learning):

    node("elearning.course_detail", _course_title, parent="elearning.index")
    node("elearning.lesson", _lesson_title, parent="elearning.course_detail")

  * label        : teks tetap, atau fungsi(view_args) -> teks (untuk judul dari database)
  * parent       : endpoint induk. Halaman utama modul (<modul>.index) otomatis menjadi akar.
  * parent_args  : fungsi(view_args) -> dict nilai URL induk; hanya perlu bila induk
                   membutuhkan argumen yang tidak sama namanya dengan argumen halaman ini.

Endpoint yang tidak terdaftar tidak mendapat breadcrumb dan tombol Kembali (mis. login).
"""
import sqlite3
from dataclasses import dataclass
from typing import Callable, Optional, Union
from urllib.parse import urlsplit

from flask import current_app, request, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.routing import BuildError, RequestRedirect

from .db import get_db

MAX_DEPTH = 6  # pagar pengaman terhadap hierarki yang salah (siklus)


@dataclass(frozen=True)
class Node:
    label: Union[str, Callable]
    parent: Optional[str] = None
    parent_args: Optional[Callable] = None


NAV = {}


def node(endpoint, label, parent=None, parent_args=None):
    """Daftarkan satu halaman ke hierarki."""
    NAV[endpoint] = Node(label=label, parent=parent, parent_args=parent_args)


# --------------------------------------------------------------------------
# Label dinamis (judul dari database; tetap aman bila data tidak ada)
# --------------------------------------------------------------------------
def _course_title(args):
    row = get_db().execute(
        "SELECT title FROM courses WHERE id = ? AND moderation_status = 'visible'", (args["course_id"],)
    ).fetchone()
    return row["title"] if row else f"Kelas {args['course_id']}"


def _lesson_title(args):
    row = get_db().execute(
        "SELECT title FROM lessons WHERE course_id = ? AND order_no = ? AND moderation_status = 'visible'",
        (args["course_id"], args["order_no"]),
    ).fetchone()
    base = f"Materi {args['order_no']}"
    return f"{base}: {row['title']}" if row else base


def _article_title(args):
    row = get_db().execute(
        "SELECT title FROM articles WHERE slug = ? AND publication_status = 'approved' "
        "AND moderation_status = 'visible'", (args["slug"],)
    ).fetchone()
    return row["title"] if row else "Artikel"


def _path_title(args):
    row = get_db().execute("SELECT title FROM learning_paths WHERE slug = ?", (args["slug"],)).fetchone()
    return row["title"] if row else "Jalur"


def _tutorial_title(args):
    row = get_db().execute(
        "SELECT title FROM tutorials WHERE slug = ? AND publication_status = 'approved' "
        "AND moderation_status = 'visible'", (args["slug"],)
    ).fetchone()
    return row["title"] if row else "Tutorial"


def _own_tutorial_title(args):
    from flask import g

    user = g.get("user")
    if user is None:
        return "Tutorial"
    row = get_db().execute("SELECT title, creator_id FROM tutorials WHERE id = ?", (args["tutorial_id"],)).fetchone()
    if row and (user["role"] == "admin" or row["creator_id"] == user["id"]):
        return row["title"]
    return "Tutorial"


def _own_article_title(args):
    from flask import g

    user = g.get("user")
    if user is None:
        return "Artikel"
    row = get_db().execute("SELECT title, creator_id FROM articles WHERE id = ?", (args["article_id"],)).fetchone()
    if row and (user["role"] == "admin" or row["creator_id"] == user["id"]):
        return row["title"]
    return "Artikel"


def _product_name(args):
    row = get_db().execute(
        "SELECT name FROM products WHERE slug = ? AND is_active = 1 "
        "AND publication_status = 'approved' AND moderation_status = 'visible'", (args["slug"],)
    ).fetchone()
    return row["name"] if row else "Produk"


def _thread_title(args):
    row = get_db().execute(
        "SELECT title FROM threads WHERE id = ? AND moderation_status = 'visible'", (args["thread_id"],)
    ).fetchone()
    return row["title"] if row else "Topik"


def _post_thread_id(args):
    """Balasan -> thread induknya (untuk halaman ubah/hapus balasan)."""
    row = get_db().execute("SELECT thread_id FROM posts WHERE id = ?", (args["post_id"],)).fetchone()
    return {"thread_id": row["thread_id"]} if row else {"thread_id": 0}


def _content_title(args):
    """Judul konten terbit (publik) untuk breadcrumb halaman baca."""
    row = get_db().execute(
        "SELECT title FROM content_documents WHERE slug = ? AND publication_status = 'approved' "
        "AND moderation_status = 'visible'",
                           (args["slug"],)).fetchone()
    return row["title"] if row else "Konten"


def _own_content_title(args):
    """Judul konten untuk halaman sunting: hanya bila milik pengguna (atau admin); selain itu label umum,
    supaya halaman 404 tidak membocorkan judul draf orang lain lewat breadcrumb."""
    from flask import g  # impor lokal agar impor modul tetap ringan

    user = g.get("user")
    if user is None:
        return "Konten"
    row = get_db().execute("SELECT title, author_id FROM content_documents WHERE id = ?", (args["doc_id"],)).fetchone()
    if row and (user["role"] == "admin" or row["author_id"] == user["id"]):
        return row["title"]
    return "Konten"


def _member_name(args):
    row = get_db().execute("SELECT full_name FROM users WHERE id = ?", (args["user_id"],)).fetchone()
    return row["full_name"] if row else "Anggota"


def _settings_label(args):
    from .main.settings_hub import section_label  # impor tertunda: blueprint main mengimpor modul ini lewat app
    return section_label(args.get("section"))


# --------------------------------------------------------------------------
# Tabel hierarki
# --------------------------------------------------------------------------
# Beranda dan Pencarian: Beranda > Pencarian (Beranda bukan modul, jadi perlu node sendiri sebagai akar).
node("main.index", "Beranda")
node("main.search", "Pencarian", parent="main.index")
node("main.saved", "Tersimpan", parent="main.index")
node("main.paths", "Jalur Belajar", parent="main.index")
node("main.path_detail", _path_title, parent="main.paths")
node("main.settings_page", "Pengaturan", parent="main.index")
node("main.settings_section", lambda args: _settings_label(args), parent="main.settings_page")

# Halaman yang sudah ada. Profil dan Keamanan kini bagian Pengaturan (/pengaturan/akun dan /pengaturan/keamanan);
# rute lama infosys.profile dan infosys.security hanya mengalihkan, tetapi tetap didaftarkan agar tes cakupan lulus.
node("infosys.profile", "Profil & Pengaturan", parent="infosys.index")
node("infosys.activity", "Log Aktivitas", parent="infosys.index")
node("infosys.stats", "Statistik Semua Aplikasi", parent="infosys.index")
node("infosys.security", "Pengaturan Keamanan", parent="infosys.index")
node("infosys.admin", "Admin", parent="infosys.index")
node("infosys.admin_delete_thread", "Hapus Topik", parent="infosys.admin")
node("infosys.admin_delete_post", "Hapus Balasan", parent="infosys.admin")
node("infosys.admin_deactivate_user", "Nonaktifkan Akun", parent="infosys.admin")
node("infosys.admin_activate_user", "Aktifkan Akun", parent="infosys.admin")

# E-Commerce: E-Commerce > <nama produk>; E-Commerce > Keranjang > Checkout; E-Commerce > Pesanan Saya > <kode>
node("ecommerce.product", _product_name, parent="ecommerce.index")
node("ecommerce.cart", "Keranjang", parent="ecommerce.index")
node("ecommerce.checkout", "Pembayaran", parent="ecommerce.cart")
node("ecommerce.orders", "Pesanan Saya", parent="ecommerce.index")
node("ecommerce.library", "Pustaka Saya", parent="ecommerce.index")
node("ecommerce.order_detail", lambda args: args["order_code"], parent="ecommerce.orders")
node("ecommerce.settings", "Pengaturan", parent="ecommerce.index")
node("ecommerce.product_mine", "Kelola Produk", parent="ecommerce.index")
node("ecommerce.product_new", "Produk Baru", parent="ecommerce.product_mine")
node("ecommerce.product_edit", "Edit Produk", parent="ecommerce.product_mine")

# E-Learning: E-Learning > <judul kelas> > Materi N: <judul materi>
#             E-Learning > <judul kelas> > Kuis > Hasil Kuis
node("elearning.course_detail", _course_title, parent="elearning.index")
node("elearning.certificate_page", "Sertifikat", parent="elearning.course_detail")
node("elearning.lesson", _lesson_title, parent="elearning.course_detail")
node("elearning.quiz", "Kuis", parent="elearning.course_detail")
node("elearning.quiz_result", "Hasil Kuis", parent="elearning.quiz")
node("elearning.quiz_manage_list", "Kelola Kuis", parent="elearning.creator_courses")
node("elearning.quiz_manage_edit", "Edit Kuis", parent="elearning.creator_courses")
node("elearning.quiz_manage_question", "Pertanyaan Kuis", parent="elearning.creator_courses")
node("elearning.my_courses", "Kelas Saya", parent="elearning.index")
node("elearning.settings", "Pengaturan", parent="elearning.index")
node("elearning.creator_courses", "Kelola Kelas", parent="elearning.index")
node("elearning.creator_new_course", "Buat Kelas", parent="elearning.creator_courses")
node("elearning.creator_edit_course", "Edit Kelas", parent="elearning.creator_courses")

# E-Tutorial: E-Tutorial > <judul tutorial> (satu halaman per langkah; indikator Step ada di halaman)
node("etutorial.tutorial", _tutorial_title, parent="etutorial.index")
node("etutorial.saved", "Tersimpan", parent="etutorial.index")
node("etutorial.settings", "Pengaturan", parent="etutorial.index")
node("etutorial.creator_tutorials", "Kelola Tutorial", parent="etutorial.index")
node("etutorial.creator_new_tutorial", "Tutorial Baru", parent="etutorial.creator_tutorials")
node("etutorial.creator_edit_tutorial", _own_tutorial_title, parent="etutorial.creator_tutorials")
node("etutorial.creator_new_step", "Tambah Langkah", parent="etutorial.creator_edit_tutorial")
node("etutorial.creator_edit_step", "Edit Langkah", parent="etutorial.creator_edit_tutorial")
node("etutorial.creator_move_step", "Urutkan Langkah", parent="etutorial.creator_edit_tutorial")

# Portal: Portal > <judul artikel>; Portal > Pengaturan
node("portal.article", _article_title, parent="portal.index")
node("portal.settings", "Pengaturan", parent="portal.index")
node("portal.creator_articles", "Kelola Artikel", parent="portal.index")
node("portal.creator_new_article", "Artikel Baru", parent="portal.creator_articles")
node("portal.creator_edit_article", _own_article_title, parent="portal.creator_articles")

# Forum: Forum > <judul thread>; Forum > <judul thread> > Ubah/Hapus Balasan; Forum > Buat Thread, dst.
node("forum.thread", _thread_title, parent="forum.index")
node("forum.new_thread", "Buat Topik", parent="forum.index")
node("forum.edit_thread", "Ubah Topik", parent="forum.thread")
node("forum.delete_thread", "Hapus Topik", parent="forum.thread")
node("forum.edit_post", "Ubah Balasan", parent="forum.thread", parent_args=_post_thread_id)
node("forum.delete_post", "Hapus Balasan", parent="forum.thread", parent_args=_post_thread_id)
node("forum.my_threads", "Topik Saya", parent="forum.index")
node("forum.settings", "Pengaturan", parent="forum.index")
node("forum.profile", _member_name, parent="forum.index")


# Editor Konten (/konten): Konten > <judul>; Akun Saya > Konten Saya > Konten Baru / <judul> > Pratinjau / Hapus
node("editor.index", "Konten", parent="main.index")
node("editor.view", _content_title, parent="editor.index")
node("editor.mine", "Konten Saya", parent="infosys.index")
node("editor.new", "Konten Baru", parent="editor.mine")
node("editor.edit", _own_content_title, parent="editor.mine")
node("editor.preview", "Pratinjau", parent="editor.edit")
node("editor.delete", "Hapus Konten", parent="editor.edit")


# Contoh halaman bersarang 3 jenjang (halaman uji /dev/ui-test, hanya bila UI_TEST_PAGE aktif):
#   E-Learning > <judul kelas> > Materi N: <judul materi>
node("main.nav_demo_course", _course_title, parent="elearning.index")
node("main.nav_demo_lesson", _lesson_title, parent="main.nav_demo_course")


# --------------------------------------------------------------------------
# Penyelesaian hierarki
# --------------------------------------------------------------------------
def _node_for(endpoint):
    """Node terdaftar, atau akar modul otomatis untuk <modul>.index."""
    found = NAV.get(endpoint)
    if found is not None:
        return found
    from . import MODULE_BY_KEY  # impor tertunda: app/__init__.py mengimpor modul ini

    blueprint, _, view = endpoint.partition(".")
    if view == "index" and blueprint in MODULE_BY_KEY:
        return Node(label=MODULE_BY_KEY[blueprint]["name"])
    return None


def _label_of(found, args, endpoint):
    try:
        text = found.label(args) if callable(found.label) else found.label
    except (sqlite3.Error, KeyError, TypeError):
        current_app.logger.warning("Label navigasi gagal untuk %s", endpoint, exc_info=True)
        text = None
    return text or "Halaman"


def _url_of(endpoint, args):
    """URL endpoint dengan hanya argumen yang memang dipakai rutenya; None bila tak bisa dibuat."""
    wanted = set()
    for rule in current_app.url_map.iter_rules(endpoint):
        wanted |= rule.arguments
    try:
        return url_for(endpoint, **{k: v for k, v in args.items() if k in wanted})
    except BuildError:
        return None


def trail_for(endpoint, view_args=None):
    """Rantai halaman dari akar ke halaman ini: [(label, url, endpoint), ...]. Kosong bila tak terdaftar."""
    chain, args, seen = [], dict(view_args or {}), set()
    while endpoint and endpoint not in seen and len(chain) < MAX_DEPTH:
        found = _node_for(endpoint)
        if found is None:
            return [] if not chain else list(reversed(chain))
        seen.add(endpoint)
        chain.append((_label_of(found, args, endpoint), _url_of(endpoint, args), endpoint))
        args = found.parent_args(args) if found.parent_args else args
        endpoint = found.parent
    return list(reversed(chain))


def build_nav():
    """Konteks navigasi halaman saat ini, atau None bila halaman ini tidak punya hierarki.

    Hasil: {"trail": [(label, url), ...], "back": {"url", "label"} atau None}
    Segmen terakhir trail (halaman aktif) tidak punya url. Tombol Kembali hanya ada
    untuk halaman turunan (trail >= 2) dan menuju induk langsung di hierarki.
    """
    if not request.endpoint:
        return None
    chain = trail_for(request.endpoint, request.view_args)
    if not chain:
        return None
    trail = [(label, url) for label, url, _ep in chain[:-1]] + [(chain[-1][0], None)]
    back = None
    if len(chain) >= 2 and chain[-2][1]:
        back = {"url": chain[-2][1], "label": chain[-2][0]}
    return {"trail": trail, "back": back}


def describe_path(path):
    """Cocokkan jalur tersimpan (mis. user_settings.last_path) ke halaman nyata.

    Mengembalikan (endpoint, [label, ...]) atau None bila jalur tidak lagi menuju rute yang ada.
    Dipakai tombol "Lanjutkan" di Beranda.
    """
    path = (path or "").split("?", 1)[0].split("#", 1)[0]
    adapter = current_app.create_url_adapter(request)
    try:
        try:
            endpoint, args = adapter.match(path, method="GET")
        except RequestRedirect as redirect:  # mis. /forum -> /forum/ (garis miring penutup)
            endpoint, args = adapter.match(urlsplit(redirect.new_url).path, method="GET")
    except HTTPException:
        return None
    chain = trail_for(endpoint, args)
    return endpoint, [label for label, _url, _ep in chain]
