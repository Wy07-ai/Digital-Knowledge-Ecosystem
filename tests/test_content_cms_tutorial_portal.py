"""Tes CMS E-Tutorial dan Portal dengan Editor Konten Terpadu."""
import os
import re
import shutil
import sqlite3
import struct
import tempfile
import unittest
import zlib
from io import BytesIO

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def png_bytes():
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"\x00\x20\x40\x60"
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


class ContentCmsTests(unittest.TestCase):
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
                (1, "Kreator Satu", "satu@dke.test", password, "member", 1),
                (2, "Kreator Dua", "dua@dke.test", password, "member", 1),
                (3, "Member", "member@dke.test", password, "member", 0),
                (4, "Admin", "admin@dke.test", password, "admin", 0),
            ),
        )
        conn.executemany(
            "INSERT INTO creator_permissions (user_id, module_key) VALUES (?, ?)",
            ((user_id, module_key) for user_id in (1, 2) for module_key in ("etutorial", "portal")),
        )
        conn.executemany(
            "INSERT INTO categories (id, module_key, name, slug) VALUES (?, ?, ?, ?)",
            (
                (1, "etutorial", "Python", "python"),
                (2, "portal", "Teknologi", "teknologi"),
            ),
        )
        conn.commit()
        conn.close()
        self.app = create_app({
            "TESTING": True,
            "DATABASE": self.db_path,
            "SECRET_KEY": "test",
            "UPLOAD_FOLDER": os.path.join(self.tmp, "uploads"),
        })
        self.clients = {uid: self.login(uid) for uid in (1, 2, 3, 4)}
        self.creator = self.clients[1]
        self.other = self.clients[2]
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
            rows = conn.execute(statement, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    @staticmethod
    def token(client, path):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def upload(self, client, path, filename="content.png"):
        token = self.token(client, path)
        response = client.post(
            "/konten/api/unggah",
            data={"file": (BytesIO(png_bytes()), filename)},
            headers={"Accept": "application/json", "X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.json["url"]

    def test_tutorial_draft_step_editor_reorder_approval_bookmark_and_owner_access(self):
        self.assertEqual(self.clients[3].get("/etutorial/kreator/tutorial").status_code, 200)
        form_path = "/etutorial/kreator/tutorial/baru"
        response = self.creator.post(
            form_path,
            data={
                "csrf_token": self.token(self.creator, form_path),
                "title": "Tutorial CMS Unik",
                "summary": "Panduan singkat.",
                "category_id": "1",
                "difficulty": "mudah",
                "est_minutes": "10",
                "action": "save",
                "thumbnail": (BytesIO(png_bytes()), "cover.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        tutorial_id = self.sql("SELECT id FROM tutorials WHERE title = 'Tutorial CMS Unik'")[0][0]
        slug = self.sql("SELECT slug FROM tutorials WHERE id = ?", (tutorial_id,))[0][0]
        image_url = self.sql("SELECT cover_url FROM tutorials WHERE id = ?", (tutorial_id,))[0][0]
        self.assertEqual(self.sql("SELECT publication_status, creator_id FROM tutorials WHERE id = ?",
                                  (tutorial_id,)), [("draft", 1)])
        self.assertEqual(self.creator.get(f"/etutorial/tutorial/{slug}").status_code, 404)
        self.assertNotIn(f"/etutorial/tutorial/{slug}",
                         self.creator.get("/cari?q=Tutorial+CMS+Unik").get_data(as_text=True))
        self.assertEqual(
            self.other.get(f"/etutorial/kreator/tutorial/{tutorial_id}/sunting").status_code, 404
        )

        first_path = f"/etutorial/kreator/tutorial/{tutorial_id}/langkah/baru"
        self.creator.post(first_path, data={
            "csrf_token": self.token(self.creator, first_path),
            "title": "Langkah Satu",
            "body_html": "<p>Urutan pertama</p>",
            "code_snippet": "print('first')",
            "code_language": "python",
        })
        second_path = f"/etutorial/kreator/tutorial/{tutorial_id}/langkah/baru"
        second_image = self.upload(self.creator, second_path, "step.png")
        self.creator.post(second_path, data={
            "csrf_token": self.token(self.creator, second_path),
            "title": "Langkah Dua",
            "body_html": f'<p>Urutan kedua</p><img src="{second_image}" alt="Diagram">',
            "code_snippet": "",
            "code_language": "",
        })
        step_ids = self.sql(
            "SELECT id FROM tutorial_steps WHERE tutorial_id = ? ORDER BY step_no", (tutorial_id,)
        )
        edit_path = f"/etutorial/kreator/tutorial/{tutorial_id}/sunting"
        self.creator.post(
            f"/etutorial/kreator/tutorial/{tutorial_id}/langkah/{step_ids[1][0]}/geser/naik",
            data={"csrf_token": self.token(self.creator, edit_path)},
        )
        self.assertEqual(self.sql(
            "SELECT title, step_no FROM tutorial_steps WHERE tutorial_id = ? ORDER BY step_no",
            (tutorial_id,),
        ), [("Langkah Dua", 1), ("Langkah Satu", 2)])

        edit_data = {
            "csrf_token": self.token(self.creator, edit_path),
            "title": "Tutorial CMS Unik",
            "summary": "Panduan singkat.",
            "category_id": "1",
            "difficulty": "mudah",
            "est_minutes": "10",
            "action": "submit",
        }
        response = self.creator.post(edit_path, data=edit_data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sql("SELECT publication_status FROM tutorials WHERE id = ?", (tutorial_id,)),
                         [("pending",)])
        review_path = "/etutorial/admin/tutorial"
        review_token = self.token(self.admin, review_path)
        response = self.admin.post(
            f"/etutorial/admin/tutorial/{tutorial_id}",
            data={"csrf_token": review_token, "action": "approve"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.sql("SELECT publication_status FROM tutorials WHERE id = ?", (tutorial_id,)),
                         [("approved",)])
        public = self.creator.get(f"/etutorial/tutorial/{slug}").get_data(as_text=True)
        self.assertLess(public.index("Langkah Dua"), public.index("Langkah Satu"))
        self.assertIn(second_image, public)
        self.assertIn(image_url, public)

        bookmark_page = self.creator.get(f"/etutorial/tutorial/{slug}").get_data(as_text=True)
        bookmark_token = re.search(r'name="csrf_token" value="([^"]+)"', bookmark_page).group(1)
        saved = self.creator.post(
            f"/etutorial/tutorial/{slug}/simpan",
            data={"csrf_token": bookmark_token, "action": "add"},
        )
        self.assertEqual(saved.status_code, 302)
        self.assertIn("Tutorial CMS Unik", self.creator.get("/etutorial/tersimpan").get_data(as_text=True))

        response = self.creator.post(edit_path, data={
            **edit_data,
            "csrf_token": self.token(self.creator, edit_path),
            "action": "save",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.creator.get(f"/etutorial/tutorial/{slug}").status_code, 404)

    def test_article_submission_rejection_resubmission_approval_and_public_filter(self):
        self.assertEqual(self.clients[3].get("/portal/kreator/artikel").status_code, 200)
        form_path = "/portal/kreator/artikel/baru"
        image_url = self.upload(self.creator, form_path, "article.png")
        response = self.creator.post(
            form_path,
            data={
                "csrf_token": self.token(self.creator, form_path),
                "title": "Artikel CMS Unik",
                "excerpt": "Ringkasan artikel CMS.",
                "category_id": "2",
                "body_html": f'<h2>Isi artikel</h2><p>Konten portal.</p><img src="{image_url}" alt="Ilustrasi">',
                "action": "submit",
                "thumbnail": (BytesIO(png_bytes()), "article-cover.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        article_id = self.sql("SELECT id FROM articles WHERE title = 'Artikel CMS Unik'")[0][0]
        slug = self.sql("SELECT slug FROM articles WHERE id = ?", (article_id,))[0][0]
        self.assertEqual(self.sql("SELECT publication_status, creator_id FROM articles WHERE id = ?",
                                  (article_id,)), [("pending", 1)])
        self.assertEqual(self.creator.get(f"/portal/artikel/{slug}").status_code, 404)
        self.assertNotIn("Artikel CMS Unik", self.creator.get("/portal/").get_data(as_text=True))
        self.assertNotIn(f"/portal/artikel/{slug}",
                         self.creator.get("/cari?q=Artikel+CMS+Unik").get_data(as_text=True))
        self.assertEqual(
            self.other.get(f"/portal/kreator/artikel/{article_id}/sunting").status_code, 404
        )

        review_path = "/portal/admin/artikel"
        response = self.admin.post(
            f"/portal/admin/artikel/{article_id}",
            data={
                "csrf_token": self.token(self.admin, review_path),
                "action": "reject",
                "rejection_reason": "Perjelas sumber informasi",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.sql("SELECT publication_status, rejection_reason FROM articles WHERE id = ?", (article_id,)),
            [("rejected", "Perjelas sumber informasi")],
        )
        self.assertIn("Perjelas sumber informasi",
                      self.creator.get("/portal/kreator/artikel").get_data(as_text=True))

        edit_path = f"/portal/kreator/artikel/{article_id}/sunting"
        edit_data = {
            "csrf_token": self.token(self.creator, edit_path),
            "title": "Artikel CMS Unik",
            "excerpt": "Ringkasan artikel CMS.",
            "category_id": "2",
            "body_html": f'<h2>Isi artikel</h2><p>Konten portal.</p><img src="{image_url}" alt="Ilustrasi">',
            "action": "submit",
        }
        self.assertEqual(self.creator.post(edit_path, data=edit_data).status_code, 302)
        self.assertEqual(self.sql("SELECT publication_status, rejection_reason FROM articles WHERE id = ?",
                                  (article_id,)), [("pending", None)])
        response = self.admin.post(
            f"/portal/admin/artikel/{article_id}",
            data={"csrf_token": self.token(self.admin, review_path), "action": "approve"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.creator.get(f"/portal/artikel/{slug}").status_code, 200)
        public = self.creator.get(f"/portal/artikel/{slug}").get_data(as_text=True)
        self.assertIn("<h2>Isi artikel</h2>", public)
        self.assertIn(image_url, public)
        cover_url = self.sql("SELECT cover_url FROM articles WHERE id = ?", (article_id,))[0][0]
        self.assertIn(cover_url, public)
        self.assertIn("Artikel CMS Unik", self.creator.get("/portal/").get_data(as_text=True))

    def test_uploaded_thumbnail_rejects_invalid_image(self):
        response = self.creator.post(
            "/portal/kreator/artikel/baru",
            data={
                "csrf_token": self.token(self.creator, "/portal/kreator/artikel/baru"),
                "title": "Artikel Gagal",
                "excerpt": "Ringkasan",
                "category_id": "2",
                "body_html": "<p>Isi.</p>",
                "thumbnail": (BytesIO(b"bukan gambar"), "palsu.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM articles WHERE title = 'Artikel Gagal'")[0][0], 0)


if __name__ == "__main__":
    unittest.main()
