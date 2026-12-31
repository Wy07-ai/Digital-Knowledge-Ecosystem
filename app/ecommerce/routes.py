"""Katalog produk dan keranjang E-Commerce."""
import secrets
import sqlite3
from datetime import datetime

from flask import (Response, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                    send_file, url_for)

from ..db import get_db
from ..editor import media
from ..editor.access import editor_required
from ..editor.media import UploadError
from ..module_settings import MSG_SAVE_FAILED, get_setting, set_setting
from ..pagination import build_pager
from ..messages import (
    MSG_ADDED_TO_CART,
    MSG_CART_COURSE_OWNED,
    MSG_CART_EMPTY,
    MSG_CART_ITEM_MISSING,
    MSG_COURSE_OWNED,
    MSG_OUT_OF_STOCK,
    MSG_PRICE_RANGE,
    MSG_STOCK_LIMIT,
    MSG_STOCK_QTY,
    MSG_STOCK_SHORT,
)
from ..utils import (MSG_CSRF, admin_required, csrf_valid, login_required, log_activity, now_iso,
                     notify, safe_next, slugify)
from . import bp, files
from .invoice import build_invoice_pdf, invoice_lines

MAX_CART_QTY = 99
DEFAULT_STOCK = 10
MAX_STOCK = 1_000_000
PRODUCT_TYPES = (
    ("course", "Kursus digital"),
    ("ebook", "E-Book"),
    ("template", "Template & aset"),
)
SORT_OPTIONS = {
    "newest": ("Terbaru", "p.created_at DESC, p.id DESC"),
    "price_asc": ("Harga terendah", "p.price ASC, p.name COLLATE NOCASE ASC"),
    "price_desc": ("Harga tertinggi", "p.price DESC, p.name COLLATE NOCASE ASC"),
    "name": ("Nama A-Z", "p.name COLLATE NOCASE ASC"),
}
PAYMENT_METHODS = (
    ("transfer", "Transfer bank (simulasi)"),
    ("e-wallet", "E-Wallet (simulasi)"),
    ("kartu", "Kartu (simulasi)"),
)
ORDER_STATUS_LABELS = {
    "pending": "Menunggu",
    "paid": "Lunas",
    "completed": "Selesai",
    "cancelled": "Dibatalkan",
}
ORDER_NEXT_STATUS = {"pending": "paid", "paid": "completed"}
FULFILLED_STATUSES = ("paid", "completed")
_STATUS_LOCKED = "Tahap pesanan ini tidak bisa diubah. Muat ulang halaman, lalu coba lagi."
SETTINGS_KEYS = {
    "address": "shipping_address",
    "payment": "preferred_payment_method",
}
MAX_ADDRESS_LENGTH = 1000
MAX_PRODUCT_PRICE = 1_000_000_000
MAX_PRODUCT_IMAGES = 8
LIST_PER_PAGE = 9


@bp.app_template_filter("rupiah")
def rupiah(value):
    """Format angka integer sebagai harga Rupiah, mis. Rp 150.000."""
    return f"Rp {int(value):,}".replace(",", ".")


@bp.app_context_processor
def ecommerce_template_context():
    count = 0
    if g.get("user") is not None and request.blueprint == "ecommerce":
        row = get_db().execute(
            "SELECT COALESCE(SUM(qty), 0) FROM cart_items WHERE user_id = ?",
            (g.user["id"],),
        ).fetchone()
        count = row[0]
    return {"cart_item_count": count}


def _price_value(raw):
    if not raw:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if 0 <= value <= 1_000_000_000_000 else None


def _short_stock_names(items):
    return [item["name"] for item in items if item["qty"] > item["stock"]]


def _product(product_id):
    return get_db().execute(
        "SELECT p.id, p.name, p.slug, p.is_active, p.publication_status, p.moderation_status, "
        "p.product_type, p.course_id, p.stock, "
        "CASE WHEN p.product_type != 'course' OR p.course_id IS NULL OR EXISTS "
        "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.is_published = 1 "
        "AND c.publication_status = 'approved' AND c.moderation_status = 'visible') "
        "THEN 1 ELSE 0 END AS course_available "
        "FROM products p WHERE p.id = ?",
        (product_id,),
    ).fetchone()


def _owned_course_product_ids(db, user_id):
    """Id produk bertipe course yang kursusnya sudah dimiliki pengguna.

    Enrollment dari sumber apa pun (order maupun gratis) dihitung sebagai dimiliki.
    """
    if user_id is None:
        return set()
    rows = db.execute(
        "SELECT p.id FROM products p "
        "JOIN enrollments e ON e.course_id = p.course_id AND e.user_id = ? "
        "WHERE p.product_type = 'course' AND p.course_id IS NOT NULL",
        (user_id,),
    ).fetchall()
    return {row["id"] for row in rows}


def _owned_course_names(items, owned_ids):
    return [item["name"] for item in items if item["product_id"] in owned_ids]


def _cart_totals(user_id):
    row = get_db().execute(
        "SELECT COALESCE(SUM(ci.qty * p.price), 0) AS subtotal, "
        "COALESCE(SUM(ci.qty), 0) AS item_count "
        "FROM cart_items ci JOIN products p ON p.id = ci.product_id "
        "WHERE ci.user_id = ?",
        (user_id,),
    ).fetchone()
    return row["subtotal"], row["item_count"]


def _ecommerce_settings(user_id):
    return {
        "address": get_setting(user_id, "ecommerce", SETTINGS_KEYS["address"], ""),
        "payment_method": get_setting(user_id, "ecommerce", SETTINGS_KEYS["payment"], ""),
    }


def _save_ecommerce_settings(user_id, address, payment_method):
    set_setting(user_id, "ecommerce", SETTINGS_KEYS["address"], address, commit=False)
    set_setting(user_id, "ecommerce", SETTINGS_KEYS["payment"], payment_method, commit=False)
    log_activity("ecommerce", "ecommerce_settings", "Alamat dan metode bayar favorit diperbarui", commit=False)
    get_db().commit()


def _payment_label(value):
    return dict(PAYMENT_METHODS).get(value, "")


def _status_label(value):
    return ORDER_STATUS_LABELS.get(value, value or "-")


def _enroll_order_courses(db, user_id, order_id):
    rows = db.execute(
        "SELECT p.course_id FROM order_items oi JOIN products p ON p.id = oi.product_id "
        "WHERE oi.order_id = ? AND p.product_type = 'course' AND p.course_id IS NOT NULL",
        (order_id,),
    ).fetchall()
    created_at = now_iso()
    for row in rows:
        db.execute(
            "INSERT OR IGNORE INTO enrollments (user_id, course_id, source, order_id, enrolled_at) "
            "VALUES (?, ?, 'order', ?, ?)",
            (user_id, row["course_id"], order_id, created_at),
        )


