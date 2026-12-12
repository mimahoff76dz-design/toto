from datetime import date, timedelta
from io import BytesIO
import json
import zipfile
from PIL import Image
from starlette.testclient import TestClient

from app.main import app
from tests.test_app import sample_payload, ADMIN


def _png_bytes(size=(320, 220), color=(50, 100, 140)):
    image = Image.new('RGB', size, color)
    buf = BytesIO()
    image.save(buf, format='PNG')
    return buf.getvalue()


def _fresh_fx(client, currency='EUR'):
    return client.post('/api/admin/fx-rates', headers={'X-Admin-Key': ADMIN}, json={
        'currency_code': currency, 'units_per_usd': 0.92,
        'as_of': date.today().isoformat(), 'source': 'Fichier de contrôle vérifié', 'status': 'VERIFIED'
    })


def test_guest_estimation_history_and_reports_are_private(client):
    created = client.post('/api/valuation', json=sample_payload())
    assert created.status_code == 200
    valuation_id = created.json()['id']
    assert len(client.get('/api/history').json()) == 1
    assert client.get(f'/api/valuation/{valuation_id}').status_code == 200
    assert client.get(f'/api/valuation/{valuation_id}/report.pdf').status_code == 200

    with TestClient(app) as other_guest:
        assert other_guest.get('/api/history').json() == []
        assert other_guest.get(f'/api/valuation/{valuation_id}').status_code == 404
        assert other_guest.get(f'/api/valuation/{valuation_id}/report.pdf').status_code == 404


def test_guest_session_cookie_is_http_only_and_security_headers_are_set(client):
    response = client.get('/')
    cookie = response.headers.get('set-cookie', '').lower()
    assert 'fv_guest=' in cookie
    assert 'httponly' in cookie
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['referrer-policy'] == 'strict-origin-when-cross-origin'
    assert response.headers['x-frame-options'] == 'DENY'
    assert response.headers['content-security-policy'].startswith("default-src 'self'")


def test_admin_quality_gate_reports_blockers(client):
    denied = client.get('/api/admin/quality')
    assert denied.status_code == 401
    report = client.get('/api/admin/quality', headers={'X-Admin-Key': ADMIN})
    assert report.status_code == 200
    body = report.json()
    assert body['ready_for_public_launch'] is False
    assert body['status'] == 'BLOCKED'
    assert any('Catalogue non mondial' in issue for issue in body['blockers'])
    assert body['backtest']['status'] == 'INSUFFICIENT_DATA'


def test_market_factor_only_used_when_fresh_and_verified(client):
    headers = {'X-Admin-Key': ADMIN}
    payload = sample_payload()
    today = date.today().isoformat()
    response = client.post('/api/admin/market-factors', headers=headers, json={
        'country_code': 'DZ', 'factor': 1.20, 'as_of': today,
        'source': 'Transactions contrôlées locales', 'status': 'VERIFIED'
    })
    assert response.status_code == 200
    current = client.post('/api/valuation', json=payload).json()['result']
    assert current['breakdown']['market_factor'] == 1.2
    assert current['breakdown']['market_factor_verified'] is True

    old_day = (date.today() - timedelta(days=120)).isoformat()
    client.post('/api/admin/market-factors', headers=headers, json={
        'country_code': 'DZ', 'factor': 1.20, 'as_of': old_day,
        'source': 'Ancienne étude locale', 'status': 'VERIFIED'
    })
    stale = client.post('/api/valuation', json=payload).json()['result']
    assert stale['breakdown']['market_factor'] == 1.0
    assert stale['breakdown']['market_factor_verified'] is False


def test_country_repair_factor_and_duplicate_issues_are_handled_once(client):
    headers = {'X-Admin-Key': ADMIN}
    response = client.post('/api/admin/repair-factors', headers=headers, json={
        'country_code': 'DZ', 'factor': 1.5, 'as_of': date.today().isoformat(),
        'source': 'Factures ateliers documentées', 'status': 'VERIFIED'
    })
    assert response.status_code == 200
    payload = sample_payload()
    payload['mechanical_issues'] = ['brakes', 'brakes']
    result = client.post('/api/valuation', json=payload).json()['result']
    assert result['breakdown']['repair_cost_factor_verified'] is True
    assert result['breakdown']['repair_cost_factor'] == 1.5
    assert len(result['breakdown']['repair_items']) == 1
    assert result['breakdown']['estimated_repairs_usd'] == sum(x['estimated_cost_usd'] for x in result['breakdown']['repair_items'])


