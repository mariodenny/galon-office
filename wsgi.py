"""
WSGI entry point for PythonAnywhere and WSGI-compatible servers.

PythonAnywhere expects a WSGI callable named `application`.
"""
import os
import sys

PROJECT_DIR = os.path.abspath(os.path.dirname(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from app import create_app  # noqa: E402

application = create_app()

