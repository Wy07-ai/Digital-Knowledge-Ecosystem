"""Tes katalog publik dan alur keranjang E-Commerce."""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EcommerceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            conn.executescript(schema.read())
        conn.execute(
            "INSERT INTO users (id, full_name, email, password_hash) VALUES (1, ?, ?, ?)",
            ("Demo Pengguna", "demo@dke.test", generate_password_hash("Demo12345")),
        )
        conn.executemany(
            "INSERT INTO categories (id, module_key, name, slug) VALUES (?, 'ecommerce', ?, ?)",
            (
                (1, "Kursus Digital", "kursus-digital"),
                (2, "E-Book", "e-book"),
                (3, "Template & Aset", "template-aset"),
            ),
        )
        conn.execute(
            "INSERT INTO courses (id, title, slug) VALUES (1, 'Kursus Dasar Python', 'kursus-python')"
        )
        conn.executemany(
            "INSERT INTO products "
            "(id, category_id, course_id, name, slug, description, price, product_type) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (1, 1, 1, "Kursus Dasar Python", "kursus-python", "Belajar Python dari awal", 150000, "course"),
                (2, 1, None, "Kursus SQL", "kursus-sql", "Belajar kueri basis data", 179000, "course"),
                (3, 2, None, "E-Book Flask", "ebook-flask", "Panduan Flask untuk pemula", 79000, "ebook"),
            ),
        )
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sql(self, statement, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            result = conn.execute(statement, params).fetchall()
            conn.commit()
            return result
        finally:
            conn.close()

    def login(self, client=None):
        with (client or self.client).session_transaction() as session:
            session["user_id"] = 1

    def token(self, client=None, path="/ecommerce/keranjang"):
        response = (client or self.client).get(path)
        return re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True)).group(1)

    def save_ecommerce_settings(self, address="Jl. Melati No. 10, Bandung", payment="transfer"):
        self.login()
        token = self.token(path="/pengaturan/belanja")
        return self.client.post(
            "/pengaturan/belanja",
            data={"csrf_token": token, "address": address, "payment_method": payment},
        )

    def add_course_to_cart(self, qty=1):
        self.sql("INSERT INTO cart_items (user_id, product_id, qty) VALUES (1, 1, ?)", (qty,))

    def test_guest_can_filter_catalog_and_prices_use_rupiah_format(self):
        response = self.client.get(
            "/ecommerce/?category=kursus-digital&type=course&min_price=140000"
            "&max_price=160000&q=Python&sort=price_asc"
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Kursus Dasar Python", html)
        self.assertIn("Rp 150.000", html)
        self.assertRegex(html, r'data-cart-count[^>]*>0</span>')
        self.assertNotIn("Kursus SQL", html)
        self.assertNotIn("E-Book Flask", html)

    def test_catalog_supports_sorting_and_escaped_search(self):
        response = self.client.get("/ecommerce/?q=%25&sort=price_desc")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Produk tidak ditemukan", response.get_data(as_text=True))
        response = self.client.get("/ecommerce/?sort=price_desc")
        html = response.get_data(as_text=True)
        self.assertLess(html.index("Kursus SQL"), html.index("Kursus Dasar Python"))

    def test_catalog_paginates_and_keeps_active_filters(self):
        conn = sqlite3.connect(self.db_path)
        conn.executemany(
            "INSERT INTO products (id, category_id, name, slug, description, price, product_type) "
            "VALUES (?, 2, ?, ?, 'E-Book tambahan.', 10000, 'ebook')",
            ((4 + i, f"E-Book Tambahan {i}", f"ebook-tambahan-{i}") for i in range(10)),
        )
        conn.commit()
        conn.close()

        first_page = self.client.get(
            "/ecommerce/?category=e-book&type=ebook&q=E-Book"
        ).get_data(as_text=True)
        response = self.client.get(
            "/ecommerce/?category=e-book&type=ebook&q=E-Book&halaman=2"
        )
        html = response.get_data(as_text=True)
        self.assertIn("Menampilkan 10&ndash;11 dari 11 produk", html)
        self.assertIn(
            "/ecommerce/?category=e-book&amp;type=ebook&amp;q=E-Book&amp;halaman=2",
            first_page,
        )

    def test_katalog_dan_detail_menampilkan_stok(self):
        catalog = self.client.get("/ecommerce/").get_data(as_text=True)
        self.assertIn('data-stock="10"', catalog)
        self.assertIn("Stok: 10", catalog)
        detail = self.client.get("/ecommerce/produk/ebook-flask").get_data(as_text=True)
        self.assertIn('data-stock="10"', detail)
        self.assertIn("Stok: 10", detail)

    def test_stok_habis_tidak_bisa_masuk_keranjang(self):
        self.sql("UPDATE products SET stock = 0 WHERE id = 1")
        page = self.client.get("/ecommerce/produk/kursus-python").get_data(as_text=True)
        self.assertIn("Stok habis", page)
        self.assertNotIn("Tambah ke keranjang", page)
        self.login()
        response = self.add_post(1)
        self.assertEqual(urlsplit(response.location).path, "/ecommerce/produk/kursus-python")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 0)

    def test_jumlah_keranjang_tidak_boleh_melebihi_stok(self):
        self.login()
        self.sql("UPDATE products SET stock = 1 WHERE id = 1")
        self.add_course_to_cart(qty=1)
        item_id = self.sql("SELECT id FROM cart_items WHERE user_id = 1")[0][0]
        token = self.token()
        response = self.client.post(
            f"/ecommerce/keranjang/item/{item_id}/jumlah",
            data={"csrf_token": token, "qty": "2"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sql("SELECT qty FROM cart_items WHERE id = ?", (item_id,))[0][0], 1)
        page = self.client.get("/ecommerce/keranjang").get_data(as_text=True)
        self.assertIn("Jumlah melebihi stok", page)

    def test_checkout_mengurangi_stok_dan_menolak_bila_tidak_cukup(self):
        self.sql("UPDATE products SET stock = 2 WHERE id = 1")
        self.add_course_to_cart(qty=2)
        response = self.checkout_post()
        self.assertRegex(urlsplit(response.location).path, r"/ecommerce/pesanan/DKE-")
        self.assertEqual(self.sql("SELECT stock FROM products WHERE id = 1")[0][0], 0)
        self.sql("UPDATE products SET stock = 1 WHERE id = 3")
        self.sql("INSERT INTO cart_items (user_id, product_id, qty) VALUES (1, 3, 2)")
        blocked = self.checkout_post()
        self.assertEqual(urlsplit(blocked.location).path, "/ecommerce/keranjang")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 1)
        self.assertEqual(self.sql("SELECT stock FROM products WHERE id = 3")[0][0], 1)
        page = self.client.get(blocked.location).get_data(as_text=True)
        self.assertIn("Stok tidak cukup untuk: E-Book Flask", page)

    def test_product_detail_is_public_and_unknown_products_are_not_found(self):
        response = self.client.get("/ecommerce/produk/kursus-python")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Tentang produk", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/ecommerce/produk/tidak-ada").status_code, 404)

    def test_guest_add_redirects_to_login_then_back_to_same_product(self):
        detail = self.client.get("/ecommerce/produk/kursus-python").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', detail).group(1)
        response = self.client.post(
            "/ecommerce/keranjang/tambah/1",
            data={"csrf_token": token, "next": "/ecommerce/produk/kursus-python"},
        )
        query = parse_qs(urlsplit(response.location).query)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.location).path, "/infosys/login")
        self.assertEqual(query["next"], ["/ecommerce/produk/kursus-python"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 0)

        login_page = self.client.get(response.location).get_data(as_text=True)
        login_token = re.search(r'name="csrf_token" value="([^"]+)"', login_page).group(1)
        login = self.client.post(
            response.location,
            data={
                "csrf_token": login_token,
                "email": "demo@dke.test",
                "password": "Demo12345",
                "next": "/ecommerce/produk/kursus-python",
            },
        )
        self.assertEqual(urlsplit(login.location).path, "/ecommerce/produk/kursus-python")

    def test_guest_cart_requires_login_and_empty_cart_has_clear_state(self):
        response = self.client.get("/ecommerce/keranjang")
        self.assertEqual(urlsplit(response.location).path, "/infosys/login")
        self.login()
        response = self.client.get("/ecommerce/keranjang")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Keranjang masih kosong", html)
        self.assertRegex(html, r'<button type="button" class="btn btn--primary" disabled')

    def test_member_add_update_remove_and_live_totals(self):
        self.login()
        token = self.token()
        added = self.client.post(
            "/ecommerce/keranjang/tambah/1",
            data={"csrf_token": token, "next": "/ecommerce/produk/kursus-python"},
        )
        self.assertEqual(urlsplit(added.location).path, "/ecommerce/produk/kursus-python")
        self.client.post(
            "/ecommerce/keranjang/tambah/1",
            data={"csrf_token": token, "next": "/ecommerce/produk/kursus-python"},
        )
        header_html = self.client.get("/ecommerce/produk/kursus-python").get_data(as_text=True)
        self.assertRegex(header_html, r'data-cart-count[^>]*>2</span>')
        item_id = self.sql("SELECT id FROM cart_items WHERE user_id = 1")[0][0]
        response = self.client.post(
            f"/ecommerce/keranjang/item/{item_id}/jumlah",
            data={"csrf_token": token, "qty": "3"},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {
            "success": True,
            "qty": 3,
            "line_total": 450000,
            "subtotal": 450000,
            "total": 450000,
            "cart_count": 3,
        })

        response = self.client.post(
            f"/ecommerce/keranjang/item/{item_id}/hapus",
            data={"csrf_token": token},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.json["cart_count"], 0)
        self.assertEqual(response.json["subtotal"], 0)
        cart_html = self.client.get("/ecommerce/keranjang").get_data(as_text=True)
        self.assertIn("Keranjang masih kosong", cart_html)

    def test_plain_form_update_still_redirects_and_invalid_quantity_is_rejected(self):
        self.login()
        self.sql("INSERT INTO cart_items (user_id, product_id, qty) VALUES (1, 1, 1)")
        item_id = self.sql("SELECT id FROM cart_items WHERE user_id = 1")[0][0]
        token = self.token()
        invalid = self.client.post(
            f"/ecommerce/keranjang/item/{item_id}/jumlah",
            data={"csrf_token": token, "qty": "0"},
        )
        self.assertEqual(invalid.status_code, 302)
        self.assertEqual(self.sql("SELECT qty FROM cart_items WHERE id = ?", (item_id,))[0][0], 1)
        updated = self.client.post(
            f"/ecommerce/keranjang/item/{item_id}/jumlah",
            data={"csrf_token": token, "qty": "2"},
        )
        self.assertEqual(urlsplit(updated.location).path, "/ecommerce/keranjang")
        self.assertEqual(self.sql("SELECT qty FROM cart_items WHERE id = ?", (item_id,))[0][0], 2)

    def test_ecommerce_settings_prefill_checkout_and_checkout_creates_order(self):
        self.add_course_to_cart(qty=2)
        saved = self.save_ecommerce_settings(payment="e-wallet")
        self.assertEqual(urlsplit(saved.location).path, "/pengaturan/belanja")

        checkout = self.client.get("/ecommerce/checkout")
        html = checkout.get_data(as_text=True)
        self.assertEqual(checkout.status_code, 200)
        self.assertIn("Jl. Melati No. 10, Bandung", html)
        self.assertRegex(html, r'<input type="radio" name="payment_method" value="e-wallet"\s+checked')
        self.assertIn("Rp 300.000", html)

        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        response = self.client.post(
            "/ecommerce/checkout",
            data={
                "csrf_token": token,
                "address": "Jl. Melati No. 10, Bandung",
                "payment_method": "e-wallet",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertRegex(urlsplit(response.location).path, r"/ecommerce/pesanan/DKE-\d{8}-0001")
        order = self.sql("SELECT * FROM orders")
        self.assertEqual(len(order), 1)
        self.assertEqual(order[0][2], 1)
        self.assertEqual(order[0][3:8], (300000, "paid", "e-wallet", "Demo Pengguna", "Jl. Melati No. 10, Bandung"))
        self.assertEqual(self.sql("SELECT product_id, unit_price, qty FROM order_items"), [(1, 150000, 2)])
        self.assertEqual(self.sql("SELECT user_id, course_id, source, order_id FROM enrollments"), [(1, 1, "order", order[0][0])])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 0)
        self.assertEqual(self.sql("SELECT module_key, message FROM notifications")[0][0], "ecommerce")
        self.assertEqual(self.sql("SELECT action FROM activity_logs WHERE action = 'checkout'")[0][0], "checkout")
        confirmation = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("Pesanan berhasil dibuat", confirmation)
        self.assertIn("DKE-", confirmation)
        self.assertEqual(self.client.get("/ecommerce/pesanan").status_code, 200)

    def test_checkout_requires_address_and_a_supported_payment_method(self):
        self.add_course_to_cart()
        self.login()
        token = self.token(path="/ecommerce/checkout")
        response = self.client.post(
            "/ecommerce/checkout",
            data={"csrf_token": token, "address": "", "payment_method": "cash"},
        )
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn("Alamat penerima belum diisi", html)
        self.assertIn("Pilih metode pembayaran simulasi", html)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 1)

    def test_checkout_failure_rolls_back_order_enrollment_cart_notification_and_log(self):
        self.add_course_to_cart(qty=2)
        self.save_ecommerce_settings()
        before_stock = self.sql("SELECT stock FROM products WHERE id = 1")[0][0]
        self.sql(
            "CREATE TRIGGER fail_checkout_log BEFORE INSERT ON activity_logs "
            "WHEN NEW.action = 'checkout' "
            "BEGIN SELECT RAISE(ABORT, 'simulated activity log failure'); END"
        )
        token = self.token(path="/ecommerce/checkout")
        response = self.client.post(
            "/ecommerce/checkout",
            data={
                "csrf_token": token,
                "address": "Jl. Melati No. 10, Bandung",
                "payment_method": "transfer",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Pembayaran simulasi belum berhasil", response.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM order_items")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM enrollments")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM notifications")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity_logs WHERE action = 'checkout'")[0][0], 0)
        self.assertEqual(self.sql("SELECT product_id, qty FROM cart_items"), [(1, 2)])
        self.assertEqual(self.sql("SELECT stock FROM products WHERE id = 1")[0][0], before_stock)


    # ---- Kursus yang sudah dimiliki ----
    def own_course(self, source="order"):
        self.sql(
            "INSERT INTO enrollments (user_id, course_id, source) VALUES (1, 1, ?)",
            (source,),
        )

    def add_post(self, product_id=1):
        token = self.token()
        return self.client.post(
            f"/ecommerce/keranjang/tambah/{product_id}",
            data={"csrf_token": token, "next": "/ecommerce/produk/kursus-python"},
        )

    def checkout_post(self):
        self.save_ecommerce_settings()
        token = self.token(path="/ecommerce/keranjang")
        return self.client.post(
            "/ecommerce/checkout",
            data={
                "csrf_token": token,
                "address": "Jl. Melati No. 10, Bandung",
                "payment_method": "transfer",
            },
        )

    def test_owned_course_cannot_be_added_to_cart(self):
        self.login()
        self.own_course()
        response = self.add_post(1)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.location).path, "/ecommerce/produk/kursus-python")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 0)
        page = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("Anda sudah memiliki kursus ini", page)

    def test_course_from_free_enrollment_also_counts_as_owned(self):
        self.login()
        self.own_course(source="free")
        self.add_post(1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 0)

    def test_owned_course_in_cart_blocks_checkout_without_order(self):
        self.login()
        self.add_course_to_cart()
        self.own_course()
        response = self.checkout_post()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.location).path, "/ecommerce/keranjang")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM order_items")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 1)
        page = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("Kursus berikut sudah Anda miliki: Kursus Dasar Python", page)

    def test_owned_check_runs_inside_checkout_transaction(self):
        """Kursus didapat setelah halaman checkout dibuka: POST tetap ditolak."""
        self.login()
        self.add_course_to_cart()
        self.save_ecommerce_settings()
        token = self.token(path="/ecommerce/checkout")
        self.own_course()
        response = self.client.post(
            "/ecommerce/checkout",
            data={"csrf_token": token, "address": "Jl. Melati", "payment_method": "transfer"},
        )
        self.assertEqual(urlsplit(response.location).path, "/ecommerce/keranjang")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 1)

    def test_product_and_cart_pages_show_owned_label_instead_of_buy_button(self):
        self.login()
        self.add_course_to_cart()
        self.own_course()
        product = self.client.get("/ecommerce/produk/kursus-python").get_data(as_text=True)
        self.assertIn("Sudah dimiliki", product)
        self.assertNotIn("Tambah ke keranjang", product)
        catalog = self.client.get("/ecommerce/?q=Python").get_data(as_text=True)
        self.assertIn("Sudah dimiliki", catalog)
        self.assertNotIn("Tambah ke keranjang", catalog)
        cart = self.client.get("/ecommerce/keranjang").get_data(as_text=True)
        self.assertIn("Sudah dimiliki", cart)
        self.assertNotIn("Lanjut bayar</a>", cart)
        other = self.client.get("/ecommerce/produk/kursus-sql").get_data(as_text=True)
        self.assertIn("Tambah ke keranjang", other)

    def test_non_course_products_can_still_be_bought_repeatedly(self):
        self.login()
        self.save_ecommerce_settings()
        for _ in range(2):
            self.add_post(3)
            response = self.checkout_post()
            self.assertRegex(urlsplit(response.location).path, r"/ecommerce/pesanan/DKE-")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 2)
        page = self.client.get("/ecommerce/produk/ebook-flask").get_data(as_text=True)
        self.assertIn("Tambah ke keranjang", page)

    def test_buying_unowned_course_creates_one_order_and_one_enrollment(self):
        self.login()
        self.add_post(1)
        response = self.checkout_post()
        self.assertRegex(urlsplit(response.location).path, r"/ecommerce/pesanan/DKE-")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders")[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM enrollments")[0][0], 1)
        self.add_post(1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM cart_items")[0][0], 0)

    def test_status_pesanan_berubah_dan_faktur_hanya_milik_sendiri(self):
        self.login()
        self.sql(
            "INSERT INTO orders (id, order_code, user_id, total, status, payment_method, recipient_name, address) "
            "VALUES (1, 'DKE-20261101-0001', 1, 79000, 'pending', 'transfer', 'Demo Pengguna', 'Jl. Melati')"
        )
        self.sql("INSERT INTO order_items (order_id, product_id, unit_price, qty) VALUES (1, 1, 79000, 1)")
        self.sql("INSERT INTO users (id, full_name, email, password_hash) VALUES (2, 'Budi', 'budi@dke.test', 'x')")
        self.sql(
            "INSERT INTO orders (id, order_code, user_id, total, status, payment_method, recipient_name, address) "
            "VALUES (2, 'DKE-20261101-0002', 2, 999000, 'paid', 'transfer', 'Budi', 'Alamat Budi')"
        )
        detail = self.client.get("/ecommerce/pesanan/DKE-20261101-0001").get_data(as_text=True)
        self.assertIn('data-order-status="pending"', detail)
        self.assertIn("Menunggu", detail)
        self.assertIn('data-order-advance="paid"', detail)
        self.assertNotIn("Unduh faktur PDF", detail)
        token = re.search(r'name="csrf_token" value="([^"]+)"', detail).group(1)
        self.client.post("/ecommerce/pesanan/DKE-20261101-0001/status", data={"csrf_token": "salah"})
        self.assertEqual(self.sql("SELECT status FROM orders WHERE id = 1")[0][0], "pending")
        paid = self.client.post("/ecommerce/pesanan/DKE-20261101-0001/status", data={"csrf_token": token})
        self.assertEqual(paid.status_code, 302)
        self.assertEqual(self.sql("SELECT status FROM orders WHERE id = 1")[0][0], "paid")
        self.assertEqual(self.sql("SELECT user_id, course_id, source FROM enrollments"), [(1, 1, "order")])
        page = self.client.get("/ecommerce/pesanan/DKE-20261101-0001").get_data(as_text=True)
        self.assertIn('data-order-status="paid"', page)
        self.assertIn("Lunas", page)
        self.assertIn("Unduh faktur PDF", page)
        pdf = self.client.get("/ecommerce/pesanan/DKE-20261101-0001/faktur")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.mimetype, "application/pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        self.assertIn(b"DKE-20261101-0001", pdf.data)
        self.assertIn(b"Rp 79.000", pdf.data)
        self.assertNotIn(b"999000", pdf.data)
        self.assertNotIn(b"Alamat Budi", pdf.data)
        self.assertIn('filename="faktur-DKE-20261101-0001.pdf"', pdf.headers["Content-Disposition"])
        self.assertEqual(pdf.headers["Cache-Control"], "no-store")
        self.assertEqual(self.client.get("/ecommerce/pesanan/DKE-20261101-0002/faktur").status_code, 404)
        self.assertEqual(
            self.client.post("/ecommerce/pesanan/DKE-20261101-0002/status", data={"csrf_token": token}).status_code,
            404,
        )
        self.assertEqual(self.sql("SELECT status FROM orders WHERE id = 2")[0][0], "paid")
        done = self.client.post("/ecommerce/pesanan/DKE-20261101-0001/status", data={"csrf_token": token})
        self.assertEqual(self.sql("SELECT status FROM orders WHERE id = 1")[0][0], "completed")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM enrollments")[0][0], 1)
        finished = self.client.get("/ecommerce/pesanan/DKE-20261101-0001").get_data(as_text=True)
        self.assertIn('data-order-status="completed"', finished)
        self.assertIn("Selesai", finished)
        self.assertIn("Unduh faktur PDF", finished)
        self.assertNotIn("data-order-advance", finished)
        closed = self.client.post("/ecommerce/pesanan/DKE-20261101-0001/status", data={"csrf_token": token})
        self.assertEqual(closed.status_code, 302)
        self.assertEqual(self.sql("SELECT status FROM orders WHERE id = 1")[0][0], "completed")


if __name__ == "__main__":
    unittest.main()
