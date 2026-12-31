"""Pola form bersama di minimal empat modul."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORMS = (
    "app/templates/ecommerce/product_edit.html",
    "app/templates/elearning/creator_edit.html",
    "app/templates/etutorial/tutorial_edit.html",
    "app/templates/portal/article_edit.html",
    "app/templates/forum/_components.html",
)


class FormPatternTests(unittest.TestCase):
    def text(self, path):
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            return handle.read()

    def test_komponen_punya_label_error_pratinjau_dan_aksi(self):
        component = self.text("app/templates/_components/form_field.html")
        self.assertIn("form-label", component)
        self.assertIn("form-required", component)
        self.assertIn("data-field-error", component)
        self.assertIn("data-image-preview", component)
        self.assertIn("form-actions", component)

    def test_minimal_empat_modul_memakai_pola_yang_sama(self):
        used = 0
        for path in FORMS:
            html = self.text(path)
            if "form_error" in html or "form-error" in html:
                used += 1
            if path.endswith("_components.html"):
                self.assertIn("form-error", html)
                continue
            self.assertIn("form_error", html, path)
            self.assertIn("image_preview", html, path)
            self.assertIn("form_actions", html, path)
            self.assertIn("form-required", html, path)
        self.assertGreaterEqual(used, 4)
