import io
import os
import sqlite3
import tempfile
import unittest
from PIL import Image

from app import calculate_rotation_state, create_app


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

    def _get_reorder_token(self) -> str:
        html = self.client.get("/admin/employees").get_data(as_text=True)
        marker = 'data-reorder-token="'
        start = html.index(marker) + len(marker)
        return html[start : html.index('"', start)]

    def test_employees_page_renders_drag_and_drop_controls(self):
        resp = self.client.get("/admin/employees")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('id="employeeSortableList"', html)
        self.assertIn('class="btn btn-light border drag-handle', html)
        self.assertIn("move-up-btn", html)
        self.assertIn("move-down-btn", html)
        self.assertIn("/admin/employees/reorder", html)

    def test_reorder_changes_next_in_rotation_and_purchase_dropdown(self):
        # Set up exact real-world scenario: Cindy(1), Denny(2), Susan(3), Cynthia(4)
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("UPDATE employees SET name = 'Cindy KN' WHERE id = 1")
        conn.execute("UPDATE employees SET name = 'Denny KN' WHERE id = 2")
        conn.execute("UPDATE employees SET name = 'Susan KN' WHERE id = 3")
        conn.execute(
            "INSERT INTO employees (name, is_active, sort_order, created_at) VALUES ('Cynthia KN', 1, 4, '2026-11-24 10:00:00')"
        )
        conn.executemany(
            "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (?, ?, ?, ?)",
            [
                (1, "2026-11-25 10:41:00", "p1.jpg", "2026-11-25 10:41:00"),
                (2, "2026-12-01 09:00:00", "p2.jpg", "2026-12-01 09:00:00"),
                (3, "2026-12-10 10:43:00", "p3.jpg", "2026-12-10 10:43:00"),
                (4, "2026-12-17 12:25:00", "p4.jpg", "2026-12-17 12:25:00"),
                # Cindy KN didn't come, so Denny KN stepped in and bought
                (2, "2026-12-26 10:13:00", "p5.jpg", "2026-12-26 10:13:00"),
            ],
        )
        conn.commit()
        conn.close()

        # Before reordering: Denny(2) bought last, so Susan(3) is next
        before_html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Turn 3 of 4 (Susan KN)", before_html)

        # Drag Cindy(1) right after Denny(2): [Denny(2), Cindy(1), Susan(3), Cynthia(4)]
        page_html = self.client.get("/admin/employees").get_data(as_text=True)
        form_marker = 'name="form_token" value="'
        f_start = page_html.index(form_marker) + len(form_marker)
        form_token = page_html[f_start : page_html.index('"', f_start)]

        reorder_marker = 'data-reorder-token="'
        r_start = page_html.index(reorder_marker) + len(reorder_marker)
        reorder_token = page_html[r_start : page_html.index('"', r_start)]

        reorder_resp = self.client.post(
            "/admin/employees/reorder",
            json={"token": reorder_token, "order": [2, 1, 3, 4]},
        )
        self.assertEqual(reorder_resp.status_code, 200)
        data = reorder_resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["next_employee_name"], "Cindy KN")
        self.assertEqual(data["rotation_position"], 2)
        self.assertEqual(data["rotation_total"], 4)

        # Dashboard & /purchase dropdown must immediately reflect new order
        dash_html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Turn 2 of 4 (Cindy KN)", dash_html)
        status_section = dash_html[dash_html.index("Current Purchase Status") :]
        self.assertLess(status_section.index("Denny KN"), status_section.index("Cindy KN"))

        purchase_html = self.client.get("/purchase").get_data(as_text=True)
        select_start = purchase_html.index('id="employee_id"')
        select_end = purchase_html.index("</select>", select_start)
        select_html = purchase_html[select_start:select_end]
        self.assertLess(select_html.index("Denny KN"), select_html.index("Cindy KN"))

        # Reordering must NOT invalidate the rename form_token rendered on the same page
        rename_resp = self.client.post(
            "/admin/employees/1",
            data={"form_token": form_token, "action": "rename", "name": "Cindy K"},
            follow_redirects=True,
        )
        self.assertEqual(rename_resp.status_code, 200)
        self.assertIn("Updated employee name to &#39;Cindy K&#39;", rename_resp.get_data(as_text=True))

    def test_reorder_validation_and_deactivated_last_buyer(self):
        token = self._get_reorder_token()

        # Invalid CSRF token
        bad_tok = self.client.post("/admin/employees/reorder", json={"token": "wrong", "order": [1, 2, 3]})
        self.assertEqual(bad_tok.status_code, 403)

        # Missing employee ID
        missing_id = self.client.post("/admin/employees/reorder", json={"token": token, "order": [1, 2]})
        self.assertEqual(missing_id.status_code, 400)

        # Duplicate employee ID
        dup_id = self.client.post("/admin/employees/reorder", json={"token": token, "order": [1, 1, 2]})
        self.assertEqual(dup_id.status_code, 400)

        # Boolean ID rejected
        bool_id = self.client.post("/admin/employees/reorder", json={"token": token, "order": [True, 2, 3]})
        self.assertEqual(bool_id.status_code, 400)

        # Reorder to [3, 1, 2], make emp 1 latest buyer then deactivate emp 1 -> next should be emp 2
        ok_resp = self.client.post("/admin/employees/reorder", json={"token": token, "order": [3, 1, 2]})
        self.assertEqual(ok_resp.status_code, 200)

        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (1, '2026-12-26 10:00:00', 'x.jpg', '2026-12-26 10:00:00')"
        )
        conn.execute("UPDATE employees SET is_active = 0 WHERE id = 1")
        conn.commit()
        conn.row_factory = sqlite3.Row
        state = calculate_rotation_state(conn)
        conn.close()
        self.assertEqual(state["next_employee"]["id"], 2)

        # Adding a new employee appends at the end of sort_order
        admin_tok = self._get_admin_token()
        self.client.post("/admin/employees", data={"form_token": admin_tok, "name": "Budi"})
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT id, name, sort_order FROM employees ORDER BY sort_order ASC, id ASC").fetchall()
        conn.close()
        self.assertEqual([r["name"] for r in rows], ["Employee 3", "Denny", "Employee 2", "Budi"])
        self.assertEqual([r["sort_order"] for r in rows], [1, 2, 3, 4])

    def test_legacy_db_migration_adds_sort_order_without_losing_data(self):
        legacy_dir = tempfile.TemporaryDirectory()
        try:
            legacy_db = os.path.join(legacy_dir.name, "legacy.db")
            conn = sqlite3.connect(legacy_db)
            conn.executescript(
                """
                CREATE TABLE employees (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(100) NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    created_at DATETIME NOT NULL
                );
                CREATE TABLE purchases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    employee_id INTEGER NOT NULL,
                    purchased_at DATETIME NOT NULL,
                    photo_path VARCHAR(255) NOT NULL,
                    created_at DATETIME NOT NULL,
                    FOREIGN KEY (employee_id) REFERENCES employees (id)
                );
                INSERT INTO employees (name, is_active, created_at) VALUES
                    ('Cindy KN', 1, '2026-11-24 10:00:00'),
                    ('Denny KN', 1, '2026-11-24 10:00:00'),
                    ('Susan KN', 1, '2026-11-24 10:00:00');
                INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES
                    (2, '2026-12-26 10:13:00', 'legacy.jpg', '2026-12-26 10:13:00');
                """
            )
            conn.commit()
            conn.close()

            migrated_app = create_app(
                {
                    "TESTING": True,
                    "SECRET_KEY": "test-secret",
                    "DATABASE_PATH": legacy_db,
                    "UPLOAD_FOLDER": os.path.join(legacy_dir.name, "uploads"),
                }
            )
            conn = sqlite3.connect(legacy_db)
            conn.row_factory = sqlite3.Row
            emps = conn.execute("SELECT name, sort_order FROM employees ORDER BY id ASC").fetchall()
            purchases_count = conn.execute("SELECT COUNT(*) AS cnt FROM purchases").fetchone()["cnt"]
            conn.close()

            self.assertEqual([(e["name"], e["sort_order"]) for e in emps], [
                ("Cindy KN", 1),
                ("Denny KN", 2),
                ("Susan KN", 3),
            ])
            self.assertEqual(purchases_count, 1)

            client = migrated_app.test_client()
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/admin/employees").status_code, 200)
        finally:
            legacy_dir.cleanup()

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

