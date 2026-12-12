import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from app.config import DB_PATH, DATA_DIR


def connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db_session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db_session() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS vehicles (
          id TEXT PRIMARY KEY, make TEXT NOT NULL, model TEXT NOT NULL, generation TEXT,
          trim TEXT, year_start INTEGER NOT NULL, year_end INTEGER NOT NULL, engine TEXT,
          fuel TEXT, transmission TEXT, body TEXT, msrp_usd REAL NOT NULL,
          vehicle_class TEXT DEFAULT 'mainstream', image_path TEXT, source TEXT DEFAULT 'admin',
          active INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_vehicles_make ON vehicles(make);
        CREATE INDEX IF NOT EXISTS idx_vehicles_model ON vehicles(model);
        CREATE TABLE IF NOT EXISTS fx_rates (
          currency_code TEXT PRIMARY KEY, units_per_usd REAL NOT NULL CHECK(units_per_usd > 0),
          as_of TEXT, source TEXT, status TEXT DEFAULT 'UNVERIFIED', updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS valuations (
          id TEXT PRIMARY KEY, created_at TEXT NOT NULL, vehicle_id TEXT,
          country_code TEXT NOT NULL, currency_code TEXT NOT NULL,
          payload_json TEXT NOT NULL, result_json TEXT NOT NULL,
          owner_session TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_valuations_created ON valuations(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_valuations_owner ON valuations(owner_session, created_at DESC);
        CREATE TABLE IF NOT EXISTS market_comparables (
          id TEXT PRIMARY KEY, vehicle_id TEXT NOT NULL, country_code TEXT NOT NULL,
          sale_year INTEGER NOT NULL, mileage_km REAL NOT NULL, price REAL NOT NULL CHECK(price > 0),
          currency_code TEXT NOT NULL, sold_at TEXT NOT NULL, source TEXT NOT NULL,
          verified INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_comparables_lookup ON market_comparables(vehicle_id,country_code,verified,sale_year);
        CREATE TABLE IF NOT EXISTS country_market_factors (
          country_code TEXT PRIMARY KEY, factor REAL NOT NULL CHECK(factor >= 0.5 AND factor <= 2.0),
          as_of TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'INDICATIVE',
          updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS guest_uploads (
          image_path TEXT PRIMARY KEY, owner_session TEXT NOT NULL, created_at TEXT NOT NULL,
          attached_valuation_id TEXT
        );
        CREATE TABLE IF NOT EXISTS country_repair_factors (
          country_code TEXT PRIMARY KEY, factor REAL NOT NULL CHECK(factor >= 0.25 AND factor <= 5.0),
          as_of TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'INDICATIVE',
          updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_guest_uploads_owner ON guest_uploads(owner_session, created_at);
        CREATE TABLE IF NOT EXISTS vehicle_photos (
          id TEXT PRIMARY KEY, vehicle_id TEXT NOT NULL, image_path TEXT NOT NULL,
          view_type TEXT NOT NULL DEFAULT 'exterior', caption TEXT, source_note TEXT NOT NULL,
          license_confirmed INTEGER NOT NULL DEFAULT 0, is_primary INTEGER NOT NULL DEFAULT 0,
          sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
          FOREIGN KEY(vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_vehicle_photos_vehicle ON vehicle_photos(vehicle_id, sort_order, created_at);
        """)
        valuation_columns = {row[1] for row in conn.execute("PRAGMA table_info(valuations)").fetchall()}
        if "owner_session" not in valuation_columns:
            conn.execute("ALTER TABLE valuations ADD COLUMN owner_session TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_valuations_owner ON valuations(owner_session, created_at DESC)")

        seed_path = DATA_DIR / "vehicles.json"
        if seed_path.exists():
            vehicles = json.loads(seed_path.read_text(encoding="utf-8"))
            now = datetime.now(timezone.utc).isoformat()
            for v in vehicles:
                conn.execute("""INSERT OR IGNORE INTO vehicles
                    (id,make,model,generation,trim,year_start,year_end,engine,fuel,transmission,body,msrp_usd,vehicle_class,image_path,source,active,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
                    (v["id"],v["make"],v["model"],v.get("generation"),v.get("trim"),v["year_start"],v["year_end"],v.get("engine"),v.get("fuel"),v.get("transmission"),v.get("body"),v["msrp_usd"],v.get("class","mainstream"),v.get("image_path"),v.get("source","seed_reference"),now))
        rates_path = DATA_DIR / "fx_rates.json"
        if rates_path.exists():
            rates = json.loads(rates_path.read_text(encoding="utf-8"))
            now = datetime.now(timezone.utc).isoformat()
            for code, rate in rates.get("rates", {}).items():
                conn.execute("INSERT OR IGNORE INTO fx_rates(currency_code,units_per_usd,as_of,source,status,updated_at) VALUES (?,?,?,?,?,?)",
                             (code, float(rate), rates.get("as_of"), rates.get("notice"), rates.get("status","DEMO"), now))