def _new_order_code(db, order_date):
    prefix = f"DKE-{order_date}-"
    row = db.execute(
        "SELECT COALESCE(MAX(CAST(substr(order_code, ?) AS INTEGER)), 0) "
        "FROM orders WHERE order_code LIKE ?",
        (len(prefix) + 1, prefix + "%"),
    ).fetchone()
    sequence = row[0] + 1
    if sequence > 9999:
        raise ValueError("Batas pesanan hari ini sudah tercapai. Coba lagi besok.")
    return f"{prefix}{sequence:04d}"


def _wants_json():
    return request.headers.get("X-Requested-With") == "XMLHttpRequest" or (
        request.accept_mimetypes.best == "application/json"
    )


def _csrf_failure():
    if _wants_json():
        return jsonify(success=False, message=MSG_CSRF), 400
    flash(MSG_CSRF, "error")
    return redirect(url_for("ecommerce.cart"))


def _invalid_cart_request(message, status=400):
    if _wants_json():
        return jsonify(success=False, message=message), status
    flash(message, "error")
    return redirect(url_for("ecommerce.cart"))


@bp.route("/")
def index():
    db = get_db()
    categories = db.execute(
        "SELECT id, name, slug FROM categories "
        "WHERE module_key = 'ecommerce' ORDER BY name COLLATE NOCASE"
    ).fetchall()
    category_slug = request.args.get("category", "").strip()
    selected_category = next((c for c in categories if c["slug"] == category_slug), None)

    product_type = request.args.get("type", "").strip()
    if product_type not in {value for value, _label in PRODUCT_TYPES}:
        product_type = ""
    search = request.args.get("q", "").strip()[:100]
    min_price = _price_value(request.args.get("min_price", "").strip())
    max_price = _price_value(request.args.get("max_price", "").strip())
    if min_price is not None and max_price is not None and min_price > max_price:
        min_price, max_price = max_price, min_price
    sort = request.args.get("sort", "newest")
    if sort not in SORT_OPTIONS:
        sort = "newest"

    clauses = [
        "p.is_active = 1",
        "p.publication_status = 'approved'",
        "p.moderation_status = 'visible'",
        "(p.product_type != 'course' OR p.course_id IS NULL OR EXISTS "
        "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.is_published = 1 "
        "AND c.publication_status = 'approved' AND c.moderation_status = 'visible'))",
    ]
    params = []
    if selected_category:
        clauses.append("p.category_id = ?")
        params.append(selected_category["id"])
    if product_type:
        clauses.append("p.product_type = ?")
        params.append(product_type)
    if min_price is not None:
        clauses.append("p.price >= ?")
        params.append(min_price)
    if max_price is not None:
        clauses.append("p.price <= ?")
        params.append(max_price)
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("(p.name LIKE ? ESCAPE '\\' OR p.description LIKE ? ESCAPE '\\')")
        params.extend((f"%{escaped}%", f"%{escaped}%"))

    total = db.execute(
        f"SELECT COUNT(*) FROM products p WHERE {' AND '.join(clauses)}",
        params,
    ).fetchone()[0]
    pager = build_pager(
        total, request.args.get("halaman"), LIST_PER_PAGE, "ecommerce.index",
        category=category_slug if selected_category else "",
        type=product_type,
        q=search,
        min_price=min_price,
        max_price=max_price,
        sort=sort if sort != "newest" else None,
    )
    products = db.execute(
        "SELECT p.id, p.name, p.slug, p.description, p.price, p.stock, p.image_url, "
        "p.product_type, c.name AS category_name "
        "FROM products p LEFT JOIN categories c "
        "ON c.id = p.category_id AND c.module_key = 'ecommerce' "
        f"WHERE {' AND '.join(clauses)} ORDER BY {SORT_OPTIONS[sort][1]} LIMIT ? OFFSET ?",
        params + [pager["per_page"], pager["offset"]],
    ).fetchall()
    return render_template(
        "ecommerce/index.html",
        page_title="Katalog",
        products=products,
        pager=pager,
        owned_product_ids=_owned_course_product_ids(
            db, g.user["id"] if g.get("user") is not None else None
        ),
        categories=categories,
        product_types=PRODUCT_TYPES,
        sort_options=SORT_OPTIONS,
        filters={
            "category": category_slug if selected_category else "",
            "type": product_type,
            "q": search,
            "min_price": min_price if min_price is not None else "",
            "max_price": max_price if max_price is not None else "",
            "sort": sort,
        },
    )


@bp.route("/produk/<slug>")
def product(slug):
    db = get_db()
    item = db.execute(
        "SELECT p.*, c.name AS category_name FROM products p "
        "LEFT JOIN categories c ON c.id = p.category_id AND c.module_key = 'ecommerce' "
        "WHERE p.slug = ? AND p.is_active = 1 AND p.publication_status = 'approved' "
        "AND p.moderation_status = 'visible' "
        "AND (p.product_type != 'course' OR p.course_id IS NULL OR EXISTS "
        "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.is_published = 1 "
        "AND c.publication_status = 'approved' AND c.moderation_status = 'visible'))",
        (slug,),
    ).fetchone()
    if item is None:
        abort(404)
    images = db.execute(
        "SELECT image_url FROM product_images WHERE product_id = ? ORDER BY sort_order, id",
        (item["id"],),
    ).fetchall()
    owned_ids = _owned_course_product_ids(
        db, g.user["id"] if g.get("user") is not None else None
    )
    return render_template(
        "ecommerce/product.html",
        page_title=item["name"],
        product=item,
        images=images,
        owned=item["id"] in owned_ids,
        file_missing=item["product_type"] in files.ALLOWED_EXTENSIONS and files.get(db, item["id"]) is None,
    )


@bp.route("/keranjang")
@login_required
def cart():
    db = get_db()
    items = db.execute(
        "SELECT ci.id AS cart_item_id, ci.qty, p.id AS product_id, p.name, p.slug, "
        "p.price, p.stock, p.image_url, p.product_type, p.is_active, p.publication_status, p.moderation_status, "
        "CASE WHEN p.product_type != 'course' OR p.course_id IS NULL OR EXISTS "
        "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.is_published = 1 "
        "AND c.publication_status = 'approved' AND c.moderation_status = 'visible') "
        "THEN 1 ELSE 0 END AS course_available "
        "FROM cart_items ci JOIN products p ON p.id = ci.product_id "
        "WHERE ci.user_id = ? ORDER BY ci.added_at DESC, ci.id DESC",
        (g.user["id"],),
    ).fetchall()
    items = [
        {**dict(item), "available": bool(item["is_active"]) and item["publication_status"] == "approved"
         and item["moderation_status"] == "visible"
         and bool(item["course_available"]),
         "stock_ok": item["qty"] <= item["stock"]}
        for item in items
    ]
    subtotal, item_count = _cart_totals(g.user["id"])
    owned_ids = _owned_course_product_ids(db, g.user["id"])
    return render_template(
        "ecommerce/cart.html",
        page_title="Keranjang",
        items=items,
        owned_product_ids=owned_ids,
        has_owned_items=any(item["product_id"] in owned_ids for item in items),
        has_unavailable_items=any(not item["available"] for item in items),
        has_stock_shortage=any(item["available"] and not item["stock_ok"] for item in items),
        subtotal=subtotal,
        total=subtotal,
        item_count=item_count,
    )


