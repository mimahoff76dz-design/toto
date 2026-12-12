from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
PRIVATE_UPLOAD_DIR = Path(os.getenv("FAIR_VALUE_PRIVATE_UPLOAD_DIR", str(DATA_DIR / "private_uploads")))
DB_PATH = Path(os.getenv("FAIR_VALUE_DB", str(BASE_DIR / "fair_value.sqlite3")))
ADMIN_KEY = os.getenv("FAIR_VALUE_ADMIN_KEY", "")
APP_ENV = os.getenv("APP_ENV", "development")
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
