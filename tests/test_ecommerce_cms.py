"""Tes CMS produk E-Commerce dan alur moderasi publikasi."""
import os
import re
import shutil
import sqlite3
import struct
import tempfile
import unittest
import zlib
from io import BytesIO
from urllib.parse import urlsplit

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRODUCT_FORM = {
    "name": "Produk Buatan Kreator",
    "description": "Deskripsi produk yang cukup jelas.",
    "category_id": "1",
    "product_type": "ebook",
    "price": "25000",
}


def png_bytes():
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"\x00\x10\x20\x30"
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


class EcommerceCmsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            conn.executescript(schema.read())
        password = generate_password_hash("Passw0rd!x")
        conn.executemany(
            "INSERT INTO users (id, full_name, email, password_hash, role, can_edit_content) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                (1, "Kreator", "creator@dke.test", password, "member", 1),
                (2, "Editor Lain", "other@dke.test", password, "member", 1),
                (3, "Member", "member@dke.test", password, "member", 0),
                (4, "Admin", "admin@dke.test", password, "admin", 0),
            ),
        )
        conn.executemany(
            "INSERT INTO creator_permissions (user_id, module_key) VALUES (?, 'ecommerce')",
            ((user_id,) for user_id in (1, 2)),
        )
        conn.execute(
            "INSERT INTO categories (id, module_key, name, slug) "
            "VALUES (1, 'ecommerce', 'E-Book', 'e-book')"
        )
        conn.commit()
        conn.close()
        self.app = create_app({
            "TESTING": True,
            "DATABASE": self.db_path,
            "SECRET_KEY": "test",
            "UPLOAD_FOLDER": os.path.join(self.tmp, "uploads"),
        })
        self.clients = {user_id: self.login(user_id) for user_id in (1, 2, 3, 4)}
        self.creator = self.clients[1]
        self.admin = self.clients[4]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self, user_id):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user_id
        return client

    def sql(self, statement, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            result = conn.execute(statement, params).fetchall()
            conn.commit()
            return result
        finally:
            conn.close()

    @staticmethod
    def token(client, path):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def create_product(self, client=None, action="save", extra=None):
        client = client or self.creator
        data = {"csrf_token": self.token(client, "/ecommerce/kreator/produk/baru"),
                **PRODUCT_FORM, "action": action}
        data.update(extra or {})
        return client.post("/ecommerce/kreator/produk/baru", data=data)

    def product_id(self):
        return self.sql("SELECT id FROM products ORDER BY id DESC LIMIT 1")[0][0]

    def submit_existing(self, product_id):
        path = f"/ecommerce/kreator/produk/{product_id}/sunting"
        data = {
            "csrf_token": self.token(self.creator, path),
            **PRODUCT_FORM,
            "action": "submit",
        }
        return self.creator.post(path, data=data)

    def review(self, product_id, action, reason=""):
        data = {
            "csrf_token": self.token(self.admin, "/ecommerce/admin/produk"),
            "action": action,
            "rejection_reason": reason,
        }
        return self.admin.post(f"/ecommerce/admin/produk/{product_id}", data=data)

    def test_logged_in_member_can_create_but_only_owner_or_admin_can_edit(self):
        self.assertEqual(self.clients[3].get("/ecommerce/kreator/produk").status_code, 200)
        self.assertEqual(self.create_product(self.clients[3]).status_code, 302)
        member_product_id = self.product_id()
        self.assertEqual(self.sql("SELECT creator_id FROM products WHERE id = ?", (member_product_id,)),
                         [(3,)])
        self.assertEqual(
            self.clients[1].get(f"/ecommerce/kreator/produk/{member_product_id}/sunting").status_code,
            404,
        )
        self.assertEqual(
            self.admin.get(f"/ecommerce/kreator/produk/{member_product_id}/sunting").status_code,
            200,
        )

        self.assertEqual(self.create_product().status_code, 302)
        product_id = self.product_id()
        self.assertEqual(
            self.clients[2].get(f"/ecommerce/kreator/produk/{product_id}/sunting").status_code,
            404,
        )
        member_publish = self.create_product(self.clients[3], action="publish")
        self.assertEqual(member_publish.status_code, 302)
        member_product_id = self.product_id()
        self.assertEqual(
            self.sql(
                "SELECT publication_status, is_active FROM products WHERE id = ?",
                (member_product_id,),
            ),
            [("approved", 1)],
        )
        member_slug = self.sql("SELECT slug FROM products WHERE id = ?", (member_product_id,))[0][0]
        self.assertEqual(
            self.clients[3].get(f"/ecommerce/produk/{member_slug}").status_code, 200
        )
        self.assertEqual(
            self.admin.get(f"/ecommerce/kreator/produk/{product_id}/sunting").status_code,
            200,
        )

    def test_draft_then_publish_controls_public_visibility(self):
        self.assertEqual(self.create_product().status_code, 302)
        product_id = self.product_id()
        slug = self.sql("SELECT slug FROM products WHERE id = ?", (product_id,))[0][0]
        self.assertEqual(self.sql("SELECT publication_status, is_active FROM products WHERE id = ?",
                                  (product_id,)), [("draft", 0)])
        self.assertEqual(self.creator.get(f"/ecommerce/produk/{slug}").status_code, 404)
        self.assertNotIn("Produk Buatan Kreator",
                         self.creator.get("/ecommerce/?q=Produk+Buatan").get_data(as_text=True))

        self.assertEqual(self.submit_existing(product_id).status_code, 302)
        self.assertEqual(self.sql("SELECT publication_status, is_active FROM products WHERE id = ?",
                                  (product_id,)), [("approved", 1)])
        self.assertEqual(self.creator.get(f"/ecommerce/produk/{slug}").status_code, 200)
        self.assertIn("Produk Buatan Kreator",
                      self.creator.get("/ecommerce/?q=Produk+Buatan").get_data(as_text=True))

    def test_all_members_see_product_management_and_cannot_attach_product_to_foreign_course(self):
        response = self.clients[3].get("/ecommerce/")
        self.assertIn("Kelola Produk", response.get_data(as_text=True))
        self.sql(
            "INSERT INTO courses (id, title, slug, creator_id, publication_status, is_published) "
            "VALUES (1, 'Kelas pemilik lain', 'kelas-pemilik-lain', 1, 'approved', 1)"
        )
        response = self.create_product(
            self.clients[2], action="publish",
            extra=dict(PRODUCT_FORM, product_type="course", course_id="1"),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM products"), [(0,)])

        owner_product = self.create_product(
            self.clients[1], action="publish",
            extra=dict(PRODUCT_FORM, product_type="course", course_id="1"),
        )
        self.assertEqual(owner_product.status_code, 302)
        product_id = self.product_id()
        self.assertEqual(
            self.sql("SELECT publication_status, is_active FROM products WHERE id = ?", (product_id,)),
            [("approved", 1)],
        )
        self.assertEqual(
            self.clients[2].get(f"/ecommerce/kreator/produk/{product_id}/sunting").status_code,
            404,
        )

    def test_thumbnail_and_gallery_upload_validation(self):
        bad = self.create_product(extra={
            "thumbnail": (BytesIO(b"not an image"), "fake.png"),
        })
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM products")[0][0], 0)

        saved = self.create_product(extra={
            "thumbnail": (BytesIO(png_bytes()), "cover.png"),
            "gallery": [(BytesIO(png_bytes()), "detail.png")],
        })
        self.assertEqual(saved.status_code, 302)
        product_id = self.product_id()
        self.assertTrue(self.sql("SELECT image_url FROM products WHERE id = ?", (product_id,))[0][0])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM product_images WHERE product_id = ?",
                                  (product_id,))[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM media_files WHERE owner_id = 1")[0][0], 2)

    def test_creator_sets_stock_and_blank_stock_uses_default(self):
        created = self.create_product(action="publish", extra={"stock": "4"})
        self.assertEqual(created.status_code, 302)
        product_id = self.product_id()
        self.assertEqual(self.sql("SELECT stock FROM products WHERE id = ?", (product_id,)), [(4,)])
        path = f"/ecommerce/kreator/produk/{product_id}/sunting"
        form = self.creator.get(path).get_data(as_text=True)
        self.assertIn('name="stock"', form)
        self.assertIn('value="4"', form)
        saved = self.creator.post(path, data={
            "csrf_token": self.token(self.creator, path),
            **PRODUCT_FORM,
            "stock": "7",
            "action": "save",
        })
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(self.sql("SELECT stock FROM products WHERE id = ?", (product_id,)), [(7,)])
        defaulted = self.create_product(action="save")
        self.assertEqual(self.sql("SELECT stock FROM products WHERE id = ?", (self.product_id(),)), [(10,)])
        rejected = self.create_product(extra={"stock": "-1"})
        self.assertEqual(rejected.status_code, 400)
        self.assertIn("Stok harus berupa angka", rejected.get_data(as_text=True))

    def test_invalid_price_and_extremely_long_course_id_are_rejected(self):
        invalid_price = dict(PRODUCT_FORM, price="-1")
        response = self.create_product(extra=invalid_price)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM products")[0][0], 0)

        data = dict(PRODUCT_FORM, product_type="course", course_id="9" * 5000)
        response = self.create_product(extra=data)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM products")[0][0], 0)

    def test_published_course_product_checkout_still_enrolls(self):
        self.sql(
            "INSERT INTO courses (id, title, slug, creator_id, publication_status) "
            "VALUES (1, 'Kursus Uji', 'kursus-uji', 1, 'approved')"
        )
        self.sql("UPDATE courses SET is_published = 1 WHERE id = 1")
        course_form = dict(PRODUCT_FORM, product_type="course", course_id="1")
        submitted = self.create_product(action="publish", extra=course_form)
        self.assertEqual(submitted.status_code, 302)
        product_id = self.product_id()
        self.assertEqual(self.sql("SELECT publication_status, is_active FROM products WHERE id = ?",
                                  (product_id,)), [("approved", 1)])
        slug = self.sql("SELECT slug FROM products WHERE id = ?", (product_id,))[0][0]
        product_page = self.creator.get(f"/ecommerce/produk/{slug}").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', product_page).group(1)
        self.creator.post(f"/ecommerce/keranjang/tambah/{product_id}",
                          data={"csrf_token": token, "next": f"/ecommerce/produk/{slug}"})
        checkout_html = self.creator.get("/ecommerce/checkout").get_data(as_text=True)
        checkout_token = re.search(r'name="csrf_token" value="([^"]+)"', checkout_html).group(1)
        response = self.creator.post(
            "/ecommerce/checkout",
            data={"csrf_token": checkout_token, "address": "Alamat Uji", "payment_method": "transfer"},
        )
        self.assertRegex(urlsplit(response.location).path, r"/ecommerce/pesanan/DKE-")
        self.assertEqual(self.sql("SELECT user_id, course_id, source FROM enrollments"),
                         [(1, 1, "order")])


if __name__ == "__main__":
    unittest.main()