@bp.post("/keranjang/tambah/<int:product_id>")
def add_to_cart(product_id):
    product = _product(product_id)
    if (product is None or not product["is_active"] or product["publication_status"] != "approved"
            or product["moderation_status"] != "visible"
            or not product["course_available"]):
        abort(404)
    if g.get("user") is None:
        flash("Masuk dulu untuk menambahkan produk ke keranjang.", "warning")
        return redirect(url_for("infosys.login", next=url_for("ecommerce.product", slug=product["slug"])))
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("ecommerce.product", slug=product["slug"]))

    db = get_db()
    if product["id"] in _owned_course_product_ids(db, g.user["id"]):
        flash(MSG_COURSE_OWNED, "error")
        return redirect(url_for("ecommerce.product", slug=product["slug"]))
    if product["stock"] < 1:
        flash(MSG_OUT_OF_STOCK, "error")
        return redirect(url_for("ecommerce.product", slug=product["slug"]))
    cap = min(product["stock"], MAX_CART_QTY)
    current = db.execute(
        "SELECT qty FROM cart_items WHERE user_id = ? AND product_id = ?",
        (g.user["id"], product_id),
    ).fetchone()
    if current is not None and current["qty"] >= cap:
        flash(MSG_STOCK_LIMIT, "error")
        return redirect(url_for("ecommerce.product", slug=product["slug"]))
    try:
        db.execute(
            "INSERT INTO cart_items (user_id, product_id, qty) VALUES (?, ?, 1) "
            "ON CONFLICT(user_id, product_id) DO UPDATE "
            "SET qty = MIN(cart_items.qty + 1, ?)",
            (g.user["id"], product_id, cap),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise

    flash(MSG_ADDED_TO_CART, "success")
    next_url = safe_next(request.form.get("next"))
    return redirect(next_url or url_for("ecommerce.product", slug=product["slug"]))


@bp.post("/keranjang/item/<int:item_id>/jumlah")
@login_required
def update_cart_quantity(item_id):
    if not csrf_valid():
        return _csrf_failure()
    try:
        quantity = int(request.form.get("qty", ""))
    except (TypeError, ValueError):
        return _invalid_cart_request("Jumlah produk belum valid. Masukkan angka bulat.")
    if not 1 <= quantity <= MAX_CART_QTY:
        return _invalid_cart_request(f"Jumlah harus antara 1 dan {MAX_CART_QTY}.")

    db = get_db()
    item = db.execute(
        "SELECT p.stock FROM cart_items ci JOIN products p ON p.id = ci.product_id "
        "WHERE ci.id = ? AND ci.user_id = ?",
        (item_id, g.user["id"]),
    ).fetchone()
    if item is None:
        if _wants_json():
            return jsonify(success=False, message=MSG_CART_ITEM_MISSING), 404
        abort(404)
    if quantity > item["stock"]:
        return _invalid_cart_request(MSG_STOCK_QTY)
    result = db.execute(
        "UPDATE cart_items SET qty = ? WHERE id = ? AND user_id = ?",
        (quantity, item_id, g.user["id"]),
    )
    if result.rowcount == 0:
        if _wants_json():
            return jsonify(success=False, message=MSG_CART_ITEM_MISSING), 404
        abort(404)
    db.commit()

    line_total = db.execute(
        "SELECT ci.qty * p.price FROM cart_items ci "
        "JOIN products p ON p.id = ci.product_id WHERE ci.id = ? AND ci.user_id = ?",
        (item_id, g.user["id"]),
    ).fetchone()[0]
    subtotal, item_count = _cart_totals(g.user["id"])
    if _wants_json():
        return jsonify(
            success=True,
            qty=quantity,
            line_total=line_total,
            subtotal=subtotal,
            total=subtotal,
            cart_count=item_count,
        )
    flash("Jumlah produk diperbarui.", "success")
    return redirect(url_for("ecommerce.cart"))


@bp.post("/keranjang/item/<int:item_id>/hapus")
@login_required
def remove_cart_item(item_id):
    if not csrf_valid():
        return _csrf_failure()
    db = get_db()
    result = db.execute(
        "DELETE FROM cart_items WHERE id = ? AND user_id = ?",
        (item_id, g.user["id"]),
    )
    if result.rowcount == 0:
        if _wants_json():
            return jsonify(success=False, message=MSG_CART_ITEM_MISSING), 404
        abort(404)
    db.commit()

    subtotal, item_count = _cart_totals(g.user["id"])
    if _wants_json():
        return jsonify(
            success=True,
            subtotal=subtotal,
            total=subtotal,
            cart_count=item_count,
        )
    flash("Produk dihapus dari keranjang.", "success")
    return redirect(url_for("ecommerce.cart"))


@bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    db = get_db()
    user_id = g.user["id"]
    items = db.execute(
        "SELECT ci.qty, p.id AS product_id, p.name, p.price, p.stock, p.product_type, "
        "p.course_id, p.is_active, p.publication_status, p.moderation_status, "
        "CASE WHEN p.product_type != 'course' OR p.course_id IS NULL OR EXISTS "
        "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.is_published = 1 "
        "AND c.publication_status = 'approved' AND c.moderation_status = 'visible') "
        "THEN 1 ELSE 0 END AS course_available "
        "FROM cart_items ci JOIN products p ON p.id = ci.product_id "
        "WHERE ci.user_id = ? ORDER BY ci.added_at, ci.id",
        (user_id,),
    ).fetchall()
    if not items:
        flash(MSG_CART_EMPTY, "warning")
        return redirect(url_for("ecommerce.cart"))
    if any(not item["is_active"] or item["publication_status"] != "approved"
           or item["moderation_status"] != "visible"
           or not item["course_available"] for item in items):
        flash("Keranjang berisi produk yang tidak tersedia. Hapus produk tersebut sebelum melanjutkan.", "error")
        return redirect(url_for("ecommerce.cart"))

    owned_names = _owned_course_names(items, _owned_course_product_ids(db, user_id))
    if owned_names:
        flash(MSG_CART_COURSE_OWNED.format(names=", ".join(owned_names)), "error")
        return redirect(url_for("ecommerce.cart"))
    short_names = _short_stock_names(items)
    if short_names:
        flash(MSG_STOCK_SHORT.format(names=", ".join(short_names)), "error")
        return redirect(url_for("ecommerce.cart"))

    subtotal = sum(item["price"] * item["qty"] for item in items)
    settings = _ecommerce_settings(user_id)
    address = request.form.get("address", settings["address"]).strip()
    payment_method = request.form.get(
        "payment_method", settings["payment_method"]
    ).strip()
    errors = {}
    if request.method == "POST":
        if not csrf_valid():
            flash(MSG_CSRF, "error")
            return redirect(url_for("ecommerce.checkout"))

        if not address:
            errors["address"] = "Alamat penerima belum diisi. Isi alamat sebelum membayar."
        elif len(address) > MAX_ADDRESS_LENGTH:
            errors["address"] = f"Alamat maksimal {MAX_ADDRESS_LENGTH} karakter."
        if payment_method not in dict(PAYMENT_METHODS):
            errors["payment_method"] = "Pilih metode pembayaran simulasi."
        if errors:
            return render_template(
                "ecommerce/checkout.html",
                page_title="Pembayaran",
                items=items,
                subtotal=subtotal,
                total=subtotal,
                address=address,
                payment_method=payment_method,
                payment_methods=PAYMENT_METHODS,
                errors=errors,
            ), 400

        try:
            db.execute("BEGIN IMMEDIATE")
            items = db.execute(
                "SELECT ci.qty, p.id AS product_id, p.name, p.price, p.product_type, "
                "p.course_id, p.is_active, p.publication_status, p.moderation_status, "
                "CASE WHEN p.product_type != 'course' OR p.course_id IS NULL OR EXISTS "
                "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.is_published = 1 "
                "AND c.publication_status = 'approved' AND c.moderation_status = 'visible') "
                "THEN 1 ELSE 0 END AS course_available "
                "FROM cart_items ci JOIN products p ON p.id = ci.product_id "
                "WHERE ci.user_id = ? ORDER BY ci.added_at, ci.id",
                (user_id,),
            ).fetchall()
            if not items:
                db.rollback()
                flash(MSG_CART_EMPTY, "warning")
                return redirect(url_for("ecommerce.cart"))
            if any(not item["is_active"] or item["publication_status"] != "approved"
                   or item["moderation_status"] != "visible"
                   or not item["course_available"] for item in items):
                db.rollback()
                flash("Hapus produk yang sudah tidak tersedia dari keranjang, lalu bayar lagi.", "error")
                return redirect(url_for("ecommerce.cart"))
            if any(
                item["product_type"] == "course" and item["course_id"] is None
                for item in items
            ):
                db.rollback()
                flash(
                    "Ada kursus di keranjang yang belum terhubung ke kelas. Hubungi admin.",
                    "error",
                )
                return redirect(url_for("ecommerce.cart"))
            owned_names = _owned_course_names(
                items, _owned_course_product_ids(db, user_id)
            )
            if owned_names:
                db.rollback()
                flash(MSG_CART_COURSE_OWNED.format(names=", ".join(owned_names)), "error")
                return redirect(url_for("ecommerce.cart"))
            short_names = []
            for item in items:
                updated = db.execute(
                    "UPDATE products SET stock = stock - ? WHERE id = ? AND stock >= ?",
                    (item["qty"], item["product_id"], item["qty"]),
                )
                if updated.rowcount != 1:
                    short_names.append(item["name"])
            if short_names:
                db.rollback()
                flash(MSG_STOCK_SHORT.format(names=", ".join(short_names)), "error")
                return redirect(url_for("ecommerce.cart"))
            subtotal = sum(item["price"] * item["qty"] for item in items)
            order_date = datetime.now().strftime("%Y%m%d")
            order_code = _new_order_code(db, order_date)
            created_at = now_iso()
            cursor = db.execute(
                "INSERT INTO orders "
                "(order_code, user_id, total, status, payment_method, recipient_name, address, created_at) "
                "VALUES (?, ?, ?, 'paid', ?, ?, ?, ?)",
                (
                    order_code,
                    user_id,
                    subtotal,
                    payment_method,
                    g.user["full_name"],
                    address,
                    created_at,
                ),
            )
            order_id = cursor.lastrowid
            db.executemany(
                "INSERT INTO order_items (order_id, product_id, unit_price, qty) "
                "VALUES (?, ?, ?, ?)",
                (
                    (order_id, item["product_id"], item["price"], item["qty"])
                    for item in items
                ),
            )
            for item in items:
                if item["product_type"] == "course" and item["course_id"] is not None:
                    db.execute(
                        "INSERT OR IGNORE INTO enrollments "
                        "(user_id, course_id, source, order_id, enrolled_at) "
                        "VALUES (?, ?, 'order', ?, ?)",
                        (user_id, item["course_id"], order_id, created_at),
                    )
            db.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
            notify(
                user_id,
                "Pesanan berhasil dibuat",
                f"Pesanan {order_code} sebesar {rupiah(subtotal)}",
                link=url_for("ecommerce.order_detail", order_code=order_code),
                module="ecommerce",
                commit=False,
            )
            log_activity(
                "ecommerce",
                "checkout",
                f"Pesanan {order_code} dibuat ({rupiah(subtotal)})",
                user_id=user_id,
                commit=False,
            )
            db.commit()
        except Exception:
            db.rollback()
            current_app.logger.exception(
                "Checkout gagal untuk user_id=%s", user_id
            )
            flash(
                "Pembayaran simulasi belum berhasil. Keranjang Anda aman. Coba lagi sebentar lagi.",
                "error",
            )
            return redirect(url_for("ecommerce.checkout"))

        flash(f"Pesanan {order_code} berhasil dibuat.", "success")
        return redirect(url_for("ecommerce.order_detail", order_code=order_code))

    return render_template(
        "ecommerce/checkout.html",
        page_title="Pembayaran",
        items=items,
        subtotal=subtotal,
        total=subtotal,
        address=address,
        payment_method=payment_method,
        payment_methods=PAYMENT_METHODS,
        errors=errors,
    )


def read_settings_form(form):
    """Baca dan validasi form Belanja. Mengembalikan (nilai, galat). Dipakai Pengaturan terpadu."""
    errors = {}
    address = form.get("address", "").strip()
    payment_method = form.get("payment_method", "").strip()
    if len(address) > MAX_ADDRESS_LENGTH:
        errors["address"] = f"Alamat maksimal {MAX_ADDRESS_LENGTH} karakter."
    if payment_method not in dict(PAYMENT_METHODS):
        errors["payment_method"] = "Pilih metode pembayaran favorit."
    return {"address": address, "payment_method": payment_method}, errors


@bp.route("/pengaturan", methods=["GET", "POST"])
def settings():
    """Alamat lama: pengaturan E-Commerce kini ada di Pengaturan > Belanja (308 menjaga metode POST)."""
    return redirect(url_for("main.settings_section", section="belanja"), code=308)


@bp.route("/pesanan")
@login_required
def orders():
    rows = get_db().execute(
        "SELECT id, order_code, total, status, payment_method, created_at "
        "FROM orders WHERE user_id = ? ORDER BY created_at DESC, id DESC",
        (g.user["id"],),
    ).fetchall()
    return render_template(
        "ecommerce/orders.html",
        page_title="Pesanan Saya",
        orders=rows,
        payment_label=_payment_label,
        status_label=_status_label,
    )


@bp.route("/pesanan/<order_code>")
@login_required
def order_detail(order_code):
    db = get_db()
    order = db.execute(
        "SELECT * FROM orders WHERE order_code = ? AND user_id = ?",
        (order_code, g.user["id"]),
    ).fetchone()
    if order is None:
        abort(404)
    items = db.execute(
        "SELECT oi.unit_price, oi.qty, p.id AS product_id, p.name, p.slug, p.product_type, "
        "p.moderation_status, f.original_name AS file_name, f.size_bytes AS file_size "
        "FROM order_items oi JOIN products p ON p.id = oi.product_id "
        "LEFT JOIN product_files f ON f.product_id = p.id "
        "WHERE oi.order_id = ? ORDER BY oi.id",
        (order["id"],),
    ).fetchall()
    has_course = db.execute(
        "SELECT 1 FROM order_items oi JOIN products p ON p.id = oi.product_id "
        "WHERE oi.order_id = ? AND p.product_type = 'course' AND p.course_id IS NOT NULL LIMIT 1",
        (order["id"],),
    ).fetchone() is not None
    return render_template(
        "ecommerce/order_detail.html",
        page_title="Konfirmasi Pesanan",
        order=order,
        items=items,
        has_course=has_course,
        has_digital=any(item["file_name"] or item["product_type"] in files.ALLOWED_EXTENSIONS for item in items),
        downloadable_types=files.ALLOWED_EXTENSIONS,
        human_size=media.human_size,
        payment_label=_payment_label(order["payment_method"]),
        status_label=_status_label(order["status"]),
        next_status=ORDER_NEXT_STATUS.get(order["status"]),
        fulfilled=order["status"] in FULFILLED_STATUSES,
    )


@bp.route("/pesanan/<order_code>/status", methods=["POST"])
@login_required
def order_status(order_code):
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("ecommerce.order_detail", order_code=order_code))
    db = get_db()
    user_id = g.user["id"]
    order = db.execute(
        "SELECT id, status FROM orders WHERE order_code = ? AND user_id = ?",
        (order_code, user_id),
    ).fetchone()
    if order is None:
        abort(404)
    target = ORDER_NEXT_STATUS.get(order["status"])
    if target is None:
        flash(_STATUS_LOCKED, "error")
        return redirect(url_for("ecommerce.order_detail", order_code=order_code))
    try:
        db.execute("BEGIN IMMEDIATE")
        updated = db.execute(
            "UPDATE orders SET status = ? WHERE id = ? AND user_id = ? AND status = ?",
            (target, order["id"], user_id, order["status"]),
        ).rowcount
        if updated != 1:
            db.rollback()
            flash(_STATUS_LOCKED, "error")
            return redirect(url_for("ecommerce.order_detail", order_code=order_code))
        if target == "paid":
            _enroll_order_courses(db, user_id, order["id"])
        label = _status_label(target)
        notify(
            user_id,
            f"Pesanan {label.lower()}",
            f"Pesanan {order_code} sekarang {label.lower()}",
            link=url_for("ecommerce.order_detail", order_code=order_code),
            module="ecommerce",
            commit=False,
        )
        log_activity(
            "ecommerce",
            "order_paid" if target == "paid" else "order_completed",
            f"Pesanan {order_code} menjadi {label.lower()}",
            user_id=user_id,
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        current_app.logger.exception("Gagal mengubah status pesanan %s", order_code)
        flash("Status pesanan belum berubah. Muat ulang halaman, lalu coba lagi.", "error")
        return redirect(url_for("ecommerce.order_detail", order_code=order_code))
    flash(f"Pesanan ditandai {label.lower()}.", "success")
    return redirect(url_for("ecommerce.order_detail", order_code=order_code))


@bp.route("/pesanan/<order_code>/faktur")
@login_required
def order_invoice(order_code):
    db = get_db()
    order = db.execute(
        "SELECT * FROM orders WHERE order_code = ? AND user_id = ?",
        (order_code, g.user["id"]),
    ).fetchone()
    if order is None:
        abort(404)
    if order["status"] not in FULFILLED_STATUSES:
        flash("Faktur tersedia setelah pesanan lunas.", "warning")
        return redirect(url_for("ecommerce.order_detail", order_code=order["order_code"]))
    items = db.execute(
        "SELECT oi.unit_price, oi.qty, p.name FROM order_items oi "
        "JOIN products p ON p.id = oi.product_id WHERE oi.order_id = ? ORDER BY oi.id",
        (order["id"],),
    ).fetchall()
    pdf = build_invoice_pdf(invoice_lines(
        order, items, _payment_label(order["payment_method"]), _status_label(order["status"]),
    ))
    filename = "".join(ch for ch in order["order_code"] if ch.isalnum() or ch in "-_.") or "faktur"
    resp = Response(pdf, mimetype="application/pdf")
    resp.headers["Content-Disposition"] = f'attachment; filename="faktur-{filename}.pdf"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


# --------------------------------------------------------------------------
# Pustaka Saya dan unduhan file produk
# --------------------------------------------------------------------------
@bp.route("/pustaka")
@login_required
def library():
    rows = get_db().execute(
        "SELECT p.id, p.name, p.slug, p.image_url, p.product_type, p.is_active, p.publication_status, "
        "p.moderation_status, f.original_name AS file_name, f.size_bytes AS file_size, "
        "MAX(o.created_at) AS bought_at "
        "FROM orders o JOIN order_items oi ON oi.order_id = o.id JOIN products p ON p.id = oi.product_id "
        "LEFT JOIN product_files f ON f.product_id = p.id "
        "WHERE o.user_id = ? AND o.status IN ('paid', 'completed') "
        "AND (p.product_type IN ('ebook', 'template') OR f.product_id IS NOT NULL) "
        "GROUP BY p.id ORDER BY bought_at DESC, p.id DESC",
        (g.user["id"],),
    ).fetchall()
    return render_template(
        "ecommerce/library.html",
        page_title="Pustaka Saya",
        products=rows,
        type_labels=dict(PRODUCT_TYPES),
        human_size=media.human_size,
    )


@bp.route("/unduh/<int:product_id>")
@login_required
def download(product_id):
    db = get_db()
    product = db.execute(
        "SELECT id, creator_id, moderation_status FROM products WHERE id = ?", (product_id,)
    ).fetchone()
    # Tidak berhak = 404, supaya keberadaan file tidak bisa ditebak.
    if product is None or not files.can_download(db, g.user, product):
        abort(404)
    row = files.get(db, product_id)
    path = files.file_path(row["stored_name"]) if row else None
    if path is None:
        abort(404)
    try:
        response = send_file(path, mimetype="application/octet-stream", as_attachment=True,
                             download_name=row["original_name"], conditional=False)
    except FileNotFoundError:
        current_app.logger.error("File produk id=%s tidak ada di disk", product_id)
        abort(404)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


# --------------------------------------------------------------------------
# CMS produk kreator dan moderasi admin
# --------------------------------------------------------------------------
PRODUCT_STATUS_LABELS = {
    "draft": "Draft",
    "pending": "Menunggu Persetujuan",
    "approved": "Terbit",
    "rejected": "Ditolak",
}


def _creator_product_or_404(product_id):
    row = get_db().execute(
        "SELECT p.* FROM products p WHERE p.id = ? AND "
        "(? = 'admin' OR (p.creator_id = ? AND "
        "(p.course_id IS NULL OR EXISTS "
        "(SELECT 1 FROM courses c WHERE c.id = p.course_id AND c.creator_id = ?))))",
        (product_id, g.user["role"], g.user["id"], g.user["id"]),
    ).fetchone()
    if row is None:
        abort(404)
    return dict(row)


def _product_form_values(product=None):
    return {
        "name": product["name"] if product else "",
        "description": product["description"] if product else "",
        "category_id": str(product["category_id"] or "") if product else "",
        "product_type": product["product_type"] if product else "ebook",
        "course_id": str(product["course_id"] or "") if product else "",
        "price": str(product["price"] or 0) if product else "0",
        "stock": str(product["stock"] if product else DEFAULT_STOCK),
    }


def _read_product_form(product=None):
    values = {
        "name": " ".join((request.form.get("name") or "").split()),
        "description": (request.form.get("description") or "").strip(),
        "category_id": (request.form.get("category_id") or "").strip(),
        "product_type": (request.form.get("product_type") or "").strip(),
        "course_id": (request.form.get("course_id") or "").strip(),
        "price": (request.form.get("price") or "").strip(),
        "stock": (request.form.get("stock") or "").strip(),
    }
    errors = {}
    if not values["name"]:
        errors["name"] = "Nama produk belum diisi. Masukkan nama produk terlebih dulu."
    elif len(values["name"]) > 150:
        errors["name"] = "Nama produk maksimal 150 karakter."
    if not values["description"]:
        errors["description"] = "Deskripsi produk belum diisi. Masukkan deskripsi produk terlebih dulu."
    elif len(values["description"]) > 10_000:
        errors["description"] = "Deskripsi produk maksimal 10.000 karakter."

    db = get_db()
    categories = db.execute(
        "SELECT id FROM categories WHERE module_key = 'ecommerce'"
    ).fetchall()
    if values["category_id"] not in {str(row["id"]) for row in categories}:
        errors["category_id"] = "Pilih kategori E-Commerce yang tersedia."
    if values["product_type"] not in {kind for kind, _label in PRODUCT_TYPES}:
        errors["product_type"] = "Pilih jenis produk yang tersedia."

    price = values["price"]
    if not price.isdigit() or len(price) > 10 or int(price or 0) > MAX_PRODUCT_PRICE:
        errors["price"] = MSG_PRICE_RANGE.format(max_price=MAX_PRODUCT_PRICE)
    else:
        values["price"] = int(price)
    stock = values["stock"]
    if not stock:
        values["stock"] = product["stock"] if product else DEFAULT_STOCK
    elif not stock.isdigit() or len(stock) > 7 or int(stock) > MAX_STOCK:
        errors["stock"] = f"Stok harus berupa angka antara 0 dan {MAX_STOCK:,}."
    else:
        values["stock"] = int(stock)

    values["course_id"] = None
    if values["product_type"] == "course":
        raw_course_id = (request.form.get("course_id") or "").strip()
        course = None
        if raw_course_id.isdigit() and len(raw_course_id) <= 19:
            try:
                course_id = int(raw_course_id)
                if course_id <= 9_223_372_036_854_775_807:
                    course = db.execute(
                        "SELECT id FROM courses WHERE id = ? "
                        "AND (creator_id = ? OR ? = 'admin')",
                        (course_id, g.user["id"], g.user["role"]),
                    ).fetchone()
            except ValueError:
                course = None
        if course is None:
            errors["course_id"] = "Pilih kelas E-Learning milik Anda."
        else:
            values["course_id"] = course["id"]
    return values, errors


def _product_slug(name, product_id):
    return f"{slugify(name, 55) or 'produk'}-{product_id}"


def _product_image_url(upload):
    if upload is None or not upload.filename:
        return None
    data = media.read_limited(upload.stream, media.limits()["max_bytes"])
    saved = media.save_image(get_db(), g.user["id"], upload.filename, data)
    return url_for("editor.media_file", name=saved["name"])


def _prepare_product_images(uploads):
    prepared = []
    for upload in uploads:
        if upload is None or not upload.filename:
            continue
        data = media.read_limited(upload.stream, media.limits()["max_bytes"])
        media.validate_upload(upload.filename, data)
        prepared.append((upload.filename, data))
    return prepared


def _store_product_images(prepared):
    urls = []
    for filename, data in prepared:
        saved = media.save_image(get_db(), g.user["id"], filename, data)
        urls.append(url_for("editor.media_file", name=saved["name"]))
    return urls


def _product_form_render(product=None, values=None, errors=None, status=200):
    db = get_db()
    categories = db.execute(
        "SELECT id, name FROM categories WHERE module_key = 'ecommerce' ORDER BY name COLLATE NOCASE"
    ).fetchall()
    if g.user["role"] == "admin":
        courses = db.execute(
            "SELECT id, title FROM courses ORDER BY title COLLATE NOCASE"
        ).fetchall()
    else:
        courses = db.execute(
            "SELECT id, title FROM courses WHERE creator_id = ? ORDER BY title COLLATE NOCASE",
            (g.user["id"],),
        ).fetchall()
    images = db.execute(
        "SELECT id, image_url FROM product_images WHERE product_id = ? ORDER BY sort_order, id",
        (product["id"],),
    ).fetchall() if product else []
    return render_template(
        "ecommerce/product_edit.html",
        page_title="Edit Produk" if product else "Produk Baru",
        product=product,
        values=values or _product_form_values(product),
        errors=errors or {},
        categories=categories,
        product_types=PRODUCT_TYPES,
        courses=courses,
        images=images,
        status_labels=PRODUCT_STATUS_LABELS,
        max_images=MAX_PRODUCT_IMAGES,
        image_accept=media.ACCEPT_ATTR,
        max_image_label=media.human_size(media.limits()["max_bytes"]),
        product_file=files.get(db, product["id"]) if product else None,
        file_accept=files.ACCEPT_ATTR,
        file_types=files.ALLOWED_EXTENSIONS,
        max_file_label=media.human_size(files.max_bytes()),
        human_size=media.human_size,
    ), status


def _request_too_large():
    """Diperiksa SEBELUM form dibaca, agar unggahan raksasa tidak diurai sama sekali."""
    return (request.content_length or 0) > files.max_request_bytes(MAX_PRODUCT_IMAGES)


def _too_large_response(product=None):
    message = f"Unggahan terlalu besar. File produk maksimal {media.human_size(files.max_bytes())}."
    return _product_form_render(product=product, errors={"product_file": message}, status=413)


def _product_mine_rows(db, user):
    where, params = ("", ()) if user["role"] == "admin" else ("WHERE p.creator_id = ?", (user["id"],))
    return db.execute(
        "SELECT p.id, p.name, p.price, p.stock, p.product_type, p.publication_status, p.rejection_reason, "
        "p.moderation_status, p.moderation_reason, "
        "EXISTS (SELECT 1 FROM product_files f WHERE f.product_id = p.id) AS has_file, "
        "p.created_at, c.name AS category_name FROM products p "
        "LEFT JOIN categories c ON c.id = p.category_id "
        f"{where} ORDER BY p.id DESC",
        params,
    ).fetchall()


@bp.route("/kreator/produk")
@editor_required("ecommerce")
def product_mine():
    return render_template(
        "ecommerce/product_mine.html",
        page_title="Kelola Produk",
        products=_product_mine_rows(get_db(), g.user),
        status_labels=PRODUCT_STATUS_LABELS,
    )


@bp.route("/kreator/produk/baru", methods=["GET", "POST"])
@editor_required("ecommerce")
def product_new():
    if request.method == "GET":
        return _product_form_render()
    if _request_too_large():
        return _too_large_response()
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("ecommerce.product_new"))
    action = request.form.get("action", "save")
    if action not in ("save", "submit", "publish"):
        abort(400)
    values, errors = _read_product_form()
    thumbnail_url = None
    gallery_files = []
    product_file = None
    if not errors:
        try:
            product_file = files.prepare(request.files.get("product_file"), values["product_type"])
        except UploadError as exc:
            errors["product_file"] = str(exc)
    if not errors:
        try:
            thumbnail_upload = request.files.get("thumbnail")
            gallery_files = _prepare_product_images(request.files.getlist("gallery"))
            if len(gallery_files) > MAX_PRODUCT_IMAGES:
                errors["gallery"] = f"Maksimal {MAX_PRODUCT_IMAGES} gambar pendukung."
            if not errors:
                thumbnail_url = _product_image_url(thumbnail_upload)
        except UploadError as exc:
            errors["images"] = str(exc)
    if errors:
        return _product_form_render(values=values, errors=errors, status=400)

    try:
        gallery_urls = _store_product_images(gallery_files)
    except UploadError as exc:
        return _product_form_render(values=values, errors={"images": str(exc)}, status=400)
    db = get_db()
    publish = action in ("submit", "publish")
    publication_status = "approved" if publish else "draft"
    stored_file = None
    try:
        stored_file = files.write(product_file) if product_file else None
        cursor = db.execute(
            "INSERT INTO products (category_id, course_id, name, slug, description, price, stock, image_url, "
            "product_type, is_active, creator_id, publication_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (int(values["category_id"]), values["course_id"], values["name"],
             f"draft-{g.user['id']}-{secrets.token_hex(6)}", values["description"], values["price"],
             values["stock"], thumbnail_url, values["product_type"],
             int(publish and (values["product_type"] != "course" or values["course_id"] is None
                              or get_db().execute(
                                  "SELECT is_published FROM courses WHERE id = ?",
                                  (values["course_id"],),
                              ).fetchone()["is_published"])),
             g.user["id"], publication_status),
        )
        product_id = cursor.lastrowid
        db.execute("UPDATE products SET slug = ? WHERE id = ?",
                   (_product_slug(values["name"], product_id), product_id))
        db.executemany(
            "INSERT INTO product_images (product_id, image_url, sort_order) VALUES (?, ?, ?)",
            ((product_id, image_url, index) for index, image_url in enumerate(gallery_urls)),
        )
        if product_file:
            files.record(db, product_id, product_file, stored_file, g.user["id"])
        log_activity("ecommerce", "product_create",
                     f"Produk #{product_id} berstatus {publication_status}", commit=False)
        db.commit()
    except (sqlite3.Error, OSError):
        db.rollback()
        files.remove(stored_file)
        current_app.logger.exception("Gagal membuat produk creator_id=%s", g.user["id"])
        flash(MSG_SAVE_FAILED, "error")
        return _product_form_render(values=values, status=500)
    flash("Produk berhasil diterbitkan." if publish else "Draft produk disimpan.", "success")
    return redirect(url_for("ecommerce.product_mine"))


