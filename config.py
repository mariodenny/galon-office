import os
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Load environment variables from .env if present
load_dotenv(os.path.join(BASE_DIR, ".env"))

WIB = ZoneInfo("Asia/Jakarta")


def build_config_dict() -> dict:
    """Build configuration dictionary dynamically from environment variables using absolute paths."""
    load_dotenv(os.path.join(BASE_DIR, ".env"))

    data_dir = os.path.abspath(
        os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data"))
    )
    database_path = os.path.abspath(
        os.environ.get("DATABASE_PATH", os.path.join(data_dir, "gallon_tracker.db"))
    )
    upload_folder = os.path.abspath(
        os.environ.get("UPLOAD_FOLDER", os.path.join(data_dir, "uploads"))
    )

    raw_volume = os.environ.get("GALLON_VOLUME_LITERS", "19").strip()
    try:
        gallon_volume_liters = max(1.0, float(raw_volume))
    except ValueError:
        gallon_volume_liters = 19.0

    return {
        "SECRET_KEY": os.environ.get(
            "SECRET_KEY", "dev-office-gallon-tracker-key-change-in-prod"
        ),
        "DATA_DIR": data_dir,
        "DATABASE_PATH": database_path,
        "UPLOAD_FOLDER": upload_folder,
        "MAX_CONTENT_LENGTH": int(
            os.environ.get("MAX_CONTENT_LENGTH", 5 * 1024 * 1024)
        ),
        "ALLOWED_IMAGE_EXTENSIONS": {"jpg", "jpeg", "png", "webp"},
        "TIMEZONE_NAME": "Asia/Jakarta",
        "APP_BASE_URL": os.environ.get("APP_BASE_URL", "").strip().rstrip("/"),
        "DUPLICATE_COOLDOWN_SECONDS": int(
            os.environ.get("DUPLICATE_COOLDOWN_SECONDS", 60)
        ),
        "GALLON_VOLUME_LITERS": gallon_volume_liters,
    }
