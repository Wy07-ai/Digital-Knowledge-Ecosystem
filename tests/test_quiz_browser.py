"""Tes frontend kuis di peramban sungguhan (Playwright). Dilewati bila Playwright/Chromium tidak ada.

    pip install playwright && playwright install chromium
"""
import sqlite3
import threading
import unittest

from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from tests.test_quiz_manage import STUDENT, ManageBase

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipIf(sync_playwright is None, "Playwright tidak terpasang")
class QuizBrowserTests(ManageBase):
    def setUp(self):
        super().setUp()
        self.sql("UPDATE users SET password_hash = ? WHERE id = ?",
                 (generate_password_hash("Rahasia123"), STUDENT))
        self.server = make_server("127.0.0.1", 0, self.app, threaded=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.play = sync_playwright().start()
        self.addCleanup(self.play.stop)
        try:
            self.browser = self.play.chromium.launch()
        except Exception as exc:  # peramban belum diunduh
            self.skipTest(f"Chromium tidak tersedia: {exc}")
        self.addCleanup(self.browser.close)
        self.root = f"http://127.0.0.1:{self.server.server_port}"
        self.page = self.browser.new_page(viewport={"width": 390, "height": 844})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.root + "/infosys/login")
        self.page.fill("input[name=email]", "u2@dke.test")
        self.page.fill("input[name=password]", "Rahasia123")
        self.page.press("input[name=password]", "Enter")
        self.page.wait_for_load_state()

    def test_answers_survive_reload_and_submit(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id)
        page = self.page
        page.goto(f"{self.root}/elearning/kelas/1/kuis/{quiz_id}")
        page.get_by_role("button", name="Mulai kuis").click()
        page.locator("[data-timer]").filter(has_text="Sisa waktu").wait_for()
        page.locator(".el-opt", has_text="dua").click()
        page.locator("[data-goto='4']").click()
        page.get_by_label("Jawaban Anda").fill("KUNCI-RAHASIA")
        page.reload()
        self.assertEqual(page.get_by_label("Jawaban Anda").input_value(), "KUNCI-RAHASIA")
        self.assertTrue(page.locator("input[type=radio]:checked").count())
        page.get_by_role("button", name="Kumpulkan", exact=True).click()
        page.get_by_role("button", name="Kumpulkan sekarang").click()
        page.wait_for_url("**/kuis/hasil/**")
        self.assertIn("4 dari 10 poin", page.content())
        self.assertEqual(self.errors, [])

    def test_timer_auto_submits(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id)
        self.page.goto(f"{self.root}/elearning/kelas/1/kuis/{quiz_id}")
        self.page.get_by_role("button", name="Mulai kuis").click()
        self.sql("UPDATE quiz_attempts SET deadline_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '+3 seconds')")
        self.page.reload()
        self.page.wait_for_url("**/kuis/hasil/**", timeout=15000)
        self.assertEqual(self.errors, [])

    def test_autosave_reaches_server_and_survives_cleared_browser_storage(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id)
        page = self.page
        page.goto(f"{self.root}/elearning/kelas/1/kuis/{quiz_id}")
        page.get_by_role("button", name="Mulai kuis").click()
        page.locator("[data-timer]").filter(has_text="Sisa waktu").wait_for()
        with page.expect_response(lambda r: r.url.endswith("/simpan") and r.status == 200):
            page.locator(".el-opt", has_text="dua").click()
        page.locator("[data-save-status]").filter(has_text="Tersimpan di server").wait_for()
        self.assertIn("{", self.sql("SELECT answers_json FROM quiz_attempts")[0][0])
        page.evaluate("window.localStorage.clear()")
        page.reload()
        self.assertEqual(page.locator("input[type=radio]:checked").count(), 1)   # dipulihkan dari server
        self.assertEqual(self.errors, [])

    def test_timeout_grades_answers_that_were_saved_on_the_server(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id)
        page = self.page
        page.goto(f"{self.root}/elearning/kelas/1/kuis/{quiz_id}")
        page.get_by_role("button", name="Mulai kuis").click()
        page.locator("[data-timer]").filter(has_text="Sisa waktu").wait_for()
        with page.expect_response(lambda r: r.url.endswith("/simpan") and r.status == 200):
            page.locator(".el-opt", has_text="dua").click()
        self.sql("UPDATE quiz_attempts SET deadline_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '-60 seconds')")
        page.goto(f"{self.root}/elearning/kelas/1/kuis/{quiz_id}")      # kembali setelah waktu habis
        page.wait_for_url("**/kuis/hasil/**")
        self.assertIn("Waktu pengerjaan habis", page.content())
        self.assertEqual(self.sql("SELECT score, auto_submitted FROM quiz_attempts")[0], (20, 1))
        self.assertEqual(self.errors, [])


del ManageBase  # jangan dikumpulkan ulang sebagai kasus uji

if __name__ == "__main__":
    unittest.main()
