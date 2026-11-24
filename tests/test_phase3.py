import io
import os
import tempfile
import unittest
from PIL import Image

from app import create_app


class Phase3TestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test.db")
        self.upload_dir = os.path.join(self.temp_dir.name, "uploads")
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret",
                "DATABASE_PATH": self.db_path,
                "UPLOAD_FOLDER": self.upload_dir,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_admin_token(self) -> str:
        html = self.client.get("/admin/employees").get_data(as_text=True)
        marker = 'name="form_token" value="'
        start = html.index(marker) + len(marker)
        return html[start : html.index('"', start)]

    def test_qr_page_and_downloadable_png(self):
        page = self.client.get("/admin/qr")
        self.assertEqual(page.status_code, 200)
        self.assertIn("/purchase", page.get_data(as_text=True))

        # Inline PNG image
        img_resp = self.client.get("/admin/qr/image.png")
        self.assertEqual(img_resp.status_code, 200)
        self.assertEqual(img_resp.mimetype, "image/png")
        with Image.open(io.BytesIO(img_resp.data)) as qr_img:
            self.assertEqual(qr_img.format, "PNG")
            self.assertGreater(qr_img.width, 100)
        img_resp.close()

        # Download attachment PNG
        dl_resp = self.client.get("/admin/qr/image.png?download=1&base_url=https://office.pythonanywhere.com")
        self.assertEqual(dl_resp.status_code, 200)
        self.assertIn("attachment", dl_resp.headers.get("Content-Disposition", ""))
        dl_resp.close()

    def test_manage_employees_rename_add_and_deactivate_guard(self):
        # Rename Employee 2 -> Budi
        token1 = self._get_admin_token()
        rename_resp = self.client.post(
            "/admin/employees/2",
            data={"form_token": token1, "action": "rename", "name": "Budi"},
            follow_redirects=True,
        )
        self.assertEqual(rename_resp.status_code, 200)
        self.assertIn("Updated employee name to &#39;Budi&#39;", rename_resp.get_data(as_text=True))

        # Duplicate name check (case-insensitive)
        token2 = self._get_admin_token()
        dup_resp = self.client.post(
            "/admin/employees",
            data={"form_token": token2, "name": "denny"},
            follow_redirects=True,
        )
        self.assertIn("already exists", dup_resp.get_data(as_text=True))

        # Add a 4th employee -> Sari
        token3 = self._get_admin_token()
        add_resp = self.client.post(
            "/admin/employees",
            data={"form_token": token3, "name": "Sari"},
            follow_redirects=True,
        )
        self.assertIn("Added employee &#39;Sari&#39;", add_resp.get_data(as_text=True))

        # Cannot deactivate ALL employees (must leave at least 1 active)
        for emp_id in (1, 2, 3):
            tok = self._get_admin_token()
            self.client.post(
                f"/admin/employees/{emp_id}",
                data={"form_token": tok, "action": "toggle_active"},
                follow_redirects=True,
            )

        tok_last = self._get_admin_token()
        last_deactivate = self.client.post(
            "/admin/employees/4",
            data={"form_token": tok_last, "action": "toggle_active"},
            follow_redirects=True,
        )
        self.assertIn("At least one employee must remain active", last_deactivate.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

