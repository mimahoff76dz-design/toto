from io import BytesIO
from PIL import Image

ADMIN='test-admin-secret-for-fair-value-suite'

def sample_payload():
    return {
        'vehicle_id':'bmw-3-series-g20-330i','country_code':'DZ','year':2022,'mileage':52000,
        'mileage_unit':'km','accident':True,'accident_severity':'minor','structural_damage':False,
        'airbags_deployed':False,'repaired':True,'repainted_panels':1,'full_repaint':False,
        'scratches':'light','dents':'none','rust':'none','mechanical_issues':['brakes'],
        'interior_condition':'good','maintenance_history':'complete','owners_count':2,
        'import_status':'imported','options':[],'photos':[],'notes':'Test payload'
    }

def test_health_and_external_api_free(client):
    res=client.get('/api/health')
    assert res.status_code==200
    assert res.json()['status']=='ok'
    assert res.json()['external_apis'] is False
    assert res.json()['catalogue_records'] >= 40

def test_country_registry_and_currencies(client):
    res=client.get('/api/meta')
    assert res.status_code==200
    body=res.json()
    assert len(body['countries']) >= 240
    algeria=next(c for c in body['countries'] if c['code']=='DZ')
    assert algeria['currency']=='DZD'


def test_catalog_filters(client):
    res=client.get('/api/vehicles?brand=BMW')
    assert res.status_code==200
    items=res.json()
    assert items
    assert all(x['make']=='BMW' for x in items)


def test_successful_valuation_and_history(client):
    res=client.post('/api/valuation',json=sample_payload())
    assert res.status_code==200, res.text
    body=res.json()
    assert body['id'].startswith('FV-')
    result=body['result']
    assert result['pricing']['fair_price_usd'] > 0
    assert result['pricing']['fair_price_local'] is None
    assert result['pricing']['market_status'] == 'INDICATIVE_ONLY'
    assert result['pricing']['band_percent'] >= 35
    assert result['location']['currency_code']=='DZD'
    assert result['breakdown']['estimated_repairs_usd'] > 0
    assert result['confidence']['score'] <= 80
    history=client.get('/api/history')
    assert history.status_code==200
    assert len(history.json())==1


def test_invalid_year_is_rejected(client):
    payload=sample_payload();payload['year']=2010
    res=client.post('/api/valuation',json=payload)
    assert res.status_code==422


def test_pdf_report_created(client):
    created=client.post('/api/valuation',json=sample_payload()).json()
    pdf=client.get(f"/api/valuation/{created['id']}/report.pdf")
    assert pdf.status_code==200
    assert pdf.headers['content-type']=='application/pdf'
    assert pdf.content.startswith(b'%PDF')


def test_admin_requires_key_and_can_update_fx(client):
    assert client.get('/api/admin/status').status_code==401
    ok=client.get('/api/admin/status',headers={'X-Admin-Key':ADMIN})
    assert ok.status_code==200
    update=client.post('/api/admin/fx-rates',headers={'X-Admin-Key':ADMIN},json={
        'currency_code':'JPY','units_per_usd':3.25,'as_of':'2026-12-12','source':'test dataset','status':'VERIFIED'
    })
    assert update.status_code==200
    meta=client.get('/api/meta').json()
    row=next(r for r in meta['fx_rates'] if r['currency_code']=='JPY')
    assert row['units_per_usd']==3.25
    assert row['status']=='VERIFIED'


def test_photo_upload_is_validated_and_stored(client):
    image=Image.new('RGB',(320,220),(20,80,60));buf=BytesIO();image.save(buf,format='PNG')
    res=client.post('/api/photos',files={'file':('test.png',buf.getvalue(),'image/png')})
    assert res.status_code==200,res.text
    photo=res.json()['url']
    assert photo.startswith('/api/photos/') and photo.endswith('.webp')
    get=client.get(photo)
    assert get.status_code==200 and get.content[:4] == b'RIFF'
    assert client.get('/static/uploads/' + res.json()['filename']).status_code == 404


def test_unknown_vehicle_rejected(client):
    payload=sample_payload();payload['vehicle_id']='not-in-catalog'
    res=client.post('/api/valuation',json=payload)
    assert res.status_code==404


def test_verified_comparables_are_blended_into_local_estimate(client):
    headers={'X-Admin-Key':ADMIN}
    from datetime import date
    fx=client.post('/api/admin/fx-rates',headers=headers,json={
        'currency_code':'EUR','units_per_usd':0.92,'as_of':date.today().isoformat(),'source':'Banque centrale · fichier contrôle','status':'VERIFIED'
    })
    assert fx.status_code==200
    records=[]
    for idx,(price,km) in enumerate([(29500,42000),(31200,50000),(30500,47000)]):
        records.append({
            'vehicle_id':'bmw-3-series-g20-330i','country_code':'DE','sale_year':2022,
            'mileage_km':km,'price':price,'currency_code':'EUR','sold_at':f'2026-0{idx+1}-15',
            'source':f'Facture contrôlée {idx+1}','verified':True
        })
    imported=client.post('/api/admin/comparables/import',headers=headers,json=records)
    assert imported.status_code==200, imported.text
    payload=sample_payload();payload['country_code']='DE'
    result=client.post('/api/valuation',json=payload)
    assert result.status_code==200,result.text
    breakdown=result.json()['result']['breakdown']
    assert breakdown['comparable_count']==3
    assert breakdown['comparable_blend']==0.2
    assert breakdown['comparable_median_usd']>0


