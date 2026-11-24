import io
import os
import sqlite3
import tempfile
import unittest
from PIL import Image

from app import create_app


def make_image_bytes(fmt: str = "JPEG", size=(64, 64), color=(8, 145, 178)) -> io.BytesIO:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format=fmt)
    buf.seek(0)
    return buf


class Phase1TestCase(unittest.TestCase):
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
                "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,
                "DUPLICATE_COOLDOWN_SECONDS": 60,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _extract_form_token(self, html: str) -> str:
        marker = 'name="form_token" value="'
        start = html.index(marker) + len(marker)
        end = html.index('"', start)
        return html[start:end]

    def test_db_initialization_and_seed_employees(self):
        self.assertTrue(os.path.exists(self.db_path))
        self.assertTrue(os.path.isdir(self.upload_dir))

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        employees = conn.execute("SELECT * FROM employees ORDER BY id ASC").fetchall()
        conn.close()

        self.assertEqual(len(employees), 3)
        self.assertEqual([e["name"] for e in employees], ["Denny", "Employee 2", "Employee 3"])
        self.assertTrue(all(e["is_active"] == 1 for e in employees))

    def test_foreign_key_constraint_enforced(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (999, '2026-11-24 10:00:00', 'x.jpg', '2026-11-24 10:00:00')"
            )
        conn.close()

    def test_valid_purchase_submission_and_server_timestamp(self):
        get_resp = self.client.get("/purchase")
        self.assertEqual(get_resp.status_code, 200)
        token = self._extract_form_token(get_resp.get_data(as_text=True))

        # Pass a fake client timestamp to verify the server ignores it completely
        resp = self.client.post(
            "/purchase",
            data={
                "form_token": token,
                "employee_id": "1",
                "purchased_at": "1999-01-01 00:00:00",
                "photo": (make_image_bytes("PNG"), "gallon_photo.png"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Gallon purchase recorded for Denny", resp.get_data(as_text=True))

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM purchases").fetchone()
        conn.close()

        self.assertIsNotNone(row)
        self.assertEqual(row["employee_id"], 1)
        self.assertNotEqual(row["purchased_at"], "1999-01-01 00:00:00")
        self.assertTrue(row["photo_path"].endswith(".png"))
        self.assertTrue(os.path.isfile(os.path.join(self.upload_dir, row["photo_path"])))

        # Verify uploaded file is accessible via /uploads/<filename>
        img_resp = self.client.get(f"/uploads/{row['photo_path']}")
        self.assertEqual(img_resp.status_code, 200)
        img_resp.close()

    def test_rejects_non_image_upload_and_missing_photo(self):
        # Missing photo
        token1 = self._extract_form_token(self.client.get("/purchase").get_data(as_text=True))
        resp1 = self.client.post(
            "/purchase",
            data={"form_token": token1, "employee_id": "1"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp1.status_code, 400)
        self.assertIn("Please upload a photo", resp1.get_data(as_text=True))

        # Disguised text file named .jpg
        token2 = self._extract_form_token(self.client.get("/purchase").get_data(as_text=True))
        resp2 = self.client.post(
            "/purchase",
            data={
                "form_token": token2,
                "employee_id": "1",
                "photo": (io.BytesIO(b"not-a-real-image"), "fake.jpg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(resp2.status_code, 400)
        self.assertIn("not a valid or readable image", resp2.get_data(as_text=True))

    def test_rejects_oversized_file(self):
        token = self._extract_form_token(self.client.get("/purchase").get_data(as_text=True))
        big_payload = io.BytesIO(b"x" * (5 * 1024 * 1024 + 1024))
        resp = self.client.post(
            "/purchase",
            data={
                "form_token": token,
                "employee_id": "1",
                "photo": (big_payload, "huge.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Photo file is too large", resp.get_data(as_text=True))

    def test_prevents_duplicate_submission(self):
        token = self._extract_form_token(self.client.get("/purchase").get_data(as_text=True))

        # First submission succeeds
        resp1 = self.client.post(
            "/purchase",
            data={
                "form_token": token,
                "employee_id": "2",
                "photo": (make_image_bytes("JPEG"), "first.jpg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(resp1.status_code, 303)

        # Re-using exact same token is blocked
        resp2 = self.client.post(
            "/purchase",
            data={
                "form_token": token,
                "employee_id": "2",
                "photo": (make_image_bytes("JPEG"), "second.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn("already submitted or expired", resp2.get_data(as_text=True))

        # Even with a fresh token, immediate duplicate by same employee within cooldown is blocked
        fresh_token = self._extract_form_token(self.client.get("/purchase").get_data(as_text=True))
        resp3 = self.client.post(
            "/purchase",
            data={
                "form_token": fresh_token,
                "employee_id": "2",
                "photo": (make_image_bytes("JPEG"), "third.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn("Duplicate submission prevented", resp3.get_data(as_text=True))

        conn = sqlite3.connect(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM purchases").fetchone()[0]
        conn.close()
        self.assertEqual(count, 1)


    def test_purchase_page_renders_direct_camera_capture_controls(self):
        resp = self.client.get("/purchase")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('id="openCameraBtn"', html)
        self.assertIn('id="cameraVideo"', html)
        self.assertIn('capture="environment"', html)


if __name__ == "__main__":
    unittest.main()

