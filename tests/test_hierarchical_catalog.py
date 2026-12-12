from io import BytesIO
from PIL import Image

ADMIN = "test-admin-secret-for-fair-value-suite"


def _csv_bytes():
    rows = [
        "make_group,make,model,generation,gen_year_start,gen_year_end,body_type,engine_label,fuel_type,cylinders,displacement_cc,power_hp,torque_nm,transmission,drivetrain,zero_to_100_s,top_speed_kmh,fuel_economy_combined_l100,length_mm,width_mm,height_mm,wheelbase_mm,curb_weight_kg",
        "asia,Kia,Sportage,NQ5,2021,,SUV,1.6 T-GDi 2WD,Gasoline,4,1598,180,265,Automatic,Front Wheel Drive,9.0,201,7.2,4660,1865,1660,2755,1600",
        "asia,Kia,Sportage,NQ5,2021,,SUV,1.6 CRDi AWD,Diesel,4,1598,136,320,DCT,All Wheel Drive,10.0,190,5.8,4660,1865,1660,2755,1700",
        "asia,Kia,Old Model,Gen 1,2010,2015,Sedan,Old engine,Gasoline,4,1400,90,120,Manual,FWD,14,160,6.5,4000,1700,1400,2500,1000",
    ]
    return "\n".join(rows).encode("utf-8")


def test_import_hierarchical_catalog_and_block_unpriced_valuation(client):
    response = client.post(
        "/api/admin/catalog/import-hierarchy",
        headers={"X-Admin-Key": ADMIN},
        files={"file": ("engines.csv", _csv_bytes(), "text/csv")},
        data={
            "source_url": "https://example.org/engines.csv",
            "data_license": "ODbL 1.0",
            "source_name": "test-fixture",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["models_upserted"] == 1
    assert body["generations_upserted"] == 1
    assert body["engines_upserted"] == 2
    assert body["catalogue_only_variants"] == 2
    assert body["skipped_rows"] == 1

    models = client.get("/api/catalog/models?brand=Kia").json()
    model = next(item for item in models["items"] if item["model"] == "Sportage")
    assert model["engine_count"] == 2
    generations = client.get(f"/api/catalog/models/{model['id']}/generations").json()
    generation = generations["generations"][0]
    assert generation["year_end"] == 2026
    engines = client.get(f"/api/catalog/generations/{generation['id']}/engines").json()["engines"]
    assert len(engines) == 2
    assert engines[0]["power_hp"] is not None

    vehicles = client.get("/api/vehicles?brand=Kia&limit=5000").json()
    technical_only = [v for v in vehicles if v["make"] == "Kia" and v["model"] == "Sportage" and v["source"] == "test-fixture"]
    assert len(technical_only) == 2
    assert all(v["pricing_available"] is False for v in technical_only)

    payload = {
        "vehicle_id": technical_only[0]["id"], "country_code": "DZ", "year": 2024,
        "mileage": 50000, "mileage_unit": "km", "accident": False,
        "accident_severity": "none", "structural_damage": False,
        "airbags_deployed": False, "repaired": False, "repainted_panels": 0,
        "full_repaint": False, "scratches": "none", "dents": "none", "rust": "none",
        "mechanical_issues": [], "interior_condition": "good",
        "maintenance_history": "partial", "owners_count": 1, "import_status": "unknown",
        "options": [], "photos": [], "notes": None
    }
    valuation = client.post("/api/valuation", json=payload)
    assert valuation.status_code == 422
    assert "prix de référence vérifié" in valuation.json()["detail"]


def test_catalog_model_photo_requires_rights_and_keeps_attribution(client):
    models = client.get("/api/catalog/models?brand=Kia").json()["items"]
    if not models:
        _ = test_import_hierarchical_catalog_and_block_unpriced_valuation(client)
        models = client.get("/api/catalog/models?brand=Kia").json()["items"]
    model = next(item for item in models if item["model"] == "Sportage")
    image = Image.new("RGB", (320, 220), (40, 80, 120))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    denied = client.post(
        f"/api/admin/catalog/models/{model['id']}/photos",
        headers={"X-Admin-Key": ADMIN},
        files={"file": ("sportage.png", buffer.getvalue(), "image/png")},
        data={"license_name": "CC BY 4.0", "source_url": "https://example.org/photo", "attribution": "Author — CC BY 4.0", "rights_confirmed": "false"},
    )
    assert denied.status_code == 422

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    uploaded = client.post(
        f"/api/admin/catalog/models/{model['id']}/photos",
        headers={"X-Admin-Key": ADMIN},
        files={"file": ("sportage.png", buffer.getvalue(), "image/png")},
        data={
            "author": "Photographer",
            "license_name": "CC BY 4.0",
            "source_url": "https://example.org/photo",
            "attribution": "Photographer — CC BY 4.0",
            "caption": "Kia Sportage exterior",
            "rights_confirmed": "true",
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    photos = client.get(f"/api/catalog/models/{model['id']}/photos").json()["photos"]
    assert len(photos) == 1
    assert photos[0]["license"] == "CC BY 4.0"
    assert photos[0]["author"] == "Photographer"
