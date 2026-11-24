import importlib
import os
import tempfile
import unittest
from unittest.mock import patch

from app import create_app


class Phase4DeploymentTestCase(unittest.TestCase):
    def test_custom_persistent_paths_via_environment(self):
        """Verify DATABASE_PATH and UPLOAD_FOLDER work from arbitrary deployment paths via env vars."""
        with tempfile.TemporaryDirectory() as external_storage:
            custom_db = os.path.join(external_storage, "pa_data", "gallon.db")
            custom_uploads = os.path.join(external_storage, "pa_data", "uploads")

            env_overrides = {
                "SECRET_KEY": "prod-secret-from-env",
                "DATABASE_PATH": custom_db,
                "UPLOAD_FOLDER": custom_uploads,
                "APP_BASE_URL": "https://myoffice.pythonanywhere.com",
            }
            with patch.dict(os.environ, env_overrides, clear=False):
                app = create_app({"TESTING": True})
                self.assertEqual(app.config["SECRET_KEY"], "prod-secret-from-env")
                self.assertEqual(app.config["DATABASE_PATH"], os.path.abspath(custom_db))
                self.assertEqual(app.config["UPLOAD_FOLDER"], os.path.abspath(custom_uploads))
                self.assertTrue(os.path.isfile(custom_db))
                self.assertTrue(os.path.isdir(custom_uploads))

                client = app.test_client()
                qr_resp = client.get("/admin/qr")
                self.assertEqual(qr_resp.status_code, 200)
                self.assertIn(
                    "https://myoffice.pythonanywhere.com/purchase",
                    qr_resp.get_data(as_text=True),
                )

    def test_proxy_fix_generates_https_qr_url_behind_reverse_proxy(self):
        """Verify ProxyFix honors X-Forwarded-Proto: https on PythonAnywhere."""
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(
                {
                    "TESTING": True,
                    "DATABASE_PATH": os.path.join(tmp, "db.sqlite3"),
                    "UPLOAD_FOLDER": os.path.join(tmp, "uploads"),
                    "APP_BASE_URL": "",
                }
            )
            client = app.test_client()
            resp = client.get(
                "/admin/qr",
                headers={
                    "Host": "teamgallon.pythonanywhere.com",
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-Host": "teamgallon.pythonanywhere.com",
                },
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn(
                "https://teamgallon.pythonanywhere.com/purchase",
                resp.get_data(as_text=True),
            )

    def test_wsgi_entry_point_exposes_application_callable(self):
        """Verify wsgi.py exposes a valid WSGI `application` object."""
        with tempfile.TemporaryDirectory() as tmp:
            env_overrides = {
                "DATABASE_PATH": os.path.join(tmp, "wsgi.db"),
                "UPLOAD_FOLDER": os.path.join(tmp, "uploads"),
            }
            with patch.dict(os.environ, env_overrides, clear=False):
                import wsgi

                importlib.reload(wsgi)
                self.assertTrue(callable(wsgi.application))
                client = wsgi.application.test_client()
                self.assertEqual(client.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()