@bp.route("/kreator/produk/<int:product_id>/sunting", methods=["GET", "POST"])
@editor_required("ecommerce")
def product_edit(product_id):
    product = _creator_product_or_404(product_id)
    if request.method == "GET":
        return _product_form_render(product=product)
    if _request_too_large():
        return _too_large_response(product)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("ecommerce.product_edit", product_id=product_id))
    action = request.form.get("action", "save")
    if action not in ("save", "submit", "publish"):
        abort(400)
    if action in ("submit", "publish") and product["moderation_status"] != "visible":
        flash("Konten yang dimoderasi admin hanya dapat ditampilkan kembali oleh admin.", "error")
        return redirect(url_for("ecommerce.product_mine"))
    values, errors = _read_product_form(product)
    existing_images = get_db().execute(
        "SELECT id FROM product_images WHERE product_id = ?", (product_id,)
    ).fetchall()
    existing_ids = {row["id"] for row in existing_images}
    remove_ids = set()
    for raw_id in request.form.getlist("remove_image_ids"):
        if not raw_id.isdigit() or int(raw_id) not in existing_ids:
            errors["gallery"] = "Daftar gambar yang dihapus belum sesuai. Pilih gambar yang ingin dihapus."
            break
        remove_ids.add(int(raw_id))
    gallery_files = []
    thumbnail_url = product["image_url"]
    product_file = None
    if not errors:
        try:
            product_file = files.prepare(request.files.get("product_file"), values["product_type"])
        except UploadError as exc:
            errors["product_file"] = str(exc)
    if not errors:
        try:
            gallery_files = _prepare_product_images(request.files.getlist("gallery"))
            remaining_count = len(existing_ids - remove_ids)
            if remaining_count + len(gallery_files) > MAX_PRODUCT_IMAGES:
                errors["gallery"] = f"Maksimal {MAX_PRODUCT_IMAGES} gambar pendukung."
            if not errors:
                if request.form.get("remove_thumbnail"):
                    thumbnail_url = None
                uploaded_thumbnail = _product_image_url(request.files.get("thumbnail"))
                if uploaded_thumbnail:
                    thumbnail_url = uploaded_thumbnail
        except UploadError as exc:
            errors["images"] = str(exc)
    if errors:
        return _product_form_render(product=product, values=values, errors=errors, status=400)
    try:
        gallery_urls = _store_product_images(gallery_files)
    except UploadError as exc:
        return _product_form_render(product=product, values=values, errors={"images": str(exc)}, status=400)

    db = get_db()
    publish = action in ("submit", "publish")
    publication_status = "approved" if publish else "draft"
    is_active = int(
        publish and (
            values["product_type"] != "course"
            or values["course_id"] is None
            or get_db().execute(
                "SELECT is_published FROM courses WHERE id = ?", (values["course_id"],)
            ).fetchone()["is_published"]
        )
    )
    stored_file = old_file = None
    try:
        stored_file = files.write(product_file) if product_file else None
        db.execute(
            "UPDATE products SET category_id = ?, course_id = ?, name = ?, slug = ?, description = ?, "
            "price = ?, stock = ?, image_url = ?, product_type = ?, is_active = ?, publication_status = ?, "
            "rejection_reason = CASE WHEN ? = 1 THEN NULL ELSE rejection_reason END "
            "WHERE id = ? AND (creator_id = ? OR ? = 'admin')",
            (int(values["category_id"]), values["course_id"], values["name"],
             _product_slug(values["name"], product_id), values["description"], values["price"],
             values["stock"], thumbnail_url, values["product_type"], is_active, publication_status,
             int(publish), product_id,
             g.user["id"], g.user["role"]),
        )
        if remove_ids:
            marks = ",".join("?" for _ in remove_ids)
            db.execute(
                f"DELETE FROM product_images WHERE product_id = ? AND id IN ({marks})",
                (product_id, *sorted(remove_ids)),
            )
        next_order = db.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM product_images WHERE product_id = ?",
            (product_id,),
        ).fetchone()[0]
        db.executemany(
            "INSERT INTO product_images (product_id, image_url, sort_order) VALUES (?, ?, ?)",
            ((product_id, image_url, next_order + index) for index, image_url in enumerate(gallery_urls)),
        )
        if product_file:
            old_file = files.record(db, product_id, product_file, stored_file, g.user["id"])
        log_activity("ecommerce", "product_publish" if publish else "product_edit",
                     f"Produk #{product_id} berstatus {publication_status}", commit=False)
        db.commit()
    except (sqlite3.Error, OSError):
        db.rollback()
        files.remove(stored_file)
        current_app.logger.exception("Gagal menyimpan produk id=%s", product_id)
        flash(MSG_SAVE_FAILED, "error")
        return _product_form_render(product=product, values=values, status=500)
    if old_file:
        files.remove(old_file)
    flash("Produk berhasil diterbitkan." if publish else "Perubahan produk disimpan sebagai draft.", "success")
    return redirect(url_for("ecommerce.product_mine"))


