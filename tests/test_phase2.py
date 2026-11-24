import io
import os
import sqlite3
import tempfile
import unittest
from PIL import Image

from app import calculate_rotation_state, create_app


def make_image_bytes(fmt: str = "JPEG") -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (48, 48), color=(6, 182, 212)).save(buf, format=fmt)
    buf.seek(0)
    return buf


class Phase2TestCase(unittest.TestCase):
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
                "DUPLICATE_COOLDOWN_SECONDS": 0,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _submit_purchase(self, employee_id: int):
        page = self.client.get("/purchase").get_data(as_text=True)
        marker = 'name="form_token" value="'
        start = page.index(marker) + len(marker)
        token = page[start : page.index('"', start)]
        return self.client.post(
            "/purchase",
            data={
                "form_token": token,
                "employee_id": str(employee_id),
                "photo": (make_image_bytes(), f"emp_{employee_id}.jpg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    def test_initial_dashboard_and_rotation_starts_with_first_employee(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Denny", html)
        self.assertIn("Turn 1 of 3 (Denny)", html)
        self.assertIn("None yet", html)

    def test_sequential_rotation_cycle_and_summary(self):
        # 1. Denny (id=1) purchases -> Next should be Employee 2 (id=2)
        self._submit_purchase(1)
        html1 = self.client.get("/").get_data(as_text=True)
        self.assertIn("Turn 2 of 3 (Employee 2)", html1)

        # 2. Employee 2 (id=2) purchases -> Next should be Employee 3 (id=3)
        self._submit_purchase(2)
        html2 = self.client.get("/").get_data(as_text=True)
        self.assertIn("Turn 3 of 3 (Employee 3)", html2)

        # 3. Employee 3 (id=3) purchases -> Wraps back to Denny (id=1)
        self._submit_purchase(3)
        html3 = self.client.get("/").get_data(as_text=True)
        self.assertIn("Turn 1 of 3 (Denny)", html3)

        with self.app.app_context():
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            state = calculate_rotation_state(conn)
            conn.close()
            self.assertEqual(state["total_purchases"], 3)
            self.assertEqual(state["latest_purchase"]["employee_name"], "Employee 3")
            self.assertEqual(state["next_employee"]["name"], "Denny")

    def test_history_sorted_newest_first_and_detail_route(self):
        conn = sqlite3.connect(self.db_path)
        conn.executemany(
            "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (?, ?, ?, ?)",
            [
                (1, "2026-11-20 09:00:00", "older.jpg", "2026-11-20 09:00:00"),
                (2, "2026-11-24 14:30:00", "newer.jpg", "2026-11-24 14:30:00"),
            ],
        )
        conn.commit()
        conn.close()

        hist_resp = self.client.get("/history")
        self.assertEqual(hist_resp.status_code, 200)
        hist_html = hist_resp.get_data(as_text=True)

        # Newest record ("Employee 2") must appear before older record ("Denny")
        self.assertLess(hist_html.index("Employee 2"), hist_html.index("Denny"))
        self.assertIn('data-bs-target="#photoPreviewModal"', hist_html)

        # Valid detail page
        detail_ok = self.client.get("/history/2")
        self.assertEqual(detail_ok.status_code, 200)
        self.assertIn("Employee 2", detail_ok.get_data(as_text=True))

        # Missing detail page returns 404
        detail_404 = self.client.get("/history/999")
        self.assertEqual(detail_404.status_code, 404)


if __name__ == "__main__":
    unittest.main()

