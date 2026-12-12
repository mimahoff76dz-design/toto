import json
import csv
import hashlib
import uuid
import zipfile
import stat
import hmac
import re
import pycountry
from collections import defaultdict
from datetime import datetime, timezone, date
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Request, Form
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.gzip import GZipMiddleware
from PIL import Image
from io import BytesIO

from app.config import BASE_DIR, STATIC_DIR, PRIVATE_UPLOAD_DIR, MAX_UPLOAD_BYTES, ADMIN_KEY, APP_ENV
from app.database import init_db, db_session
from app.countries import COUNTRIES, COUNTRY_BY_CODE
from app.schemas import ValuationRequest, FxRateUpdate, VehicleCreate, ComparableCreate, MarketFactorUpdate
from app.valuation import calculate_valuation
from app.reports import build_pdf
from app.quality import build_quality_report

@asynccontextmanager
async def lifespan(application: FastAPI):
    if APP_ENV == "production" and len(ADMIN_KEY) < 32:
        raise RuntimeError("Configurez FAIR_VALUE_ADMIN_KEY avec au moins 32 caractères aléatoires avant le lancement en production.")
    init_db()
    yield

app = FastAPI(
    title="FAIR VALUE — Global Automotive Valuation",
    description="Moteur autonome d'estimation automobile. Référentiels locaux, calcul explicable et administration des données.",
    version="0.3.1",
    docs_url="/api/docs",
    redoc_url=None,
    lifespan=lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=800)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
(STATIC_DIR / "uploads").mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

def require_admin(x_admin_key: str | None):
    if not ADMIN_KEY or not x_admin_key or not hmac.compare_digest(x_admin_key, ADMIN_KEY):
        raise HTTPException(status_code=401, detail="Clé administrateur invalide ou manquante.")


@app.middleware("http")
async def guest_session_and_security_headers(request: Request, call_next):
    session_id = request.cookies.get("fv_guest", "")
    valid_session = bool(re.fullmatch(r"[0-9a-f]{32}", session_id))
    if not valid_session:
        session_id = uuid.uuid4().hex
    request.state.owner_session = session_id
    response = await call_next(request)
    if not valid_session:
        response.set_cookie(
            "fv_guest", session_id, max_age=60 * 60 * 24 * 365,
            httponly=True, secure=(APP_ENV == "production"), samesite="lax", path="/"
        )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def validate_vehicle_image_path(image_path: str):
    if image_path == "/static/car-placeholder.svg":
        return
    relative = image_path.removeprefix("/")
    resolved = (BASE_DIR / relative).resolve()
    static_root = STATIC_DIR.resolve()
    if static_root not in resolved.parents or not resolved.is_file():
        raise HTTPException(status_code=422, detail="La photo doit déjà exister dans le stockage local /static/. Utilisez la galerie FAIR DATA pour l'importer.")


def row_to_vehicle(row):
    if not row:
        return None
    d = dict(row)
    d["active"] = bool(d.get("active", 1))
    d["pricing_available"] = bool(d.get("pricing_available", float(d.get("msrp_usd") or 0) > 0))
    return d


@app.get("/service-worker.js", include_in_schema=False)
def service_worker():
    return FileResponse(STATIC_DIR / "service-worker.js", media_type="application/javascript", headers={"Service-Worker-Allowed":"/"})


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("FAIR VALUE frontend missing", status_code=500)
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/api/health")
def health():
    with db_session() as conn:
        vehicles = conn.execute("SELECT COUNT(*) AS n FROM vehicles WHERE active=1").fetchone()["n"]
        valuations = conn.execute("SELECT COUNT(*) AS n FROM valuations").fetchone()["n"]
        rates = conn.execute("SELECT COUNT(*) AS n FROM fx_rates").fetchone()["n"]
        photos = conn.execute("SELECT COUNT(*) AS n FROM vehicle_photos").fetchone()["n"]
        models = conn.execute("SELECT COUNT(*) AS n FROM catalog_models").fetchone()["n"]
        generations = conn.execute("SELECT COUNT(*) AS n FROM catalog_generations").fetchone()["n"]
        engines = conn.execute("SELECT COUNT(*) AS n FROM catalog_engines").fetchone()["n"]
        model_photos = conn.execute("SELECT COUNT(*) AS n FROM catalog_photos WHERE verified=1").fetchone()["n"]
    return {"status":"ok","app":"FAIR VALUE","version":"0.3.1","database":"connected","catalogue_records":vehicles,"catalogue_models":models,"catalogue_generations":generations,"catalogue_engines":engines,"catalogue_model_photos":model_photos,"fx_records":rates,"vehicle_photos":photos,"valuations_saved":valuations,"external_apis":False}


@app.get("/api/meta")
def meta():
    with db_session() as conn:
        rates = [dict(r) for r in conn.execute("SELECT currency_code,units_per_usd,as_of,source,status FROM fx_rates ORDER BY currency_code").fetchall()]
        counts = conn.execute("SELECT COUNT(*) AS n FROM vehicles WHERE active=1").fetchone()["n"]
        model_count = conn.execute("SELECT COUNT(*) AS n FROM catalog_models").fetchone()["n"]
        generation_count = conn.execute("SELECT COUNT(*) AS n FROM catalog_generations").fetchone()["n"]
        engine_count = conn.execute("SELECT COUNT(*) AS n FROM catalog_engines").fetchone()["n"]
    currencies = {}
    for c in COUNTRIES:
        currencies.setdefault(c["currency"], {"code":c["currency"],"symbol":c["currency_symbol"],"name":c["currency_name"]})
    return {
        "countries":COUNTRIES,
        "currencies":sorted(currencies.values(), key=lambda x:x["code"]),
        "fx_rates":rates,
        "catalogue_count":counts,
        "catalogue_coverage":"hierarchical_2016_2026" if model_count else "starter",
        "catalogue_models":model_count,
        "catalogue_generations":generation_count,
        "catalogue_engines":engine_count,
        "rates_notice":"Les taux fournis avec la version de démonstration ne sont pas des cotations actuelles. Les mettre à jour via l'administration avant toute décision financière.",
        "data_notice":"Le catalogue hiérarchique est un référentiel technique. Les prix non vérifiés ne sont jamais utilisés pour calculer une estimation."
    }


