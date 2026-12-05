"""Tests for creator-owned E-Learning classes and moderation workflow."""
import os
import shutil
import sqlite3
import io
import re
import struct
import tempfile
import unittest
import zlib
from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _png():
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"IEND", b""))


class ElearningCmsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            conn.executescript(schema.read())
        conn.executemany(
            "INSERT INTO users (id, full_name, email, password_hash, role) VALUES (?, ?, ?, ?, ?)",
            ((1, "Kreator Satu", "satu@dke.test", generate_password_hash("Satu12345"), "member"),
             (2, "Kreator Dua", "dua@dke.test", generate_password_hash("Dua12345"), "member"),
             (3, "Admin", "admin@dke.test", generate_password_hash("Admin12345"), "admin"),
             (4, "Pembeli", "beli@dke.test", generate_password_hash("Beli12345"), "member")),
        )
        conn.executemany(
            "INSERT INTO creator_permissions (user_id, module_key) VALUES (?, 'elearning')",
            ((user_id,) for user_id in (1, 2)),
        )
        conn.execute(
            "INSERT INTO categories (id, module_key, name, slug) VALUES (1, 'elearning', 'Pemrograman', 'pemrograman')"
        )
        conn.commit()
        conn.close()
        self.app = create_app({
            "TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test",
            "UPLOAD_FOLDER": os.path.join(self.tmp, "uploads"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sql(self, statement, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(statement, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def login(self, user_id=1):
        with self.client.session_transaction() as session:
            session["user_id"] = user_id

    def token(self, path="/elearning/kreator/kelas"):
        response = self.client.get(path)
        return re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True)).group(1)

    def create_course(self, price=250000, image=False):
        self.login(1)
        token = self.token("/elearning/kreator/kelas/baru")
        data = {
            "csrf_token": token, "title": "Kelas CMS Uji", "description": "Materi yang lengkap.",
            "category_id": "1", "level": "pemula", "price": str(price), "action": "save",
        }
        if image:
            data["thumbnail"] = (io.BytesIO(_png()), "cover.png")
        response = self.client.post("/elearning/kreator/kelas/baru", data=data)
        self.assertEqual(response.status_code, 302)
        return self.sql("SELECT id FROM courses WHERE creator_id = 1 ORDER BY id DESC LIMIT 1")[0][0]

    def add_lesson(self, course_id, title, image=False):
        token = self.token(f"/elearning/kreator/kelas/{course_id}/sunting")
        data = {
            "csrf_token": token, "title": title, "content_body": "Isi materi " + title,
            "duration_min": "12",
        }
        if image:
            data["image"] = (io.BytesIO(_png()), "materi.png")
        return self.client.post(f"/elearning/kreator/kelas/{course_id}/materi/baru", data=data)

    def test_member_login_tanpa_izin_dapat_membuat_kelas(self):
        self.login(4)
        for path in ("/elearning/kreator/kelas", "/elearning/kreator/kelas/baru"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        response = self.client.post("/elearning/kreator/kelas/baru", data={
            "csrf_token": self.token("/elearning/kreator/kelas/baru"),
            "title": "Kelas oleh Member",
            "description": "Materi yang lengkap.",
            "category_id": "1",
            "level": "pemula",
            "price": "0",
            "action": "save",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sql("SELECT creator_id FROM courses WHERE title = 'Kelas oleh Member'"), [(4,)])

    def test_admin_bisa_mengelola_kelas_milik_kreator_lain(self):
        course_id = self.create_course()
        self.login(3)
        page = self.client.get(f"/elearning/kreator/kelas/{course_id}/sunting")
        self.assertEqual(page.status_code, 200)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.get_data(as_text=True)).group(1)
        response = self.client.post(f"/elearning/kreator/kelas/{course_id}/sunting", data={
            "csrf_token": token, "title": "Kelas Dikelola Admin", "description": "Materi yang lengkap.",
            "category_id": "1", "level": "pemula", "price": "250000", "action": "save",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sql("SELECT title, creator_id FROM courses WHERE id = ?", (course_id,)),
                         [("Kelas Dikelola Admin", 1)])

    def submit_course(self, course_id):
        token = self.token(f"/elearning/kreator/kelas/{course_id}/sunting")
        return self.client.post(
            f"/elearning/kreator/kelas/{course_id}/sunting",
            data={
                "csrf_token": token, "title": "Kelas CMS Uji", "description": "Materi yang lengkap.",
                "category_id": "1", "level": "pemula", "price": str(
                    self.sql("SELECT price FROM products WHERE course_id = ?", (course_id,))[0][0]
                ), "action": "submit",
            },
        )

    def test_creator_can_make_draft_add_image_materials_and_order_them(self):
        course_id = self.create_course(image=True)
        self.add_lesson(course_id, "Materi Pertama", image=True)
        self.add_lesson(course_id, "Materi Kedua")
        lesson_ids = dict(self.sql("SELECT title, id FROM lessons WHERE course_id = ?", (course_id,)))
        token = self.token(f"/elearning/kreator/kelas/{course_id}/sunting")
        moved = self.client.post(
            f"/elearning/kreator/kelas/{course_id}/materi/{lesson_ids['Materi Kedua']}/geser/up",
            data={"csrf_token": token},
        )
        self.assertEqual(moved.status_code, 302)
        self.assertEqual(
            self.sql("SELECT title FROM lessons WHERE course_id = ? ORDER BY order_no", (course_id,)),
            [("Materi Kedua",), ("Materi Pertama",)],
        )
        self.assertEqual(
            self.sql("SELECT publication_status, is_published FROM courses WHERE id = ?", (course_id,)),
            [("draft", 0)],
        )
        self.assertEqual(self.sql("SELECT is_active, price FROM products WHERE course_id = ?", (course_id,)),
                         [(0, 250000)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM media_files")[0][0], 2)
        thumbnail_url = self.sql("SELECT thumbnail_url FROM courses WHERE id = ?", (course_id,))[0][0]
        image_response = self.client.get(thumbnail_url)
        self.assertEqual(image_response.status_code, 200)
        image_response.close()
        self.assertTrue(self.sql("SELECT image_url FROM lessons WHERE course_id = ? AND title = 'Materi Pertama'",
                                 (course_id,))[0][0])
        self.assertNotIn("Kelas CMS Uji", self.client.get("/elearning/").get_data(as_text=True))

        self.login(2)
        self.assertEqual(self.client.get(f"/elearning/kreator/kelas/{course_id}/sunting").status_code, 404)

    def test_rejection_resubmission_approval_and_checkout(self):
        course_id = self.create_course()
        self.login(1)
        no_lessons = self.submit_course(course_id)
        self.assertEqual(no_lessons.status_code, 400)
        self.assertEqual(self.sql("SELECT publication_status FROM courses WHERE id = ?", (course_id,)),
                         [("draft",)])
        self.add_lesson(course_id, "Materi Satu")
        self.assertEqual(self.submit_course(course_id).status_code, 302)
        self.assertEqual(
            self.sql("SELECT publication_status, is_published FROM courses WHERE id = ?", (course_id,)),
            [("pending", 0)],
        )
        self.login(3)
        review_page = self.client.get("/elearning/admin/persetujuan").get_data(as_text=True)
        self.assertIn("Kelas CMS Uji", review_page)
        self.assertIn("Materi Satu", review_page)
        token = self.token("/elearning/admin/persetujuan")
        self.client.post(f"/elearning/admin/persetujuan/{course_id}", data={
            "csrf_token": token, "action": "reject", "rejection_reason": "Lengkapi contoh materi.",
        })
        self.assertEqual(self.sql("SELECT publication_status FROM courses WHERE id = ?", (course_id,)),
                         [("rejected",)])

        self.login(1)
        self.assertIn("Lengkapi contoh materi.", self.client.get("/elearning/kreator/kelas").get_data(as_text=True))
        self.assertEqual(self.submit_course(course_id).status_code, 302)
        self.login(3)
        token = self.token("/elearning/admin/persetujuan")
        approved = self.client.post(f"/elearning/admin/persetujuan/{course_id}", data={
            "csrf_token": token, "action": "approve",
        })
        self.assertEqual(approved.status_code, 302)
        self.assertEqual(
            self.sql("SELECT publication_status, is_published FROM courses WHERE id = ?", (course_id,)),
            [("approved", 1)],
        )
        self.assertEqual(self.sql("SELECT is_active FROM products WHERE course_id = ?", (course_id,)), [(1,)])
        self.assertIn("Kelas CMS Uji", self.client.get("/elearning/").get_data(as_text=True))

        product_id = self.sql("SELECT id FROM products WHERE course_id = ?", (course_id,))[0][0]
        self.sql("INSERT INTO cart_items (user_id, product_id, qty) VALUES (4, ?, 1)", (product_id,))
        self.login(4)
        checkout_html = self.client.get("/ecommerce/checkout").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', checkout_html).group(1)
        checkout = self.client.post("/ecommerce/checkout", data={
            "csrf_token": token, "address": "Jl. Uji 1", "payment_method": "transfer",
        })
        self.assertEqual(checkout.status_code, 302)
        self.assertEqual(self.sql("SELECT source FROM enrollments WHERE user_id = 4 AND course_id = ?",
                                  (course_id,)), [("order",)])

    def test_approved_free_course_still_uses_free_enrollment(self):
        course_id = self.create_course(price=0)
        self.add_lesson(course_id, "Bacaan Gratis")
        self.submit_course(course_id)
        self.login(3)
        self.client.post(f"/elearning/admin/persetujuan/{course_id}", data={
            "csrf_token": self.token("/elearning/admin/persetujuan"), "action": "approve",
        })
        self.login(1)
        detail = self.client.get(f"/elearning/kelas/{course_id}").get_data(as_text=True)
        self.assertIn("Ikuti kelas gratis", detail)
        self.assertEqual(self.client.post(
            f"/elearning/kelas/{course_id}/daftar",
            data={"csrf_token": self.token(f"/elearning/kelas/{course_id}")},
        ).status_code, 302)
        self.assertEqual(self.sql("SELECT source FROM enrollments WHERE user_id = 1 AND course_id = ?",
                                  (course_id,)), [("free",)])
        self.assertEqual(self.sql("SELECT is_active FROM products WHERE course_id = ?", (course_id,)), [(0,)])


if __name__ == "__main__":
    unittest.main()
