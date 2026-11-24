import os
import sqlite3
from datetime import datetime
from flask import current_app, g
from config import WIB

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    purchased_at DATETIME NOT NULL,
    photo_path VARCHAR(255) NOT NULL,
    created_at DATETIME NOT NULL,
    FOREIGN KEY (employee_id) REFERENCES employees (id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_purchases_purchased_at
    ON purchases (purchased_at DESC, id DESC);
"""

DEFAULT_EMPLOYEES = [
    "Denny",
    "Employee 2",
    "Employee 3",
]


def now_wib() -> datetime:
    """Return current server timestamp in Asia/Jakarta (WIB)."""
    return datetime.now(WIB)


def format_db_timestamp(dt: datetime | None = None) -> str:
    """Format a datetime as 'YYYY-MM-DD HH:MM:SS' in Asia/Jakarta timezone."""
    target = dt.astimezone(WIB) if dt is not None else now_wib()
    return target.strftime("%Y-%m-%d %H:%M:%S")


def get_db() -> sqlite3.Connection:
    """Get or create a request-scoped SQLite connection with foreign keys enabled."""
    if "db" not in g:
        db_path = current_app.config["DATABASE_PATH"]
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    """Close the request-scoped SQLite connection at the end of a request."""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(app) -> None:
    """Ensure persistent directories, schema, and initial 3-employee seed data exist."""
    db_path = app.config["DATABASE_PATH"]
    upload_folder = app.config["UPLOAD_FOLDER"]

    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    os.makedirs(upload_folder, exist_ok=True)

    conn = sqlite3.connect(db_path)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)

        existing_count = conn.execute("SELECT COUNT(*) AS cnt FROM employees").fetchone()["cnt"]
        if existing_count == 0:
            timestamp = format_db_timestamp()
            conn.executemany(
                "INSERT INTO employees (name, is_active, created_at) VALUES (?, 1, ?)",
                [(name, timestamp) for name in DEFAULT_EMPLOYEES],
            )
        conn.commit()
    finally:
        conn.close()

