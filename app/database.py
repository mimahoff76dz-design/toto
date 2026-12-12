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
        vehicle_columns = {row[1] for row in conn.execute("PRAGMA table_info(vehicles)").fetchall()}
        for column, declaration in {
            "pricing_available": "INTEGER NOT NULL DEFAULT 1",
            "catalog_engine_id": "TEXT",
            "data_license": "TEXT",
            "source_url": "TEXT",
        }.items():
            if column not in vehicle_columns:
                conn.execute(f"ALTER TABLE vehicles ADD COLUMN {column} {declaration}")

        # Normalized catalogue: model -> generation -> engine. Legacy vehicles remain
        # the valuation-facing records, while catalog_engine_id links each engine row.
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS catalog_models (
          id TEXT PRIMARY KEY, make TEXT NOT NULL, model TEXT NOT NULL,
          year_start INTEGER, year_end INTEGER, source TEXT NOT NULL,
          source_url TEXT NOT NULL, data_license TEXT NOT NULL, imported_at TEXT NOT NULL,
          UNIQUE(make, model)
        );
        CREATE INDEX IF NOT EXISTS idx_catalog_models_make ON catalog_models(make);
        CREATE TABLE IF NOT EXISTS catalog_generations (
          id TEXT PRIMARY KEY, model_id TEXT NOT NULL, generation TEXT NOT NULL,
          year_start INTEGER, year_end INTEGER, body_type TEXT,
          UNIQUE(model_id, generation),
          FOREIGN KEY(model_id) REFERENCES catalog_models(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_catalog_generations_model ON catalog_generations(model_id);
        CREATE TABLE IF NOT EXISTS catalog_engines (
          id TEXT PRIMARY KEY, generation_id TEXT NOT NULL, engine_label TEXT NOT NULL,
          fuel_type TEXT, cylinders INTEGER, displacement_cc REAL, power_hp REAL,
          torque_nm REAL, transmission TEXT, drivetrain TEXT, zero_to_100_s REAL,
          top_speed_kmh REAL, fuel_economy_combined_l100 REAL,
          length_mm REAL, width_mm REAL, height_mm REAL, wheelbase_mm REAL,
          curb_weight_kg REAL, raw_specs_json TEXT NOT NULL DEFAULT '{}',
          source TEXT NOT NULL, source_url TEXT NOT NULL, data_license TEXT NOT NULL,
          imported_at TEXT NOT NULL,
          UNIQUE(generation_id, engine_label, fuel_type, transmission, drivetrain),
          FOREIGN KEY(generation_id) REFERENCES catalog_generations(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_catalog_engines_generation ON catalog_engines(generation_id);
        CREATE TABLE IF NOT EXISTS catalog_photos (
          id TEXT PRIMARY KEY, model_id TEXT, generation_id TEXT, engine_id TEXT,
          image_path TEXT NOT NULL, caption TEXT, author TEXT, license TEXT NOT NULL,
          source_url TEXT NOT NULL, attribution TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,
          FOREIGN KEY(model_id) REFERENCES catalog_models(id) ON DELETE CASCADE,
          FOREIGN KEY(generation_id) REFERENCES catalog_generations(id) ON DELETE CASCADE,
          FOREIGN KEY(engine_id) REFERENCES catalog_engines(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_catalog_photos_model ON catalog_photos(model_id, generation_id);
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