def test_repaired_minor_accident_has_smaller_discount(client):
    payload=sample_payload()
    payload['repaired']=False
    not_repaired=client.post('/api/valuation',json=payload).json()['result']['breakdown']['adjustments']
    penalty_a=next(x['amount_usd'] for x in not_repaired if x['label']=="Historique d'accident / structure")
    payload['repaired']=True
    repaired=client.post('/api/valuation',json=payload).json()['result']['breakdown']['adjustments']
    penalty_b=next(x['amount_usd'] for x in repaired if x['label']=="Historique d'accident / structure")
    assert penalty_b > penalty_a  # less negative after documented non-structural repair


def test_admin_can_add_new_vehicle_record(client):
    record={
        'id':'test-brand-model-2024','make':'Test Motors','model':'Model T','generation':'T1',
        'trim':'Premium','year_start':2024,'year_end':2026,'engine':'2.0 Turbo','fuel':'Essence',
        'transmission':'Automatique','body':'Berline','msrp_usd':42000,
        'vehicle_class':'mainstream','image_path':'/static/car-placeholder.svg','source':'verified_internal'
    }
    res=client.post('/api/admin/vehicles',headers={'X-Admin-Key':ADMIN},json=record)
    assert res.status_code==200,res.text
    search=client.get('/api/vehicles?q=Model%20T')
    assert any(x['id']==record['id'] for x in search.json())


def test_service_worker_and_manifest_are_served(client):
    sw=client.get('/service-worker.js')
    manifest=client.get('/static/manifest.webmanifest')
    assert sw.status_code==200 and 'Service-Worker-Allowed' in sw.headers
    assert manifest.status_code==200
    assert manifest.json()['short_name']=='FAIR VALUE'


def test_currency_without_rate_never_fakes_local_conversion(client):
    meta=client.get('/api/meta').json()
    known={rate['currency_code'] for rate in meta['fx_rates']}
    country=next(item for item in meta['countries'] if item['currency'] not in known)
    payload=sample_payload();payload['country_code']=country['code']
    result=client.post('/api/valuation',json=payload)
    assert result.status_code==200,result.text
    pricing=result.json()['result']['pricing']
    assert pricing['currency_code']==country['currency']
    assert pricing['fair_price_local'] is None
    assert pricing['fair_price_usd']>0


def _gallery_test_image(color=(30, 90, 70)):
    image = Image.new('RGB', (320, 220), color)
    buf = BytesIO()
    image.save(buf, format='PNG')
    return buf.getvalue()


def test_vehicle_photo_gallery_requires_admin_and_rights_confirmation(client):
    image = _gallery_test_image()
    denied = client.post(
        '/api/admin/vehicles/bmw-3-series-g20-330i/photos',
        files=[('files', ('front.png', image, 'image/png'))],
        data={'view_type': 'exterior', 'source_note': 'Owned image', 'rights_confirmed': 'true'},
    )
    assert denied.status_code == 401
    no_rights = client.post(
        '/api/admin/vehicles/bmw-3-series-g20-330i/photos',
        headers={'X-Admin-Key': ADMIN},
        files=[('files', ('front.png', image, 'image/png'))],
        data={'view_type': 'exterior', 'source_note': 'Owned image', 'rights_confirmed': 'false'},
    )
    assert no_rights.status_code == 422


def test_vehicle_photo_gallery_upload_list_filter_and_delete(client):
    vehicle_id = 'bmw-3-series-g20-330i'
    headers = {'X-Admin-Key': ADMIN}
    files = [
        ('files', ('front.png', _gallery_test_image((30, 90, 70)), 'image/png')),
        ('files', ('dashboard.png', _gallery_test_image((70, 90, 130)), 'image/png')),
    ]
    upload = client.post(
        f'/api/admin/vehicles/{vehicle_id}/photos',
        headers=headers,
        files=files,
        data={
            'view_type': 'exterior',
            'caption': 'BMW G20 reference photo',
            'source_note': 'Photographe propriétaire · autorisation archivée',
            'rights_confirmed': 'true',
            'primary_index': '0',
        },
    )
    assert upload.status_code == 200, upload.text
    assert upload.json()['uploaded'] == 2
    gallery = client.get(f'/api/vehicles/{vehicle_id}/photos')
    assert gallery.status_code == 200
    body = gallery.json()
    assert body['photo_count'] == 2
    assert body['photos'][0]['is_primary'] is True
    assert client.get(f'/api/vehicles/{vehicle_id}').json()['image_path'] == body['photos'][0]['image_path']
    assert all(p['image_path'].endswith('.webp') for p in body['photos'])
    first_photo = body['photos'][0]
    image_response = client.get(first_photo['image_path'])
    assert image_response.status_code == 200
    assert image_response.headers['content-type'].startswith('image/webp')
    vehicle = client.get(f'/api/vehicles/{vehicle_id}').json()
    assert vehicle['photo_count'] == 2
    admin_status = client.get('/api/admin/status', headers=headers).json()
    assert admin_status['vehicle_photos'] == 2
    deleted = client.delete(f"/api/admin/vehicle-photos/{first_photo['id']}", headers=headers)
    assert deleted.status_code == 200
    after = client.get(f'/api/vehicles/{vehicle_id}/photos').json()
    assert after['photo_count'] == 1
    assert after['photos'][0]['is_primary'] is True
    assert client.get(f'/api/vehicles/{vehicle_id}').json()['image_path'] == after['photos'][0]['image_path']