@bp.route("/admin/produk")
@admin_required
def product_reviews():
    db = get_db()
    rows = db.execute(
        "SELECT p.id, p.name, p.description, p.price, p.product_type, p.course_id, p.image_url, "
        "p.created_at, c.name AS category_name, u.full_name AS creator_name, "
        "course.title AS course_title, "
        "(SELECT COUNT(*) FROM product_images pi WHERE pi.product_id = p.id) AS image_count, "
        "EXISTS (SELECT 1 FROM product_files f WHERE f.product_id = p.id) AS has_file "
        "FROM products p LEFT JOIN categories c ON c.id = p.category_id "
        "LEFT JOIN users u ON u.id = p.creator_id "
        "LEFT JOIN courses course ON course.id = p.course_id "
        "WHERE p.publication_status = 'pending' ORDER BY p.id ASC"
    ).fetchall()
    product_ids = [row["id"] for row in rows]
    images_by_product = {product_id: [] for product_id in product_ids}
    if product_ids:
        marks = ",".join("?" for _ in product_ids)
        images = db.execute(
            f"SELECT product_id, image_url FROM product_images WHERE product_id IN ({marks}) "
            "ORDER BY product_id, sort_order, id",
            product_ids,
        ).fetchall()
        for image in images:
            images_by_product[image["product_id"]].append(image)
    review_products = []
    for row in rows:
        product = dict(row)
        product["images"] = images_by_product[product["id"]]
        review_products.append(product)
    return render_template(
        "ecommerce/product_reviews.html", page_title="Persetujuan Produk", products=review_products,
        status_labels=PRODUCT_STATUS_LABELS, rupiah=rupiah,
    )


