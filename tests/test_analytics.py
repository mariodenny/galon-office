import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

from analytics import calculate_consumption_analytics
from app import create_app
from config import WIB


class AnalyticsTestCase(unittest.TestCase):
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
                "GALLON_VOLUME_LITERS": 19.0,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _seed_four_person_office(self):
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
                (1, "2026-11-25 10:00:00", "p1.jpg", "2026-11-25 10:00:00"),
                (2, "2026-12-02 10:00:00", "p2.jpg", "2026-12-02 10:00:00"),  # +7 days
                (3, "2026-12-10 10:00:00", "p3.jpg", "2026-12-10 10:00:00"),  # +8 days
                (4, "2026-12-17 10:00:00", "p4.jpg", "2026-12-17 10:00:00"),  # +7 days
                (2, "2026-12-26 10:00:00", "p5.jpg", "2026-12-26 10:00:00"),  # +9 days
            ],
        )
        conn.commit()
        conn.close()

    def test_empty_and_single_purchase_states(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row

        empty = calculate_consumption_analytics(conn, gallon_liters=19.0)
        self.assertFalse(empty["has_enough_data"])
        self.assertEqual(empty["total_purchases"], 0)
        self.assertEqual(empty["total_liters_purchased"], 0.0)

        conn.execute(
            "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (1, '2026-12-20 10:00:00', 'p1.jpg', '2026-12-20 10:00:00')"
        )
        conn.commit()

        single = calculate_consumption_analytics(conn, gallon_liters=19.0)
        conn.close()
        self.assertFalse(single["has_enough_data"])
        self.assertEqual(single["total_purchases"], 1)
        self.assertEqual(single["total_liters_purchased"], 19.0)

        # Routes render gracefully with 1 purchase
        self.assertEqual(self.client.get("/").status_code, 200)
        ans = self.client.get("/analytics")
        self.assertEqual(ans.status_code, 200)
        self.assertIn("Not Enough Data Yet", ans.get_data(as_text=True))

    def test_four_person_weekly_analytics_and_ewma_forecast(self):
        self._seed_four_person_office()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        ref = datetime(2026, 12, 26, 10, 30, 0, tzinfo=WIB)
        data = calculate_consumption_analytics(conn, gallon_liters=19.0, reference_dt=ref)
        conn.close()

        self.assertTrue(data["has_enough_data"])
        self.assertEqual(data["interval_count"], 4)
        self.assertEqual(data["total_purchases"], 5)
        self.assertEqual(data["total_liters_purchased"], 95.0)
        self.assertEqual(data["total_liters_consumed"], 76.0)
        self.assertEqual(data["active_employee_count"], 4)

        # Intervals: [7, 8, 7, 9] -> mean = 7.75, median = 7.5
        self.assertEqual(data["avg_days_per_gallon"], 7.8)
        self.assertEqual(data["median_days_per_gallon"], 7.5)
        self.assertEqual(data["min_days_per_gallon"], 7.0)
        self.assertEqual(data["max_days_per_gallon"], 9.0)

        # EWMA (alpha=0.4): 7 -> 7.4 -> 7.24 -> 7.944
        self.assertAlmostEqual(data["predicted_days_per_gallon"], 7.9, places=1)
        self.assertEqual(data["confidence_level"], "Medium")
        self.assertEqual(data["forecast_status"], "on_track")

        # Team intake: 19 / 7.75 = 2.45 L/day -> per person = 0.61 L/day (~2.5 glasses)
        self.assertEqual(data["team_liters_per_day"], 2.45)
        self.assertEqual(data["liters_per_person_per_day"], 0.61)
        self.assertEqual(data["ml_per_person_per_day"], 613)
        self.assertEqual(data["glasses_per_person_per_day"], 2.5)

        # Employee fairness breakdown (Denny has 2 purchases -> 40%)
        self.assertEqual(data["employee_breakdown"][0]["name"], "Denny KN")
        self.assertEqual(data["employee_breakdown"][0]["purchase_count"], 2)
        self.assertEqual(data["employee_breakdown"][0]["share_pct"], 40.0)

        # Monthly breakdown newest first: Dec 2026 (4), Nov 2026 (1)
        self.assertEqual(data["monthly_breakdown"][0]["month_label"], "Dec 2026")
        self.assertEqual(data["monthly_breakdown"][0]["count"], 4)
        self.assertEqual(data["monthly_breakdown"][1]["month_label"], "Nov 2026")
        self.assertEqual(data["monthly_breakdown"][1]["count"], 1)

        # Check pages render expected figures
        dash_html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Water Insights (19 L / gallon)", dash_html)
        self.assertIn("2.45 L/day", dash_html)

        analytics_html = self.client.get("/analytics").get_data(as_text=True)
        self.assertIn("Days Between Refills", analytics_html)
        self.assertIn("Purchases by Employee", analytics_html)
        self.assertIn("EWMA", analytics_html)

    def test_trend_detection_and_overdue_status(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        # Earlier intervals: 10d, 10d; Recent intervals: 5d, 5d -> drinking faster!
        conn.executemany(
            "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (?, ?, ?, ?)",
            [
                (1, "2026-11-01 10:00:00", "a.jpg", "2026-11-01 10:00:00"),
                (2, "2026-11-11 10:00:00", "b.jpg", "2026-11-11 10:00:00"),
                (3, "2026-11-21 10:00:00", "c.jpg", "2026-11-21 10:00:00"),
                (1, "2026-11-26 10:00:00", "d.jpg", "2026-11-26 10:00:00"),
                (2, "2026-12-01 10:00:00", "e.jpg", "2026-12-01 10:00:00"),
            ],
        )
        conn.commit()
        conn.row_factory = sqlite3.Row

        # Reference 15 days after Dec 1 -> definitely overdue
        late_ref = datetime(2026, 12, 16, 10, 0, 0, tzinfo=WIB)
        data = calculate_consumption_analytics(conn, gallon_liters=19.0, reference_dt=late_ref)
        conn.close()

        self.assertEqual(data["trend_direction"], "faster")
        self.assertEqual(data["forecast_status"], "overdue")
        self.assertEqual(data["estimated_remaining_liters"], 0.0)
        self.assertIn("overdue", data["countdown_label"])

    def test_same_timestamp_purchases_do_not_crash(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executemany(
            "INSERT INTO purchases (employee_id, purchased_at, photo_path, created_at) VALUES (?, ?, ?, ?)",
            [
                (1, "2026-12-26 10:00:00", "a.jpg", "2026-12-26 10:00:00"),
                (2, "2026-12-26 10:00:00", "b.jpg", "2026-12-26 10:00:00"),
            ],
        )
        conn.commit()
        conn.row_factory = sqlite3.Row
        data = calculate_consumption_analytics(conn, gallon_liters=19.0)
        conn.close()

        self.assertFalse(data["has_enough_data"])
        self.assertIn("same timestamp", data["insufficient_reason"])

    def test_due_soon_status_and_custom_volume(self):
        self._seed_four_person_office()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        # Latest purchase Dec 26, EWMA ~7.94 days -> due ~Jan 3 08:40 WIB; ref on Jan 2 -> due soon (~1.4 days)
        soon_ref = datetime(2027, 1, 2, 0, 0, 0, tzinfo=WIB)
        data = calculate_consumption_analytics(conn, gallon_liters=20.0, reference_dt=soon_ref)
        conn.close()

        self.assertEqual(data["gallon_liters_label"], "20")
        self.assertEqual(data["forecast_status"], "due_soon")
        self.assertEqual(data["total_liters_purchased"], 100.0)


if __name__ == "__main__":
    unittest.main()