@app.post("/api/admin/catalog/import-hierarchy")
async def import_hierarchical_catalog(
    file: UploadFile = File(...),
    source_url: str = Form(...),
    data_license: str = Form(...),
    source_name: str = Form("vehicle-makes-models / autoevolution"),
    x_admin_key: str | None = Header(default=None),
):
    """Import generation/engine rows from an attributed CSV dataset."""
    require_admin(x_admin_key)
    if not source_url.strip() or not data_license.strip():
        raise HTTPException(status_code=422, detail="La source et la licence sont obligatoires.")
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Fournissez un fichier CSV.")
    raw = await file.read(100 * 1024 * 1024 + 1)
    if len(raw) > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV limité à 100 Mo.")
    try:
        decoded = raw.decode("utf-8-sig")
        try:
            dialect = csv.Sniffer().sniff(decoded[:8192], delimiters=",;\\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(decoded.splitlines(), dialect=dialect)
        required = {"make", "model", "generation", "gen_year_start", "gen_year_end", "engine_label"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("Colonnes requises absentes : " + ", ".join(sorted(required)))
        records = list(reader)
        if len(records) > 100000:
            raise ValueError("100 000 lignes maximum par import.")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"CSV invalide : {exc}")

    now = datetime.now(timezone.utc).isoformat()
    models_seen, generations_seen, engines_seen, variants_seen = set(), set(), set(), set()
    skipped = 0
    def number(row, key):
        value = (row.get(key) or "").strip()
        if not value:
            return None
        try:
            return float(value.replace(",", "."))
        except ValueError:
            return None
    def stable_id(*parts):
        return hashlib.sha256("|".join(str(p or "").strip().casefold() for p in parts).encode("utf-8")).hexdigest()[:24]
    with db_session() as conn:
        for row in records:
            make, model = (row.get("make") or "").strip(), (row.get("model") or "").strip()
            generation = (row.get("generation") or "").strip()
            engine_label = (row.get("engine_label") or "").strip()
            start, end = number(row, "gen_year_start"), number(row, "gen_year_end")
            # An empty end year means the generation is still current in the source.
            end = end if end is not None else 2026
            if not make or not model or not generation or not engine_label or start is None:
                skipped += 1
                continue
            start, end = int(start), int(end)
            if end < 2016 or start > 2026 or end < start:
                skipped += 1
                continue
            # Exclude clearly non-passenger categories, retain cars/SUVs/vans/pickups.
            body = (row.get("body_type") or "").strip()
            if re.search(r"motorcycle|scooter|bus|coach|tractor|heavy truck|semi.?truck", body, re.I):
                skipped += 1
                continue
            model_id = "mdl-" + stable_id(make, model)
            generation_id = "gen-" + stable_id(make, model, generation)
            engine_id = "eng-" + stable_id(make, model, generation, engine_label, row.get("fuel_type"), row.get("transmission"), row.get("drivetrain"))
            models_seen.add(model_id); generations_seen.add(generation_id); engines_seen.add(engine_id)
            conn.execute("""INSERT OR IGNORE INTO catalog_models
                (id,make,model,year_start,year_end,source,source_url,data_license,imported_at)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (model_id,make,model,start,end,source_name,source_url,data_license,now))
            conn.execute("""INSERT OR IGNORE INTO catalog_generations
                (id,model_id,generation,year_start,year_end,body_type)
                VALUES(?,?,?,?,?,?)""",
                (generation_id,model_id,generation,start,end,body or None))
            conn.execute("UPDATE catalog_models SET year_start=MIN(year_start,?), year_end=MAX(year_end,?) WHERE id=?",
                         (start,end,model_id))
            numeric = {key:number(row,key) for key in (
                "cylinders","displacement_cc","power_hp","torque_nm","zero_to_100_s",
                "top_speed_kmh","fuel_economy_combined_l100","length_mm","width_mm",
                "height_mm","wheelbase_mm","curb_weight_kg")}
            specs = {k:(v if v is not None else row.get(k)) for k,v in numeric.items()}
            conn.execute("""INSERT OR IGNORE INTO catalog_engines
                (id,generation_id,engine_label,fuel_type,cylinders,displacement_cc,power_hp,
                 torque_nm,transmission,drivetrain,zero_to_100_s,top_speed_kmh,
                 fuel_economy_combined_l100,length_mm,width_mm,height_mm,wheelbase_mm,
                 curb_weight_kg,raw_specs_json,source,source_url,data_license,imported_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (engine_id,generation_id,engine_label,(row.get("fuel_type") or "").strip() or None,
                 numeric["cylinders"],numeric["displacement_cc"],numeric["power_hp"],numeric["torque_nm"],
                 (row.get("transmission") or "").strip() or None,(row.get("drivetrain") or "").strip() or None,
                 numeric["zero_to_100_s"],numeric["top_speed_kmh"],numeric["fuel_economy_combined_l100"],
                 numeric["length_mm"],numeric["width_mm"],numeric["height_mm"],numeric["wheelbase_mm"],
                 numeric["curb_weight_kg"],json.dumps(specs,ensure_ascii=False),source_name,source_url,data_license,now))
            vehicle_id = "vehicle-" + engine_id
            fuel = (row.get("fuel_type") or "").strip() or None
            transmission = (row.get("transmission") or "").strip() or None
            conn.execute("""INSERT OR IGNORE INTO vehicles
                (id,make,model,generation,trim,year_start,year_end,engine,fuel,transmission,body,
                 msrp_usd,vehicle_class,image_path,source,active,updated_at,pricing_available,
                 catalog_engine_id,data_license,source_url)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,0,'mainstream','/static/car-placeholder.svg',?,1,?,0,?,?,?)""",
                (vehicle_id,make,model,generation,engine_label,start,end,engine_label,fuel,transmission,
                 body or None,source_name,now,engine_id,data_license,source_url))
            variants_seen.add(vehicle_id)
    return {
        "models_upserted":len(models_seen),"generations_upserted":len(generations_seen),
        "engines_upserted":len(engines_seen),"catalogue_only_variants":len(variants_seen),
        "skipped_rows":skipped,"source":source_name,"license":data_license,
        "notice":"Les variantes importées sans MSRP vérifié sont consultables mais non valorisables."
    }


@app.post("/api/admin/catalog/models/{model_id}/photos")
async def upload_catalog_model_photo(
    model_id: str,
    file: UploadFile = File(...),
    author: str = Form(""),
    license_name: str = Form(...),
    source_url: str = Form(...),
    attribution: str = Form(...),
    caption: str = Form(""),
    rights_confirmed: bool = Form(False),
    x_admin_key: str | None = Header(default=None),
):
    require_admin(x_admin_key)
    if not rights_confirmed or not all(v.strip() for v in (license_name, source_url, attribution)):
        raise HTTPException(status_code=422, detail="Confirmez les droits et renseignez licence, source URL et attribution.")
    allowed = {"image/jpeg":"JPEG","image/png":"PNG","image/webp":"WEBP"}
    if file.content_type not in allowed:
        raise HTTPException(status_code=415, detail="Format accepté : JPEG, PNG ou WebP.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image limitée à 8 Mo.")
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format != allowed[file.content_type]:
                raise ValueError("Type MIME et contenu différents.")
            image.verify()
        with Image.open(BytesIO(content)) as image:
            image.load()
            if image.width < 120 or image.height < 80 or image.width * image.height > 40_000_000:
                raise ValueError("Dimensions non autorisées.")
            if image.mode not in ("RGB","RGBA"):
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, format="WEBP", quality=88, method=6)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Image invalide : {exc}")
    with db_session() as conn:
        if not conn.execute("SELECT 1 FROM catalog_models WHERE id=?", (model_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Modèle introuvable.")
    folder = STATIC_DIR / "uploads" / "catalog-gallery"
    folder.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.webp"
    path = folder / filename
    path.write_bytes(output.getvalue())
    photo_id = "CPH-" + uuid.uuid4().hex[:16].upper()
    try:
        with db_session() as conn:
            conn.execute("""INSERT INTO catalog_photos
                (id,model_id,image_path,caption,author,license,source_url,attribution,verified,created_at)
                VALUES(?,?,?,?,?,?,?,?,1,?)""",
                (photo_id,model_id,f"/static/uploads/catalog-gallery/{filename}",caption.strip() or file.filename or "Photo du modèle",author.strip() or None,license_name.strip(),source_url.strip(),attribution.strip(),datetime.now(timezone.utc).isoformat()))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"id":photo_id,"model_id":model_id,"image_path":f"/static/uploads/catalog-gallery/{filename}","license":license_name,"source_url":source_url,"attribution":attribution}


@app.get("/api/catalog/models/{model_id}/photos")
def catalog_model_photos(model_id: str):
    with db_session() as conn:
        if not conn.execute("SELECT 1 FROM catalog_models WHERE id=?", (model_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Modèle introuvable.")
        rows = conn.execute("""SELECT * FROM catalog_photos WHERE model_id=? AND verified=1
            ORDER BY created_at DESC""", (model_id,)).fetchall()
    return {"model_id":model_id,"photos":[dict(r) for r in rows]}


@app.get("/api/catalog/models")
def catalog_models(q: str | None = None, brand: str | None = None, limit: int = 100, offset: int = 0):
    limit = max(1, min(500, limit))
    offset = max(0, offset)
    clauses, params = [], []
    if brand:
        clauses.append("m.make = ?"); params.append(brand)
    if q:
        clauses.append("(m.make LIKE ? OR m.model LIKE ?)"); params.extend([f"%{q}%", f"%{q}%"])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with db_session() as conn:
        rows = conn.execute("""SELECT m.*, COUNT(DISTINCT g.id) AS generation_count,
            COUNT(DISTINCT e.id) AS engine_count,
            (SELECT COUNT(*) FROM catalog_photos p WHERE p.model_id=m.id AND p.verified=1) AS photo_count
            FROM catalog_models m
            LEFT JOIN catalog_generations g ON g.model_id=m.id
            LEFT JOIN catalog_engines e ON e.generation_id=g.id""" + where +
            " GROUP BY m.id ORDER BY m.make COLLATE NOCASE,m.model COLLATE NOCASE LIMIT ? OFFSET ?",
            params + [limit, offset]).fetchall()
        total = conn.execute("SELECT COUNT(*) n FROM catalog_models m" + where, params).fetchone()["n"]
    return {"total": total, "limit": limit, "offset": offset, "items": [dict(r) for r in rows]}


@app.get("/api/catalog/models/{model_id}/generations")
def catalog_model_generations(model_id: str):
    with db_session() as conn:
        model = conn.execute("SELECT * FROM catalog_models WHERE id=?", (model_id,)).fetchone()
        if not model:
            raise HTTPException(status_code=404, detail="Modèle introuvable.")
        rows = conn.execute("""SELECT g.*, COUNT(e.id) AS engine_count
            FROM catalog_generations g LEFT JOIN catalog_engines e ON e.generation_id=g.id
            WHERE g.model_id=? GROUP BY g.id ORDER BY g.year_start,g.generation""", (model_id,)).fetchall()
    return {"model": dict(model), "generations": [dict(r) for r in rows]}


@app.get("/api/catalog/generations/{generation_id}/engines")
def catalog_generation_engines(generation_id: str):
    with db_session() as conn:
        generation = conn.execute("SELECT * FROM catalog_generations WHERE id=?", (generation_id,)).fetchone()
        if not generation:
            raise HTTPException(status_code=404, detail="Génération introuvable.")
        rows = conn.execute("SELECT * FROM catalog_engines WHERE generation_id=? ORDER BY engine_label", (generation_id,)).fetchall()
    return {"generation": dict(generation), "engines": [dict(r) for r in rows]}


@app.get("/api/brands")
def brands():
    with db_session() as conn:
        rows = conn.execute("SELECT make, COUNT(*) AS model_count FROM vehicles WHERE active=1 GROUP BY make ORDER BY make COLLATE NOCASE").fetchall()
    return [{"name":r["make"],"model_count":r["model_count"]} for r in rows]


@app.get("/api/vehicles")
def vehicles(brand: str | None = None, q: str | None = None, limit: int = 250, offset: int = 0):
    limit = max(1, min(5000, limit))
    offset = max(0, offset)
    clauses = ["active=1"]
    params = []
    if brand:
        clauses.append("make = ?")
        params.append(brand)
    if q:
        clauses.append("(make LIKE ? OR model LIKE ? OR generation LIKE ? OR trim LIKE ?)")
        term = f"%{q}%"
        params.extend([term, term, term, term])
    sql = "SELECT vehicles.*, (SELECT COUNT(*) FROM vehicle_photos p WHERE p.vehicle_id=vehicles.id) AS photo_count FROM vehicles WHERE " + " AND ".join(clauses) + " ORDER BY make COLLATE NOCASE, model COLLATE NOCASE LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [row_to_vehicle(r) for r in rows]


@app.get("/api/vehicles/{vehicle_id}")
def get_vehicle(vehicle_id: str):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM vehicles WHERE id=? AND active=1", (vehicle_id,)).fetchone()
        photo_count = conn.execute("SELECT COUNT(*) AS n FROM vehicle_photos WHERE vehicle_id=?", (vehicle_id,)).fetchone()["n"]
    vehicle = row_to_vehicle(row)
    if not vehicle:
        raise HTTPException(status_code=404, detail="Véhicule non trouvé dans le catalogue.")
    vehicle["photo_count"] = photo_count
    return vehicle


@app.get("/api/vehicles/{vehicle_id}/photos")
def get_vehicle_photos(vehicle_id: str):
    with db_session() as conn:
        vehicle = conn.execute("SELECT id, make, model, generation, trim, image_path FROM vehicles WHERE id=? AND active=1", (vehicle_id,)).fetchone()
        if not vehicle:
            raise HTTPException(status_code=404, detail="Véhicule non trouvé dans le catalogue.")
        rows = conn.execute("""SELECT id, image_path, view_type, caption, source_note, is_primary, sort_order, created_at
          FROM vehicle_photos WHERE vehicle_id=? ORDER BY is_primary DESC, sort_order ASC, created_at ASC""", (vehicle_id,)).fetchall()
    photos = [dict(row) for row in rows]
    for photo in photos:
        photo["is_primary"] = bool(photo.get("is_primary"))
    # An existing non-placeholder cover image is also part of the local gallery.
    cover = vehicle["image_path"] or ""
    if cover.startswith("/static/") and not cover.endswith("car-placeholder.svg") and not any(p["image_path"] == cover for p in photos):
        photos.insert(0, {"id":None,"image_path":cover,"view_type":"exterior","caption":"Photo principale de la fiche","source_note":"Image de couverture existante","is_primary":True,"sort_order":-1,"created_at":None})
    return {"vehicle_id":vehicle_id,"vehicle_name":" ".join(filter(None,[vehicle["make"],vehicle["model"],vehicle["generation"],vehicle["trim"]])),"photos":photos,"photo_count":len(photos),"views":["exterior","interior","detail","press","other"]}


@app.post("/api/photos")
async def upload_photo(request: Request, file: UploadFile = File(...)):
    allowed_formats = {"image/jpeg":"JPEG", "image/png":"PNG", "image/webp":"WEBP"}
    if file.content_type not in allowed_formats:
        raise HTTPException(status_code=415, detail="Format accepté : JPEG, PNG ou WebP.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image trop volumineuse (8 Mo maximum).")
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format != allowed_formats[file.content_type]:
                raise ValueError("Le type MIME ne correspond pas au contenu réel.")
            image.verify()
        with Image.open(BytesIO(content)) as image:
            image.load()
            if image.width < 120 or image.height < 80 or image.width * image.height > 40_000_000:
                raise ValueError("Dimensions non autorisées (minimum 120 × 80, maximum 40 mégapixels).")
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, format="WEBP", quality=86, method=6)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Fichier image invalide : {exc}")
    filename = f"{uuid.uuid4().hex}.webp"
    PRIVATE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = PRIVATE_UPLOAD_DIR / filename
    path.write_bytes(output.getvalue())
    try:
        with db_session() as conn:
            conn.execute("INSERT INTO guest_uploads(image_path,owner_session,created_at) VALUES(?,?,?)",
                         (filename, request.state.owner_session, datetime.now(timezone.utc).isoformat()))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    image_url = f"/api/photos/{filename}"
    return {"url":image_url,"filename":filename,"size_bytes":len(output.getvalue()),"format":"WEBP","access":"private-to-this-session"}


@app.get("/api/photos/{photo_id}")
def get_private_photo(photo_id: str, request: Request):
    if not re.fullmatch(r"[0-9a-f]{32}\.webp", photo_id):
        raise HTTPException(status_code=404, detail="Photo introuvable.")
    with db_session() as conn:
        owned = conn.execute("SELECT 1 FROM guest_uploads WHERE image_path=? AND owner_session=?", (photo_id, request.state.owner_session)).fetchone()
    if not owned:
        raise HTTPException(status_code=404, detail="Photo introuvable.")
    path = PRIVATE_UPLOAD_DIR / photo_id
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Fichier photo indisponible.")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff"})


@app.delete("/api/photos/{photo_id}")
def delete_private_photo(photo_id: str, request: Request):
    if not re.fullmatch(r"[0-9a-f]{32}\.webp", photo_id):
        raise HTTPException(status_code=404, detail="Photo introuvable.")
    with db_session() as conn:
        owned = conn.execute("SELECT 1 FROM guest_uploads WHERE image_path=? AND owner_session=?", (photo_id, request.state.owner_session)).fetchone()
        if not owned:
            raise HTTPException(status_code=404, detail="Photo introuvable.")
        attached = conn.execute("SELECT COUNT(*) n FROM guest_uploads WHERE image_path=? AND attached_valuation_id IS NOT NULL", (photo_id,)).fetchone()["n"]
        if attached:
            raise HTTPException(status_code=409, detail="Cette photo est liée à une estimation conservée et ne peut pas être supprimée.")
        conn.execute("DELETE FROM guest_uploads WHERE image_path=? AND owner_session=?", (photo_id, request.state.owner_session))
    (PRIVATE_UPLOAD_DIR / photo_id).unlink(missing_ok=True)
    return {"deleted":True}


@app.post("/api/admin/vehicles/{vehicle_id}/photos")
async def upload_vehicle_gallery(
    vehicle_id: str,
    files: List[UploadFile] = File(...),
    view_type: str = Form("exterior"),
    caption: str = Form(""),
    source_note: str = Form("Import FAIR DATA"),
    rights_confirmed: bool = Form(False),
    primary_index: int = Form(-1),
    x_admin_key: str | None = Header(default=None),
):
    require_admin(x_admin_key)
    allowed_views = {"exterior", "interior", "detail", "press", "other"}
    allowed_formats = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
    if view_type not in allowed_views:
        raise HTTPException(status_code=422, detail="Type de vue invalide.")
    if not rights_confirmed:
        raise HTTPException(status_code=422, detail="Confirmez que FAIR VALUE est autorisé à stocker et afficher ces images.")
    if not source_note.strip():
        raise HTTPException(status_code=422, detail="Indiquez la source ou la référence de licence des images.")
    if not files or len(files) > 40:
        raise HTTPException(status_code=413, detail="Import limité à 40 images par lot.")
    if primary_index < -1 or primary_index >= len(files):
        raise HTTPException(status_code=422, detail="L'index de la photo principale est invalide.")
    with db_session() as conn:
        exists = conn.execute("SELECT id FROM vehicles WHERE id=? AND active=1", (vehicle_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Véhicule inconnu. Créez d'abord sa fiche dans FAIR DATA.")

    prepared = []
    total_bytes = 0
    for upload in files:
        if upload.content_type not in allowed_formats:
            raise HTTPException(status_code=415, detail=f"Format non accepté pour {upload.filename or 'image'}.")
        content = await upload.read(MAX_UPLOAD_BYTES + 1)
        total_bytes += len(content)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"{upload.filename or 'Image'} dépasse 8 Mo.")
        if total_bytes > 80 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Un lot de photos est limité à 80 Mo au total.")
        try:
            with Image.open(BytesIO(content)) as check_image:
                if check_image.format != allowed_formats[upload.content_type]:
                    raise ValueError("le type MIME ne correspond pas au contenu réel")
                check_image.verify()
            with Image.open(BytesIO(content)) as image:
                image.load()
                if image.width < 120 or image.height < 80:
                    raise ValueError("résolution trop faible (minimum 120 × 80)")
                if image.width * image.height > 40_000_000:
                    raise ValueError("résolution excessive (40 mégapixels maximum)")
                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGB")
                output = BytesIO()
                image.save(output, format="WEBP", quality=88, method=6)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Image invalide ({upload.filename or 'fichier'}): {exc}")
        prepared.append({"bytes": output.getvalue(), "filename": upload.filename or "Photo du véhicule"})

    saved_paths = []
    saved = []
    upload_dir = STATIC_DIR / "uploads" / "vehicle-gallery"
    upload_dir.mkdir(parents=True, exist_ok=True)
    try:
        for index, item in enumerate(prepared):
            filename = f"{uuid.uuid4().hex}.webp"
            path = upload_dir / filename
            path.write_bytes(item["bytes"])
            saved_paths.append(path)
            saved.append({
                "id": "VPH-" + uuid.uuid4().hex[:16].upper(),
                "image_path": f"/static/uploads/vehicle-gallery/{filename}",
                "filename": item["filename"], "view_type": view_type,
                "caption": caption.strip() or item["filename"], "is_primary": index == primary_index
            })
        now = datetime.now(timezone.utc).isoformat()
        with db_session() as conn:
            existing_count = conn.execute("SELECT COUNT(*) AS n FROM vehicle_photos WHERE vehicle_id=?", (vehicle_id,)).fetchone()["n"]
            has_primary = conn.execute("SELECT COUNT(*) AS n FROM vehicle_photos WHERE vehicle_id=? AND is_primary=1", (vehicle_id,)).fetchone()["n"] > 0
            if primary_index >= 0:
                conn.execute("UPDATE vehicle_photos SET is_primary=0 WHERE vehicle_id=?", (vehicle_id,))
            elif not has_primary and saved:
                saved[0]["is_primary"] = True
            for index, photo in enumerate(saved):
                conn.execute("""INSERT INTO vehicle_photos(id,vehicle_id,image_path,view_type,caption,source_note,license_confirmed,is_primary,sort_order,created_at)
                  VALUES(?,?,?,?,?,?,1,?,?,?)""",
                  (photo["id"],vehicle_id,photo["image_path"],photo["view_type"],photo["caption"],source_note.strip(),int(photo["is_primary"]),existing_count+index,now))
                if photo["is_primary"]:
                    conn.execute("UPDATE vehicles SET image_path=?, updated_at=? WHERE id=?", (photo["image_path"],now,vehicle_id))
    except Exception:
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise
    return {"vehicle_id":vehicle_id,"uploaded":len(saved),"photos":saved,"message":"Galerie mise à jour. Les images sont maintenant stockées localement."}


@app.post("/api/admin/photo-library/import-zip")
async def import_vehicle_photo_zip(
    archive: UploadFile = File(...),
    source_note: str = Form(""),
    rights_confirmed: bool = Form(False),
    x_admin_key: str | None = Header(default=None),
):
    """Import images for many catalogue entries using vehicle_id/view_type/file layout."""
    require_admin(x_admin_key)
    if not rights_confirmed:
        raise HTTPException(status_code=422, detail="Confirmez les droits d’utilisation de toutes les images de l’archive.")
    if not source_note.strip():
        raise HTTPException(status_code=422, detail="Indiquez la source ou la référence de licence de l’archive.")
    if not (archive.filename or "").lower().endswith(".zip"):
        raise HTTPException(status_code=415, detail="Veuillez fournir une archive ZIP.")
    archive.file.seek(0, 2)
    archive_size = archive.file.tell()
    archive.file.seek(0)
    if archive_size > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Archive ZIP limitée à 100 Mo.")
    allowed_views = {"exterior", "interior", "detail", "press", "other"}
    allowed_exts = {".jpg", ".jpeg", ".png", ".webp"}
    max_files, max_uncompressed = 2000, 250 * 1024 * 1024
    saved_paths = []
    prepared = []
    try:
        with zipfile.ZipFile(archive.file) as zf:
            entries = [info for info in zf.infolist() if not info.is_dir()]
            if not entries or len(entries) > max_files:
                raise HTTPException(status_code=413, detail=f"L’archive doit contenir de 1 à {max_files} images.")
            if sum(info.file_size for info in entries) > max_uncompressed:
                raise HTTPException(status_code=413, detail="Taille décompressée totale supérieure à 250 Mo.")
            with db_session() as conn:
                known_ids = {r["id"] for r in conn.execute("SELECT id FROM vehicles WHERE active=1").fetchall()}
                for info in entries:
                    name = info.filename
                    pure = Path(name)
                    # Reject absolute paths, traversal, Windows separators and symlinks.
                    if pure.is_absolute() or ".." in pure.parts or "\\" in name or (info.external_attr >> 16) & 0o170000 == stat.S_IFLNK:
                        raise HTTPException(status_code=400, detail=f"Chemin dangereux dans l’archive : {name}")
                    parts = pure.parts
                    if len(parts) != 3:
                        raise HTTPException(status_code=422, detail=f"Chemin invalide : {name}. Format attendu : vehicle_id/view_type/photo.jpg")
                    vehicle_id, view_type, filename = parts
                    if vehicle_id not in known_ids:
                        raise HTTPException(status_code=422, detail=f"ID véhicule absent du catalogue : {vehicle_id}")
                    if view_type not in allowed_views:
                        raise HTTPException(status_code=422, detail=f"Type de vue inconnu dans {name}")
                    if Path(filename).suffix.lower() not in allowed_exts:
                        raise HTTPException(status_code=415, detail=f"Format image non accepté : {filename}")
                    if info.file_size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail=f"Image supérieure à 8 Mo : {filename}")
                    raw = zf.read(info)
                    try:
                        with Image.open(BytesIO(raw)) as check_image:
                            check_image.verify()
                        with Image.open(BytesIO(raw)) as image:
                            image.load()
                            if image.width < 120 or image.height < 80 or image.width * image.height > 40_000_000:
                                raise ValueError("dimensions non autorisées")
                            if image.mode not in ("RGB", "RGBA"):
                                image = image.convert("RGB")
                            output = BytesIO()
                            image.save(output, format="WEBP", quality=88, method=6)
                    except Exception as exc:
                        raise HTTPException(status_code=400, detail=f"Image invalide ({filename}) : {exc}")
                    photo_id = "VPH-" + uuid.uuid4().hex[:16].upper()
                    output_name = f"{uuid.uuid4().hex}.webp"
                    relative_path = f"/static/uploads/vehicle-gallery/{output_name}"
                    prepared.append({"id":photo_id,"vehicle_id":vehicle_id,"image_path":relative_path,"view_type":view_type,"caption":Path(filename).stem.replace("_"," ").replace("-"," "),"bytes":output.getvalue()})
        upload_dir = STATIC_DIR / "uploads" / "vehicle-gallery"
        upload_dir.mkdir(parents=True, exist_ok=True)
        for item in prepared:
            path = upload_dir / Path(item["image_path"]).name
            path.write_bytes(item.pop("bytes"))
            saved_paths.append(path)
        now = datetime.now(timezone.utc).isoformat()
        with db_session() as conn:
            next_order = {}
            primary_exists = {}
            for vehicle_id in {item["vehicle_id"] for item in prepared}:
                next_order[vehicle_id] = conn.execute("SELECT COALESCE(MAX(sort_order),-1)+1 n FROM vehicle_photos WHERE vehicle_id=?",(vehicle_id,)).fetchone()["n"]
                primary_exists[vehicle_id] = conn.execute("SELECT COUNT(*) n FROM vehicle_photos WHERE vehicle_id=? AND is_primary=1",(vehicle_id,)).fetchone()["n"] > 0
            for item in prepared:
                vehicle_id = item["vehicle_id"]
                is_primary = not primary_exists[vehicle_id]
                conn.execute("""INSERT INTO vehicle_photos(id,vehicle_id,image_path,view_type,caption,source_note,license_confirmed,is_primary,sort_order,created_at)
                  VALUES(?,?,?,?,?,?,1,?,?,?)""",
                  (item["id"],vehicle_id,item["image_path"],item["view_type"],item["caption"],source_note.strip(),int(is_primary),next_order[vehicle_id],now))
                if is_primary:
                    conn.execute("UPDATE vehicles SET image_path=?, updated_at=? WHERE id=?", (item["image_path"],now,vehicle_id))
                primary_exists[vehicle_id] = True
                next_order[vehicle_id] += 1
        return {"imported":len(prepared),"vehicles_updated":len({item["vehicle_id"] for item in prepared}),"message":"Import ZIP terminé. Les images ont été converties et stockées localement."}
    except zipfile.BadZipFile:
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Archive ZIP illisible ou endommagée.")
    except Exception:
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise


@app.delete("/api/admin/vehicle-photos/{photo_id}")
def delete_vehicle_photo(photo_id: str, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    with db_session() as conn:
        row = conn.execute("SELECT image_path, vehicle_id FROM vehicle_photos WHERE id=?", (photo_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Photo introuvable.")
        conn.execute("DELETE FROM vehicle_photos WHERE id=?", (photo_id,))
        remaining = conn.execute("SELECT id,image_path FROM vehicle_photos WHERE vehicle_id=? ORDER BY sort_order, created_at LIMIT 1", (row["vehicle_id"],)).fetchone()
        conn.execute("UPDATE vehicle_photos SET is_primary=0 WHERE vehicle_id=?", (row["vehicle_id"],))
        if remaining:
            conn.execute("UPDATE vehicle_photos SET is_primary=1 WHERE id=?", (remaining["id"],))
            conn.execute("UPDATE vehicles SET image_path=?,updated_at=? WHERE id=?", (remaining["image_path"],datetime.now(timezone.utc).isoformat(),row["vehicle_id"]))
        else:
            conn.execute("UPDATE vehicles SET image_path='/static/car-placeholder.svg',updated_at=? WHERE id=?", (datetime.now(timezone.utc).isoformat(),row["vehicle_id"]))
    image_path = row["image_path"] or ""
    prefix = "/static/uploads/vehicle-gallery/"
    if image_path.startswith(prefix):
        filename = Path(image_path).name
        if filename == image_path[len(prefix):] and filename not in ("", ".", ".."):
            (STATIC_DIR / "uploads" / "vehicle-gallery" / filename).unlink(missing_ok=True)
    return {"deleted":True,"vehicle_id":row["vehicle_id"]}


@app.post("/api/valuation")
def create_valuation(request: ValuationRequest, http_request: Request):
    payload = request.model_dump()
    country_code = payload["country_code"].upper()
    if country_code not in COUNTRY_BY_CODE:
        raise HTTPException(status_code=422, detail="Code pays inconnu.")
    with db_session() as conn:
        for photo_path in payload.get("photos", []):
            match = re.fullmatch(r"/api/photos/([0-9a-f]{32}\.webp)", photo_path or "")
            if not match:
                raise HTTPException(status_code=422, detail="Référence de photo invalide. Réimportez la photo.")
            owned = conn.execute("SELECT image_path FROM guest_uploads WHERE image_path=? AND owner_session=?",
                                 (match.group(1), http_request.state.owner_session)).fetchone()
            if not owned or not (PRIVATE_UPLOAD_DIR / match.group(1)).is_file():
                raise HTTPException(status_code=422, detail="Une photo jointe n'appartient pas à cette session. Réimportez-la.")
        row = conn.execute("SELECT * FROM vehicles WHERE id=? AND active=1", (payload["vehicle_id"],)).fetchone()
        vehicle = row_to_vehicle(row)
        if not vehicle:
            raise HTTPException(status_code=404, detail="Véhicule non disponible dans le catalogue. Ajoutez-le via FAIR DATA.")
        if not vehicle.get("pricing_available", float(vehicle.get("msrp_usd") or 0) > 0):
            raise HTTPException(status_code=422, detail="Cette fiche est technique uniquement : aucun prix de référence vérifié n’est disponible pour cette version.")
        if not (vehicle["year_start"] <= payload["year"] <= vehicle["year_end"]):
            raise HTTPException(status_code=422, detail=f"Année hors de la plage de cette génération ({vehicle['year_start']}–{vehicle['year_end']}).")
        try:
            result = calculate_valuation(payload, vehicle, conn=conn)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        valuation_id = "FV-" + uuid.uuid4().hex[:12].upper()
        created_at = datetime.now(timezone.utc).isoformat()
        result["created_at"] = created_at
        conn.execute("INSERT INTO valuations(id,created_at,vehicle_id,country_code,currency_code,payload_json,result_json,owner_session) VALUES(?,?,?,?,?,?,?,?)",
                     (valuation_id,created_at,vehicle["id"],country_code,result["location"]["currency_code"],json.dumps(payload,ensure_ascii=False),json.dumps(result,ensure_ascii=False),http_request.state.owner_session))
        for photo_path in payload.get("photos", []):
            photo_id = photo_path.rsplit("/", 1)[-1]
            conn.execute("UPDATE guest_uploads SET attached_valuation_id=? WHERE image_path=? AND owner_session=?",
                         (valuation_id, photo_id, http_request.state.owner_session))
        for photo_path in payload.get("photos", []):
            conn.execute("UPDATE guest_uploads SET attached_valuation_id=? WHERE image_path=? AND owner_session=?",
                         (valuation_id, photo_path, http_request.state.owner_session))
    return {"id":valuation_id,"result":result}


@app.get("/api/history")
def history(request: Request, limit: int = 30):
    limit = max(1, min(100, limit))
    with db_session() as conn:
        rows = conn.execute("SELECT id,created_at,currency_code,result_json FROM valuations WHERE owner_session=? ORDER BY created_at DESC LIMIT ?", (request.state.owner_session, limit)).fetchall()
    output=[]
    for row in rows:
        result=json.loads(row["result_json"])
        pricing=result["pricing"]
        output.append({"id":row["id"],"created_at":row["created_at"],"vehicle":result["vehicle"],"location":result["location"],"fair_price_local":pricing.get("fair_price_local"),"fair_price_usd":pricing["fair_price_usd"],"currency_code":row["currency_code"],"confidence":result["confidence"]})
    return output


@app.get("/api/valuation/{valuation_id}")
def get_valuation(valuation_id: str, request: Request):
    with db_session() as conn:
        row=conn.execute("SELECT result_json FROM valuations WHERE id=? AND owner_session=?",(valuation_id,request.state.owner_session)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Estimation introuvable.")
    return {"id":valuation_id,"result":json.loads(row["result_json"])}


@app.get("/api/valuation/{valuation_id}/report.pdf")
def valuation_pdf(valuation_id: str, request: Request):
    with db_session() as conn:
        row=conn.execute("SELECT result_json FROM valuations WHERE id=? AND owner_session=?",(valuation_id,request.state.owner_session)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Rapport introuvable.")
    result=json.loads(row["result_json"])
    pdf=build_pdf(result,valuation_id)
    return StreamingResponse(BytesIO(pdf),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="fair-value-{valuation_id}.pdf"'})


@app.get("/api/admin/quality")
def admin_quality(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    with db_session() as conn:
        return build_quality_report(conn, len(COUNTRIES), len(ADMIN_KEY) >= 32)


@app.get("/api/admin/status")
def admin_status(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    with db_session() as conn:
        vehicles=conn.execute("SELECT COUNT(*) n FROM vehicles WHERE active=1").fetchone()["n"]
        fx=conn.execute("SELECT COUNT(*) n FROM fx_rates").fetchone()["n"]
        valuations=conn.execute("SELECT COUNT(*) n FROM valuations").fetchone()["n"]
        unverified=conn.execute("SELECT COUNT(*) n FROM fx_rates WHERE status!='VERIFIED'").fetchone()["n"]
        comparables=conn.execute("SELECT COUNT(*) n FROM market_comparables").fetchone()["n"]
        verified_comparables=conn.execute("SELECT COUNT(*) n FROM market_comparables WHERE verified=1").fetchone()["n"]
        vehicle_photos=conn.execute("SELECT COUNT(*) n FROM vehicle_photos").fetchone()["n"]
        vehicles_with_photos=conn.execute("SELECT COUNT(DISTINCT vehicle_id) n FROM vehicle_photos").fetchone()["n"]
    return {"vehicles":vehicles,"countries":len(COUNTRIES),"fx_rates":fx,"unverified_fx_rates":unverified,"valuations":valuations,"comparables":comparables,"verified_comparables":verified_comparables,"vehicle_photos":vehicle_photos,"vehicles_with_photos":vehicles_with_photos,"environment":APP_ENV,"admin_key_configured":True}


@app.post("/api/admin/fx-rates")
def update_fx_rate(data: FxRateUpdate, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    currency_code = data.currency_code.upper()
    known_currencies = {item.alpha_3 for item in pycountry.currencies}
    if currency_code not in known_currencies:
        raise HTTPException(status_code=422, detail="Code devise absent du référentiel des monnaies courantes.")
    try:
        parsed_as_of = date.fromisoformat(data.as_of[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="La date doit être au format ISO YYYY-MM-DD.")
    if parsed_as_of > datetime.now(timezone.utc).date():
        raise HTTPException(status_code=422, detail="La date du taux ne peut pas être dans le futur.")
    now=datetime.now(timezone.utc).isoformat()
    with db_session() as conn:
        conn.execute("""INSERT INTO fx_rates(currency_code,units_per_usd,as_of,source,status,updated_at)
          VALUES(?,?,?,?,?,?) ON CONFLICT(currency_code) DO UPDATE SET
          units_per_usd=excluded.units_per_usd, as_of=excluded.as_of, source=excluded.source,
          status=excluded.status, updated_at=excluded.updated_at""",
          (currency_code,data.units_per_usd,data.as_of,data.source,data.status,now))
    return {"saved":True,"currency_code":currency_code,"units_per_usd":data.units_per_usd,"status":data.status}


@app.post("/api/admin/vehicles")
def upsert_vehicle(data: VehicleCreate, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if data.year_end < data.year_start:
        raise HTTPException(status_code=422, detail="year_end doit être supérieur ou égal à year_start.")
    now=datetime.now(timezone.utc).isoformat()
    v=data.model_dump()
    validate_vehicle_image_path(v["image_path"])
    with db_session() as conn:
        conn.execute("""INSERT INTO vehicles(id,make,model,generation,trim,year_start,year_end,engine,fuel,transmission,body,msrp_usd,vehicle_class,image_path,source,active,updated_at)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?) ON CONFLICT(id) DO UPDATE SET
          make=excluded.make,model=excluded.model,generation=excluded.generation,trim=excluded.trim,
          year_start=excluded.year_start,year_end=excluded.year_end,engine=excluded.engine,fuel=excluded.fuel,
          transmission=excluded.transmission,body=excluded.body,msrp_usd=excluded.msrp_usd,
          vehicle_class=excluded.vehicle_class,image_path=excluded.image_path,source=excluded.source,active=1,updated_at=excluded.updated_at""",
          (v["id"],v["make"],v["model"],v.get("generation"),v.get("trim"),v["year_start"],v["year_end"],v.get("engine"),v.get("fuel"),v.get("transmission"),v.get("body"),v["msrp_usd"],v["vehicle_class"],v["image_path"],v["source"],now))
    return {"saved":True,"id":v["id"]}


@app.post("/api/admin/catalog/import")
def import_catalog(items: List[VehicleCreate], x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if len(items) > 1000:
        raise HTTPException(status_code=413, detail="Import limité à 1 000 fiches par lot.")
    now=datetime.now(timezone.utc).isoformat()
    with db_session() as conn:
        for item in items:
            v=item.model_dump()
            if v["year_end"] < v["year_start"]:
                raise HTTPException(status_code=422, detail=f"Plage d'années invalide pour {v['id']}.")
            conn.execute("""INSERT INTO vehicles(id,make,model,generation,trim,year_start,year_end,engine,fuel,transmission,body,msrp_usd,vehicle_class,image_path,source,active,updated_at)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?) ON CONFLICT(id) DO UPDATE SET
              make=excluded.make,model=excluded.model,generation=excluded.generation,trim=excluded.trim,
              year_start=excluded.year_start,year_end=excluded.year_end,engine=excluded.engine,fuel=excluded.fuel,
              transmission=excluded.transmission,body=excluded.body,msrp_usd=excluded.msrp_usd,
              vehicle_class=excluded.vehicle_class,image_path=excluded.image_path,source=excluded.source,active=1,updated_at=excluded.updated_at""",
              (v["id"],v["make"],v["model"],v.get("generation"),v.get("trim"),v["year_start"],v["year_end"],v.get("engine"),v.get("fuel"),v.get("transmission"),v.get("body"),v["msrp_usd"],v["vehicle_class"],v["image_path"],v["source"],now))
    return {"imported":len(items)}


@app.post("/api/admin/comparables/import")
def import_comparables(items: List[ComparableCreate], x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if len(items) > 5000:
        raise HTTPException(status_code=413, detail="Import limité à 5 000 comparables par lot.")
    now=datetime.now(timezone.utc).isoformat()
    inserted=0
    with db_session() as conn:
        for item in items:
            data=item.model_dump()
            exists=conn.execute("SELECT id FROM vehicles WHERE id=? AND active=1",(data["vehicle_id"],)).fetchone()
            if not exists:
                raise HTTPException(status_code=422, detail=f"Véhicule inconnu : {data['vehicle_id']}.")
            if data["country_code"].upper() not in COUNTRY_BY_CODE:
                raise HTTPException(status_code=422, detail=f"Pays inconnu : {data['country_code']}.")
            try:
                sold_date = date.fromisoformat(data["sold_at"][:10])
            except ValueError:
                raise HTTPException(status_code=422, detail=f"Date de vente invalide pour {data['vehicle_id']}.")
            if sold_date > datetime.now(timezone.utc).date():
                raise HTTPException(status_code=422, detail="Une vente comparable ne peut pas être datée dans le futur.")
            if data["currency_code"].upper() not in {item.alpha_3 for item in pycountry.currencies}:
                raise HTTPException(status_code=422, detail="Code devise ISO 4217 inconnu.")
            record_id=data["id"] or ("CMP-"+uuid.uuid4().hex[:14].upper())
            conn.execute("""INSERT INTO market_comparables(id,vehicle_id,country_code,sale_year,mileage_km,price,currency_code,sold_at,source,verified,created_at)
              VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
              vehicle_id=excluded.vehicle_id,country_code=excluded.country_code,sale_year=excluded.sale_year,
              mileage_km=excluded.mileage_km,price=excluded.price,currency_code=excluded.currency_code,
              sold_at=excluded.sold_at,source=excluded.source,verified=excluded.verified""",
              (record_id,data["vehicle_id"],data["country_code"].upper(),data["sale_year"],data["mileage_km"],data["price"],data["currency_code"].upper(),data["sold_at"],data["source"],1 if data["verified"] else 0,now))
            inserted+=1
    return {"imported":inserted,"notice":"Seules les fiches vérifiées et dotées d'un taux FX utilisable contribuent au moteur de valorisation."}


@app.get("/api/admin/export")
def export_data(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    with db_session() as conn:
        vehicles=[dict(r) for r in conn.execute("SELECT * FROM vehicles WHERE active=1 ORDER BY make,model").fetchall()]
        rates=[dict(r) for r in conn.execute("SELECT * FROM fx_rates ORDER BY currency_code").fetchall()]
        comparables=[dict(r) for r in conn.execute("SELECT * FROM market_comparables ORDER BY sold_at DESC").fetchall()]
        vehicle_photos=[dict(r) for r in conn.execute("SELECT * FROM vehicle_photos ORDER BY vehicle_id, sort_order").fetchall()]
        market_factors=[dict(r) for r in conn.execute("SELECT * FROM country_market_factors ORDER BY country_code").fetchall()]
        repair_factors=[dict(r) for r in conn.execute("SELECT * FROM country_repair_factors ORDER BY country_code").fetchall()]
    return {"vehicles":vehicles,"fx_rates":rates,"comparables":comparables,"vehicle_photos":vehicle_photos,"market_factors":market_factors,"repair_factors":repair_factors,"exported_at":datetime.now(timezone.utc).isoformat()}


@app.get("/api/admin/market-factors")
def market_factors(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    with db_session() as conn:
        factors = [dict(row) for row in conn.execute("SELECT country_code,factor,as_of,source,status FROM country_market_factors ORDER BY country_code").fetchall()]
    return {"factors":factors,"notice":"Seuls les facteurs VERIFIED datés de moins de 90 jours sont appliqués au moteur."}


@app.post("/api/admin/market-factors")
def upsert_market_factor(data: MarketFactorUpdate, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    code = data.country_code.upper()
    if code not in COUNTRY_BY_CODE:
        raise HTTPException(status_code=422, detail="Code pays inconnu.")
    try:
        parsed_as_of = date.fromisoformat(data.as_of[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="La date doit être au format ISO YYYY-MM-DD.")
    if parsed_as_of > datetime.now(timezone.utc).date():
        raise HTTPException(status_code=422, detail="La date ne peut pas être dans le futur.")
    now = datetime.now(timezone.utc).isoformat()
    with db_session() as conn:
        conn.execute("""INSERT INTO country_market_factors(country_code,factor,as_of,source,status,updated_at)
          VALUES(?,?,?,?,?,?) ON CONFLICT(country_code) DO UPDATE SET factor=excluded.factor,
          as_of=excluded.as_of,source=excluded.source,status=excluded.status,updated_at=excluded.updated_at""",
          (code,data.factor,data.as_of,data.source,data.status,now))
    return {"saved":True,"country_code":code,"factor":data.factor,"status":data.status}


@app.get("/api/admin/repair-factors")
def repair_factors(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    with db_session() as conn:
        factors = [dict(row) for row in conn.execute("SELECT country_code,factor,as_of,source,status FROM country_repair_factors ORDER BY country_code").fetchall()]
    return {"factors":factors,"notice":"Seuls les facteurs VERIFIED datés de moins de 90 jours sont appliqués aux estimations de réparations."}


@app.post("/api/admin/repair-factors")
def upsert_repair_factor(data: MarketFactorUpdate, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    code = data.country_code.upper()
    if code not in COUNTRY_BY_CODE:
        raise HTTPException(status_code=422, detail="Code pays inconnu.")
    if data.factor < 0.25 or data.factor > 5.0:
        raise HTTPException(status_code=422, detail="Le facteur de réparation doit être compris entre 0,25 et 5,00.")
    try:
        parsed_as_of = date.fromisoformat(data.as_of[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="La date doit être au format ISO YYYY-MM-DD.")
    if parsed_as_of > datetime.now(timezone.utc).date():
        raise HTTPException(status_code=422, detail="La date ne peut pas être dans le futur.")
    now = datetime.now(timezone.utc).isoformat()
    with db_session() as conn:
        conn.execute("""INSERT INTO country_repair_factors(country_code,factor,as_of,source,status,updated_at)
          VALUES(?,?,?,?,?,?) ON CONFLICT(country_code) DO UPDATE SET factor=excluded.factor,
          as_of=excluded.as_of,source=excluded.source,status=excluded.status,updated_at=excluded.updated_at""",
          (code,data.factor,data.as_of,data.source,data.status,now))
    return {"saved":True,"country_code":code,"factor":data.factor,"status":data.status}