@bp.route("/admin/produk/<int:product_id>", methods=["POST"])
@admin_required
def product_review(product_id):
    db = get_db()
    product = db.execute(
        "SELECT id, name, creator_id, product_type, course_id, publication_status "
        "FROM products WHERE id = ?", (product_id,)
    ).fetchone()
    if product is None:
        abort(404)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("ecommerce.product_reviews"))
    action = request.form.get("action")
    reason = " ".join((request.form.get("rejection_reason") or "").split())[:500]
    if product["publication_status"] != "pending" or action not in ("approve", "reject"):
        abort(400)
    if action == "reject" and not reason:
        flash("Alasan penolakan belum diisi. Tulis alasan agar kreator bisa memperbaiki produk.", "error")
        return redirect(url_for("ecommerce.product_reviews"))
    if action == "approve" and product["product_type"] == "course":
        course = db.execute(
            "SELECT is_published, publication_status FROM courses WHERE id = ?", (product["course_id"],)
        ).fetchone() if product["course_id"] is not None else None
        if course is None or not course["is_published"] or course["publication_status"] != "approved":
            flash("Produk kursus hanya dapat disetujui setelah kelasnya disetujui dan dipublikasikan.",
                  "error")
            return redirect(url_for("ecommerce.product_reviews"))
    try:
        if action == "approve":
            db.execute(
                "UPDATE products SET publication_status = 'approved', is_active = 1, rejection_reason = NULL "
                "WHERE id = ?", (product_id,),
            )
            message = "Produk disetujui dan ditampilkan di katalog."
        else:
            db.execute(
                "UPDATE products SET publication_status = 'rejected', is_active = 0, rejection_reason = ? "
                "WHERE id = ?", (reason, product_id),
            )
            message = "Produk ditolak. Kreator dapat memperbaiki dan mengajukan ulang."
        log_activity("ecommerce", "admin_product_" + action,
                     f"Produk #{product_id}: {reason or 'disetujui'}", commit=False)
        if product["creator_id"] is not None:
            notify(
                product["creator_id"], "Status pengajuan produk diperbarui",
                f"{product['name']}: {message}" + (f" Alasan: {reason}" if reason else ""),
                link=url_for("ecommerce.product_mine"), module="ecommerce", commit=False,
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal meninjau produk id=%s", product_id)
        flash(MSG_SAVE_FAILED, "error")
        return redirect(url_for("ecommerce.product_reviews"))
    flash(message, "success")
    return redirect(url_for("ecommerce.product_reviews"))