def test_comparables_require_recent_verified_fx(client):
    _fresh_fx(client, 'EUR')
    headers = {'X-Admin-Key': ADMIN}
    old_date = (date.today() - timedelta(days=500)).isoformat()
    record = [{
        'vehicle_id': 'bmw-3-series-g20-330i', 'country_code': 'DE', 'sale_year': 2022,
        'mileage_km': 45000, 'price': 30000, 'currency_code': 'EUR',
        'sold_at': old_date, 'source': 'Facture contrôlée', 'verified': True
    }]
    imported = client.post('/api/admin/comparables/import', headers=headers, json=record)
    assert imported.status_code == 200
    payload = sample_payload(); payload['country_code'] = 'DE'
    result = client.post('/api/valuation', json=payload).json()['result']
    assert result['breakdown']['comparable_count'] == 0
    assert result['pricing']['market_status'] == 'INDICATIVE_ONLY'


def test_zip_photo_import_and_path_traversal_protection(client):
    headers = {'X-Admin-Key': ADMIN}
    archive = BytesIO()
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('bmw-3-series-g20-330i/exterior/front.png', _png_bytes())
        zf.writestr('bmw-3-series-g20-330i/interior/dashboard.png', _png_bytes(color=(90, 80, 50)))
    response = client.post('/api/admin/photo-library/import-zip', headers=headers,
        files={'archive': ('gallery.zip', archive.getvalue(), 'application/zip')},
        data={'source_note': 'Images propres sous licence', 'rights_confirmed': 'true'})
    assert response.status_code == 200, response.text
    assert response.json()['imported'] == 2
    gallery = client.get('/api/vehicles/bmw-3-series-g20-330i/photos').json()
    assert gallery['photo_count'] == 2
    assert {item['view_type'] for item in gallery['photos']} == {'exterior', 'interior'}

    bad = BytesIO()
    with zipfile.ZipFile(bad, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('../outside.png', _png_bytes())
    rejected = client.post('/api/admin/photo-library/import-zip', headers=headers,
        files={'archive': ('bad.zip', bad.getvalue(), 'application/zip')},
        data={'source_note': 'Images propres sous licence', 'rights_confirmed': 'true'})
    assert rejected.status_code == 400


def test_mime_spoof_and_foreign_photo_attachment_are_rejected(client):
    spoof = client.post('/api/photos', files={'file': ('fake.png', b'not an image', 'image/png')})
    assert spoof.status_code == 400

    image_response = client.post('/api/photos', files={'file': ('valid.png', _png_bytes(), 'image/png')})
    assert image_response.status_code == 200
    photo_path = image_response.json()['url']
    with TestClient(app) as other_guest:
        payload = sample_payload(); payload['photos'] = [photo_path]
        refused = other_guest.post('/api/valuation', json=payload)
        assert refused.status_code == 422


def test_time_ordered_backtest_and_quality_report(client):
    _fresh_fx(client, 'EUR')
    headers = {'X-Admin-Key': ADMIN}
    today = date.today()
    records = []
    for idx in range(40):
        sale_day = today - timedelta(days=39 - idx)
        records.append({
            'vehicle_id': 'bmw-3-series-g20-330i', 'country_code': 'DE', 'sale_year': 2022,
            'mileage_km': 40000 + idx * 250, 'price': 30000 + idx * 20,
            'currency_code': 'EUR', 'sold_at': sale_day.isoformat(),
            'source': f'Facture de vente authentifiée {idx}', 'verified': True
        })
    imported = client.post('/api/admin/comparables/import', headers=headers, json=records)
    assert imported.status_code == 200, imported.text
    report = client.get('/api/admin/quality', headers=headers)
    assert report.status_code == 200
    backtest = report.json()['backtest']
    assert backtest['test_sales'] == 37
    assert backtest['mape_pct'] is not None
    assert backtest['status'] == 'PRELIMINARY'


def test_admin_currency_rejects_unknown_code(client):
    response = client.post('/api/admin/fx-rates', headers={'X-Admin-Key': ADMIN}, json={
        'currency_code': 'ZZZ', 'units_per_usd': 1.0, 'as_of': date.today().isoformat(),
        'source': 'Test source', 'status': 'VERIFIED'
    })
    assert response.status_code == 422


def test_ten_current_verified_comparables_trigger_market_evidence(client):
    _fresh_fx(client, 'EUR')
    headers = {'X-Admin-Key': ADMIN}
    records = []
    for idx in range(10):
        records.append({
            'vehicle_id': 'bmw-3-series-g20-330i', 'country_code': 'DE', 'sale_year': 2022,
            'mileage_km': 42000 + idx * 1800, 'price': 29500 + idx * 650,
            'currency_code': 'EUR', 'sold_at': (date.today() - timedelta(days=idx + 1)).isoformat(),
            'source': f'Vente réelle documentée #{idx+1}', 'verified': True
        })
    assert client.post('/api/admin/comparables/import', headers=headers, json=records).status_code == 200
    payload = sample_payload(); payload['country_code'] = 'DE'
    result = client.post('/api/valuation', json=payload).json()['result']
    assert result['pricing']['market_supported'] is True
    assert result['pricing']['market_status'] == 'MARKET_SUPPORTED'
    assert result['breakdown']['comparable_count'] == 10
    assert result['breakdown']['comparable_blend'] == 0.65
    assert result['pricing']['fair_price_local'] is not None


def test_stale_verified_exchange_rate_is_not_used_for_local_price(client):
    headers = {'X-Admin-Key': ADMIN}
    old = (date.today() - timedelta(days=30)).isoformat()
    response = client.post('/api/admin/fx-rates', headers=headers, json={
        'currency_code': 'DZD', 'units_per_usd': 134.0, 'as_of': old,
        'source': 'Ancienne cotation documentée', 'status': 'VERIFIED'
    })
    assert response.status_code == 200
    result = client.post('/api/valuation', json=sample_payload()).json()['result']
    assert result['pricing']['fair_price_local'] is None
    assert result['pricing']['fx_current_verified'] is False
    assert any('non exploitable' in warning for warning in result['warnings'])


def test_mileage_unit_conversion_and_price_range_invariants(client):
    payload = sample_payload()
    payload['mileage'] = 50000
    payload['mileage_unit'] = 'mi'
    result = client.post('/api/valuation', json=payload)
    assert result.status_code == 200
    body = result.json()['result']
    assert body['vehicle']['mileage_km'] == 80467
    assert body['pricing']['low_usd'] <= body['pricing']['fair_price_usd'] <= body['pricing']['high_usd']


def test_extreme_condition_adjustments_never_return_negative_price(client):
    payload = sample_payload()
    payload.update({
        'accident': True, 'accident_severity': 'severe', 'structural_damage': True,
        'airbags_deployed': True, 'repaired': False, 'full_repaint': True,
        'repainted_panels': 10, 'scratches': 'heavy', 'dents': 'heavy',
        'rust': 'structural', 'mechanical_issues': ['engine','gearbox','clutch','suspension','brakes','electronics','oil_leak','battery','air_conditioning','cooling','exhaust','turbo','hybrid_battery','ev_battery','unknown']
    })
    result = client.post('/api/valuation', json=payload)
    assert result.status_code == 200, result.text
    body = result.json()['result']
    assert body['pricing']['fair_price_usd'] >= 300
    assert body['breakdown']['estimated_repairs_usd'] <= body['breakdown']['algorithmic_market_value_usd'] * 0.35 + 1
    assert body['pricing']['low_usd'] <= body['pricing']['fair_price_usd'] <= body['pricing']['high_usd']


def test_future_fx_and_market_factor_dates_are_rejected(client):
    headers = {'X-Admin-Key': ADMIN}
    future = (date.today() + timedelta(days=1)).isoformat()
    fx = client.post('/api/admin/fx-rates', headers=headers, json={
        'currency_code': 'EUR', 'units_per_usd': 0.92, 'as_of': future,
        'source': 'Source test', 'status': 'VERIFIED'
    })
    assert fx.status_code == 422
    factor = client.post('/api/admin/market-factors', headers=headers, json={
        'country_code': 'FR', 'factor': 1.1, 'as_of': future,
        'source': 'Étude vérifiable récente', 'status': 'VERIFIED'
    })
    assert factor.status_code == 422


def test_private_inspection_photos_are_not_public_and_can_only_be_read_by_owner(client):
    uploaded = client.post('/api/photos', files={'file': ('inspection.png', _png_bytes(), 'image/png')})
    assert uploaded.status_code == 200
    path = uploaded.json()['url']
    own = client.get(path)
    assert own.status_code == 200
    assert own.headers['cache-control'] == 'private, no-store'

    with TestClient(app) as stranger:
        assert stranger.get(path).status_code == 404
        assert stranger.delete(path).status_code == 404

    assert client.delete(path).json()['deleted'] is True
    assert client.get(path).status_code == 404


def test_production_refuses_weak_admin_secret(monkeypatch):
    from app import main as app_main
    monkeypatch.setattr(app_main, 'APP_ENV', 'production')
    monkeypatch.setattr(app_main, 'ADMIN_KEY', 'weak-key')
    import pytest
    with pytest.raises(RuntimeError, match='au moins 32 caractères'):
        with TestClient(app_main.app):
            pass


def test_private_photo_can_be_attached_to_estimate_and_then_is_retained(client):
    uploaded = client.post('/api/photos', files={'file': ('inspection.png', _png_bytes(), 'image/png')})
    assert uploaded.status_code == 200
    photo_url = uploaded.json()['url']
    payload = sample_payload()
    payload['photos'] = [photo_url]
    created = client.post('/api/valuation', json=payload)
    assert created.status_code == 200, created.text
    assert client.delete(photo_url).status_code == 409
    assert client.get(photo_url).status_code == 200


def test_catalogue_rejects_remote_image_urls(client):
    record = {
        'id': 'remote-image-model', 'make': 'Example', 'model': 'Remote', 'generation': 'X1',
        'year_start': 2022, 'year_end': 2026, 'msrp_usd': 30000,
        'image_path': 'https://example.com/car.jpg', 'source': 'admin verified'
    }
    response = client.post('/api/admin/vehicles', headers={'X-Admin-Key': ADMIN}, json=record)
    assert response.status_code == 422


def test_iso_currency_code_is_required_for_comparable_import(client):
    record = [{
        'vehicle_id': 'bmw-3-series-g20-330i', 'country_code': 'DE', 'sale_year': 2022,
        'mileage_km': 45000, 'price': 30000, 'currency_code': 'ZZZ',
        'sold_at': date.today().isoformat(), 'source': 'Facture de vente documentée', 'verified': True
    }]
    response = client.post('/api/admin/comparables/import', headers={'X-Admin-Key': ADMIN}, json=record)
    assert response.status_code == 422


def test_public_health_reports_build_version_and_no_external_api_dependency(client):
    result = client.get('/api/health')
    assert result.status_code == 200
    assert result.json()['version'] == '0.3.1'
    assert result.json()['external_apis'] is False
    meta = client.get('/api/meta').json()
    assert len(meta['countries']) >= 240
    assert meta['catalogue_coverage'] == 'starter'


def test_vehicle_catalogue_rejects_missing_local_cover_image(client):
    record = {
        'id': 'missing-image-model', 'make': 'Example', 'model': 'Missing Image', 'generation': 'X1',
        'year_start': 2022, 'year_end': 2026, 'msrp_usd': 30000,
        'image_path': '/static/uploads/not-present.webp', 'source': 'admin verified'
    }
    response = client.post('/api/admin/vehicles', headers={'X-Admin-Key': ADMIN}, json=record)
    assert response.status_code == 422
