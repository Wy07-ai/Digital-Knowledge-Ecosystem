"""Tes file produk digital: unggah di form produk, hak unduh, Pustaka Saya, dan detail pesanan."""
import io
import os
import unittest
import zipfile

from tests import test_ecommerce_cms as cms

PDF = b"%PDF-1.4\n% contoh\n"


def zip_bytes(*names, content="x"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, content)
    return buffer.getvalue()


class ProductFileTests(unittest.TestCase):
    # Pinjam fixture CMS produk tanpa ikut menjalankan ulang tesnya.
    setUp = cms.EcommerceCmsTests.setUp
    tearDown = cms.EcommerceCmsTests.tearDown
    login = cms.EcommerceCmsTests.login
    sql = cms.EcommerceCmsTests.sql

    def token(self, client):
        with client.session_transaction() as session:
            session["_csrf_token"] = "t"
        return "t"

    def post(self, filename, data, product_id=None, client=None, **fields):
        client = client or self.creator
        form = {**cms.PRODUCT_FORM, "action": "publish", "csrf_token": self.token(client), **fields}
        if filename:
            form["product_file"] = (io.BytesIO(data), filename)
        url = f"/ecommerce/kreator/produk/{product_id}/sunting" if product_id else "/ecommerce/kreator/produk/baru"
        return client.post(url, data=form, content_type="multipart/form-data")

    def make_product(self, filename="buku.pdf", data=PDF):
        self.assertEqual(self.post(filename, data).status_code, 302)
        return self.sql("SELECT MAX(id) FROM products")[0][0]

    def buy(self, user_id, product_id, status="paid"):
        code = f"DKE-T-{user_id}-{product_id}-{status}"
        self.sql("INSERT INTO orders (order_code, user_id, total, status) VALUES (?, ?, 25000, ?)",
                 (code, user_id, status))
        order_id = self.sql("SELECT id FROM orders WHERE order_code = ?", (code,))[0][0]
        self.sql("INSERT INTO order_items (order_id, product_id, unit_price, qty) VALUES (?, ?, 25000, 1)",
                 (order_id, product_id))
        return code

    def stored_files(self):
        folder = os.path.join(self.tmp, "uploads", "products")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def download(self, client, product_id):
        response = client.get(f"/ecommerce/unduh/{product_id}")
        body = response.data
        response.close()
        return response, body

    def test_unggah_tersimpan_dengan_nama_acak(self):
        product_id = self.make_product()
        stored, original = self.sql(
            "SELECT stored_name, original_name FROM product_files WHERE product_id = ?", (product_id,))[0]
        self.assertEqual(original, "buku.pdf")
        self.assertNotEqual(stored, original)
        self.assertEqual(self.stored_files(), [stored])

    def test_jenis_file_divalidasi_dari_ekstensi_dan_isi(self):
        cases = (
            ("virus.exe", b"MZ", "ebook"),
            ("palsu.pdf", b"bukan pdf", "ebook"),
            ("palsu.zip", b"PK\x03\x04rusak", "ebook"),
            ("palsu.epub", zip_bytes("a.txt"), "ebook"),
            ("lembar.xlsx", zip_bytes("xl/workbook.xml"), "ebook"),
            ("palsu.docx", zip_bytes("a.txt"), "template"),
            ("kosong.pdf", b"", "ebook"),
        )
        for filename, data, kind in cases:
            with self.subTest(filename=filename):
                self.assertEqual(self.post(filename, data, product_type=kind).status_code, 400)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM products")[0][0], 0)
        self.assertEqual(self.stored_files(), [])

    def test_format_yang_sah_diterima(self):
        for filename, data, kind in (
            ("a.zip", zip_bytes("a.txt"), "ebook"),
            ("b.epub", zip_bytes("mimetype", content="application/epub+zip"), "ebook"),
            ("c.docx", zip_bytes("word/document.xml"), "template"),
            ("d.xlsx", zip_bytes("xl/workbook.xml"), "template"),
            ("E.PDF", PDF, "template"),
        ):
            with self.subTest(filename=filename):
                self.assertEqual(self.post(filename, data, product_type=kind).status_code, 302)

    def test_batas_ukuran_file_dan_seluruh_unggahan(self):
        self.app.config["PRODUCT_FILE_MAX_BYTES"] = 100
        self.assertEqual(self.post("besar.pdf", PDF + b"x" * 200).status_code, 400)
        self.app.config["EDITOR_MAX_IMAGE_BYTES"] = 10
        self.assertEqual(self.post("raksasa.pdf", PDF + b"x" * (2 * 1024 * 1024)).status_code, 413)
        self.assertEqual(self.stored_files(), [])

    def test_hanya_pembeli_pemilik_dan_admin_yang_bisa_mengunduh(self):
        product_id = self.make_product()
        for user_id in (1, 4):  # pemilik, admin
            response, body = self.download(self.clients[user_id], product_id)
            self.assertEqual((response.status_code, body), (200, PDF))
            self.assertIn("attachment", response.headers["Content-Disposition"])
            self.assertIn("no-store", response.headers["Cache-Control"])
        for user_id in (2, 3):  # kreator lain, anggota yang belum membeli
            self.assertEqual(self.download(self.clients[user_id], product_id)[0].status_code, 404)
        guest = self.download(self.app.test_client(), product_id)[0]
        self.assertEqual(guest.status_code, 302)
        self.assertIn("/infosys/login", guest.headers["Location"])
        self.buy(3, product_id)
        self.assertEqual(self.download(self.clients[3], product_id)[1], PDF)

    def test_pesanan_belum_lunas_atau_produk_dimoderasi_ditolak(self):
        product_id = self.make_product()
        self.buy(3, product_id, status="pending")
        self.assertEqual(self.download(self.clients[3], product_id)[0].status_code, 404)
        self.buy(3, product_id)
        self.sql("UPDATE products SET publication_status = 'draft', is_active = 0 WHERE id = ?", (product_id,))
        self.assertEqual(self.download(self.clients[3], product_id)[0].status_code, 200)
        self.sql("UPDATE products SET moderation_status = 'hidden' WHERE id = ?", (product_id,))
        self.assertEqual(self.download(self.clients[3], product_id)[0].status_code, 404)
        self.assertEqual(self.download(self.admin, product_id)[0].status_code, 200)

    def test_tombol_unduh_di_pesanan_dan_pustaka(self):
        product_id = self.make_product()
        code = self.buy(3, product_id)
        link = f'href="/ecommerce/unduh/{product_id}"'
        for url in (f"/ecommerce/pesanan/{code}", "/ecommerce/pustaka"):
            self.assertIn(link, self.clients[3].get(url).get_data(as_text=True))
        other = self.clients[2].get("/ecommerce/pustaka").get_data(as_text=True)
        self.assertNotIn(link, other)
        self.assertIn("Pustaka masih kosong", other)

    def test_produk_tanpa_file_diberi_keterangan(self):
        self.assertEqual(self.post(None, None).status_code, 302)
        product_id = self.sql("SELECT MAX(id) FROM products")[0][0]
        self.buy(3, product_id)
        html = self.clients[3].get("/ecommerce/pustaka").get_data(as_text=True)
        self.assertIn("File belum tersedia", html)
        self.assertNotIn("/ecommerce/unduh/", html)

    def test_ganti_file_menghapus_yang_lama(self):
        product_id = self.make_product()
        old = self.stored_files()
        newer = PDF + b"versi dua"
        self.assertEqual(self.post("baru.pdf", newer, product_id=product_id).status_code, 302)
        self.assertEqual(len(self.stored_files()), 1)
        self.assertNotEqual(self.stored_files(), old)
        self.assertEqual(self.download(self.creator, product_id)[1], newer)
        # Menyimpan tanpa memilih file tidak menghapus apa pun.
        self.assertEqual(self.post(None, None, product_id=product_id).status_code, 302)
        self.assertEqual(self.download(self.creator, product_id)[1], newer)

    def test_kreator_lain_tidak_bisa_mengganti_file(self):
        product_id = self.make_product()
        response = self.post("jahat.pdf", PDF + b"x", product_id=product_id, client=self.clients[2])
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.download(self.creator, product_id)[1], PDF)


if __name__ == "__main__":
    unittest.main()
