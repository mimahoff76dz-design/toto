const API = '/api';
let metaData = null;
let allVehicles = [];
let selectedVehicle = null;
let uploadedPhotos = [];
let vehicleGalleryPhotos = [];
let activeGalleryFilter = 'all';
let adminGalleryVehicleId = '';
let adminKeyValue = '';
let currentView = 'dashboard';

const $ = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (value, digits=0) => value === null || value === undefined ? '—' : new Intl.NumberFormat('fr-FR', {maximumFractionDigits:digits, minimumFractionDigits:digits}).format(value);
const money = (value, code) => value === null || value === undefined ? 'Non disponible' : `${fmt(value)} ${code}`;

async function api(path, options={}) {
  const headers = new Headers(options.headers || {});
  if (adminKeyValue && path.startsWith('/admin/')) headers.set('X-Admin-Key', adminKeyValue);
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) headers.set('Content-Type','application/json');
  const response = await fetch(`${API}${path}`, {...options, headers});
  const contentType = response.headers.get('content-type') || '';
  const body = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) throw new Error(body?.detail || body?.message || `Erreur ${response.status}`);
  return body;
}

function toast(message, isError=false) {
  const el=$('toast'); el.textContent=message; el.className=`toast show${isError?' error':''}`;
  clearTimeout(toast.timer); toast.timer=setTimeout(()=>el.className='toast',4200);
}

function showView(name) {
  currentView=name;
  document.querySelectorAll('.view').forEach(el=>el.classList.toggle('active',el.id===`${name}View`));
  document.querySelectorAll('.nav-link').forEach(el=>el.classList.toggle('active',el.dataset.view===name));
  const labels={dashboard:'Vue d’ensemble',estimate:'Nouvelle estimation',history:'Historique',catalog:'Catalogue mondial',method:'Méthodologie',admin:'FAIR DATA / Admin'};
  $('breadcrumbCurrent').textContent=labels[name]||name;
  $('sidebar').classList.remove('open');
  if(name==='history') loadHistory();
  if(name==='catalog') loadCatalog();
  window.scrollTo({top:0,behavior:'smooth'});
}

document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>showView(button.dataset.view)));
document.querySelectorAll('[data-go]').forEach(button=>button.addEventListener('click',()=>showView(button.dataset.go)));
$('mobileMenu').addEventListener('click',()=>$('sidebar').classList.toggle('open'));
$('todayDate').textContent=new Intl.DateTimeFormat('fr-FR',{day:'2-digit',month:'short',year:'numeric'}).format(new Date());

async function initialize() {
  try {
    const [meta, brands, vehicles, health] = await Promise.all([api('/meta'),api('/brands'),api('/vehicles?limit=5000'),api('/health')]);
    metaData=meta; allVehicles=vehicles;
    populateCountries(meta.countries);
    populateBrands(brands);
    populateCatalogBrandFilter(brands);
    $('metricVehicles').textContent=fmt(meta.catalogue_count);
    $('metricCountries').textContent=fmt(meta.countries.length);
    $('metricRates').textContent=fmt(meta.fx_rates.length);
    $('metricValuations').textContent=fmt(health.valuations_saved);
    $('catalogState').textContent=`${meta.catalogue_count} fiches initiales`;
    $('fxState').textContent=`${meta.fx_rates.length} devises · démo`;
    $('catalogCount').textContent=`${vehicles.length} fiches`;
    updateCurrencyNotice();
    loadDashboardRecent();
  } catch(error) {
    toast(`Connexion au moteur impossible : ${error.message}`,true);
  }
}

function populateCountries(countries) {
  const select=$('countryCode');
  select.innerHTML=countries.map(c=>`<option value="${c.code}" ${c.code==='DZ'?'selected':''}>${escapeHtml(c.name)} (${c.code}) · ${escapeHtml(c.currency)}</option>`).join('');
  select.addEventListener('change',updateCurrencyNotice);
}
let brandVehicleCache = [];
function populateBrands(brands) {
  $('brandSelect').innerHTML='<option value="">Choisir une marque</option>'+brands.map(b=>`<option value="${escapeHtml(b.name)}">${escapeHtml(b.name)} · ${b.model_count}</option>`).join('');
  $('brandSelect').onchange=async()=>{
    const brand=$('brandSelect').value;
    $('vehicleSelect').disabled=true;
    $('vehicleSelect').innerHTML='<option value="">Chargement des versions…</option>';
    selectedVehicle=null; resetVehiclePreview();
    if(!brand){$('vehicleSelect').innerHTML=`<option value="">Sélectionnez d'abord un constructeur</option>`;return;}
    try{
      brandVehicleCache=(await api(`/vehicles?brand=${encodeURIComponent(brand)}&limit=5000`)).filter(v=>v.pricing_available!==false);
      $('vehicleSelect').innerHTML='<option value="">Choisir un modèle / une version</option>'+brandVehicleCache.map(v=>`<option value="${escapeHtml(v.id)}">${escapeHtml(v.model)} · ${escapeHtml(v.trim||v.generation||'Version')} (${v.year_start}–${v.year_end})</option>`).join('');
      $('vehicleSelect').disabled=false;
    }catch(error){$('vehicleSelect').innerHTML='<option value="">Erreur de chargement</option>';toast(error.message,true);}
  };
  $('vehicleSelect').onchange=async()=>{
    selectedVehicle=brandVehicleCache.find(v=>v.id===$('vehicleSelect').value)||allVehicles.find(v=>v.id===$('vehicleSelect').value)||null;
    if(!selectedVehicle){resetVehiclePreview();return;}
    $('year').min=selectedVehicle.year_start; $('year').max=selectedVehicle.year_end; $('year').value=selectedVehicle.year_end>new Date().getFullYear()?new Date().getFullYear():selectedVehicle.year_end;
    $('fuel').value=selectedVehicle.fuel||''; $('transmission').value=selectedVehicle.transmission||'';
    $('previewName').textContent=`${selectedVehicle.make} ${selectedVehicle.model} ${selectedVehicle.trim||''}`;
    $('previewSpecs').textContent=`${selectedVehicle.generation||'Génération non précisée'} · ${selectedVehicle.engine||'Motorisation non précisée'} · ${selectedVehicle.body||'Carrosserie'}`;
    $('vehicleImage').src=selectedVehicle.image_path||'/static/car-placeholder.svg';
    $('vehicleImage').alt=`Visuel de ${selectedVehicle.make} ${selectedVehicle.model}`;
    await loadVehicleGallery(selectedVehicle.id);
  };
}
async function chooseVehicleForEstimate(vehicleId){
  const vehicle=await api(`/vehicles/${encodeURIComponent(vehicleId)}`);
  showView('estimate');
  $('brandSelect').value=vehicle.make;
  await $('brandSelect').onchange();
  $('vehicleSelect').value=vehicle.id;
  $('vehicleSelect').dispatchEvent(new Event('change'));
}
function resetVehiclePreview(){
  $('year').value='';$('fuel').value='';$('transmission').value='';$('previewName').textContent='Aucun véhicule sélectionné';$('previewSpecs').textContent='Sélectionnez un véhicule du catalogue pour afficher sa fiche.';$('vehicleImage').src='/static/car-placeholder.svg';
  vehicleGalleryPhotos=[];$('vehicleGallery').classList.add('hidden');$('vehicleGalleryGrid').innerHTML='';$('galleryCount').textContent='0 photo';
}

const photoViewLabels={exterior:'Extérieur',interior:'Intérieur',detail:'Détails',press:'Presse',other:'Autre'};
async function loadVehicleGallery(vehicleId){
  const section=$('vehicleGallery');section.classList.remove('hidden');
  $('galleryIntro').textContent='Chargement des photos associées à cette fiche…';
  $('vehicleGalleryGrid').innerHTML='<div class="gallery-empty">Chargement de la galerie…</div>';$('galleryCount').textContent='…';
  activeGalleryFilter='all';document.querySelectorAll('[data-gallery-filter]').forEach(b=>b.classList.toggle('active',b.dataset.galleryFilter==='all'));
  try{
    const data=await api(`/vehicles/${encodeURIComponent(vehicleId)}/photos`);
    if(!selectedVehicle||selectedVehicle.id!==vehicleId)return;
    vehicleGalleryPhotos=data.photos||[];
    $('galleryIntro').textContent=`${data.vehicle_name} · photos de la fiche sélectionnée, stockées sur FAIR VALUE.`;
    renderVehicleGallery();
  }catch(error){$('galleryIntro').textContent='Impossible de charger la galerie.';$('vehicleGalleryGrid').innerHTML=`<div class="gallery-empty">${escapeHtml(error.message)}</div>`;}
}
function renderVehicleGallery(){
  const filtered=activeGalleryFilter==='all'?vehicleGalleryPhotos:vehicleGalleryPhotos.filter(p=>p.view_type===activeGalleryFilter);
  $('galleryCount').textContent=`${vehicleGalleryPhotos.length} photo${vehicleGalleryPhotos.length>1?'s':''}`;
  if(!vehicleGalleryPhotos.length){$('vehicleGalleryGrid').innerHTML='<div class="gallery-empty"><b>Aucune photo enregistrée pour cette version.</b><span>Les images apparaîtront ici dès qu’elles auront été ajoutées à sa galerie FAIR DATA.</span></div>';return;}
  if(!filtered.length){$('vehicleGalleryGrid').innerHTML=`<div class="gallery-empty">Aucune photo dans la catégorie « ${escapeHtml(photoViewLabels[activeGalleryFilter]||activeGalleryFilter)} ».</div>`;return;}
  $('vehicleGalleryGrid').innerHTML=filtered.map((p,i)=>`<button type="button" class="gallery-photo" data-photo-index="${vehicleGalleryPhotos.indexOf(p)}"><img loading="lazy" src="${escapeHtml(p.image_path)}" alt="${escapeHtml(p.caption||'Photo du véhicule')}"/><span class="gallery-photo-meta"><b>${escapeHtml(p.caption||'Photo du véhicule')}</b><small>${escapeHtml(photoViewLabels[p.view_type]||'Photo')}${p.is_primary?' · Principale':''}</small></span></button>`).join('');
  $('vehicleGalleryGrid').querySelectorAll('[data-photo-index]').forEach(button=>button.addEventListener('click',()=>openVehiclePhoto(Number(button.dataset.photoIndex))));
}
function openVehiclePhoto(index){
  const photo=vehicleGalleryPhotos[index];if(!photo)return;
  $('vehiclePhotoFull').src=photo.image_path;$('vehiclePhotoFull').alt=photo.caption||'Photo du véhicule';$('vehiclePhotoCaption').textContent=`${photo.caption||'Photo du véhicule'} · ${photoViewLabels[photo.view_type]||'Photo'}`;
  $('vehiclePhotoDialog').showModal();
}
document.querySelectorAll('[data-gallery-filter]').forEach(button=>button.addEventListener('click',()=>{activeGalleryFilter=button.dataset.galleryFilter;document.querySelectorAll('[data-gallery-filter]').forEach(b=>b.classList.toggle('active',b===button));renderVehicleGallery();}));
$('vehiclePhotoDialog').addEventListener('click',event=>{if(event.target===$('vehiclePhotoDialog'))$('vehiclePhotoDialog').close();});
function updateCurrencyNotice(){
  if(!metaData)return;
  const code=$('countryCode').value;
  const country=metaData.countries.find(c=>c.code===code);
  const rate=metaData.fx_rates.find(r=>r.currency_code===country?.currency);
  const rateDate=rate?.as_of?new Date(`${rate.as_of.slice(0,10)}T00:00:00Z`):null;
  const ageDays=rateDate?Math.floor((Date.now()-rateDate.getTime())/86400000):Infinity;
  const fresh=!!rate&&rate.status==='VERIFIED'&&ageDays>=0&&ageDays<=7;
  const el=$('fxState');
  if(el)el.textContent=fresh?`${country.currency} · vérifié`:(rate?`${country.currency} · taux périmé / non vérifié`:'Taux manquant');
}

function selectedChecks(selector){return [...document.querySelectorAll(selector+':checked')].map(el=>el.value);}
async function handlePhotos(files){
  const chosen=[...files].slice(0,10-uploadedPhotos.length);
  for(const file of chosen){
    if(file.size>8*1024*1024){toast(`${file.name} dépasse 8 Mo.`,true);continue;}
    try{
      const body=new FormData();body.append('file',file);
      const result=await api('/photos',{method:'POST',body});uploadedPhotos.push(result.url);
      const img=document.createElement('img');img.src=result.url;img.alt='Photo ajoutée';$('photoPreviews').appendChild(img);
    }catch(error){toast(`Photo refusée : ${error.message}`,true);}
  }
  $('photoFiles').value='';
}
$('photoFiles').addEventListener('change',e=>handlePhotos(e.target.files));

$('valuationForm').addEventListener('submit',async (event)=>{
  event.preventDefault();
  if(!selectedVehicle){toast('Sélectionnez une fiche véhicule du catalogue.',true);return;}
  const button=$('calculateButton');button.disabled=true;button.innerHTML='Calcul en cours… <span>◌</span>';
  const payload={
    vehicle_id:selectedVehicle.id,country_code:$('countryCode').value,year:Number($('year').value),mileage:Number($('mileage').value),mileage_unit:$('mileageUnit').value,
    fuel:$('fuel').value||null,transmission:$('transmission').value||null,
    accident:$('accident').value==='true',accident_severity:$('accidentSeverity').value,
    structural_damage:$('structuralDamage').checked,airbags_deployed:$('airbagsDeployed').checked,repaired:$('repaired').checked,
    repainted_panels:Number($('repaintedPanels').value||0),full_repaint:$('fullRepaint').checked,
    scratches:$('scratches').value,dents:$('dents').value,rust:$('rust').value,mechanical_issues:selectedChecks('.mechanical-issue'),
    interior_condition:$('interiorCondition').value,maintenance_history:$('maintenanceHistory').value,owners_count:Number($('ownersCount').value),import_status:$('importStatus').value,
    options:selectedChecks('.vehicle-option'),photos:uploadedPhotos,notes:$('notes').value||null
  };
  try{
    const response=await api('/valuation',{method:'POST',body:JSON.stringify(payload)});
    renderResult(response.id,response.result);
    toast('Estimation créée et enregistrée.');
    const health=await api('/health');$('metricValuations').textContent=fmt(health.valuations_saved);
  }catch(error){toast(error.message,true);}
  finally{button.disabled=false;button.innerHTML='Calculer le FAIR PRICE <span>→</span>';}
});

function renderResult(id,result){
  $('resultEmpty').classList.add('hidden');$('resultContent').classList.remove('hidden');
  const p=result.pricing,loc=result.location;
  $('resultLabel').textContent=p.price_label||'PRIX INDICATIF';
  $('resultMarketStatus').textContent=p.market_supported?'Comparables locaux récents présents · précision statistique à valider':'Pas assez de ventes locales vérifiées — valeur indicative uniquement';
  $('resultMarketStatus').classList.toggle('market-supported',!!p.market_supported);
  $('resultPrice').textContent=p.fair_price_local===null?money(p.fair_price_usd,'USD'):money(p.fair_price_local,loc.currency_code);
  $('resultUsd').textContent=`Équivalent de référence : ${money(p.fair_price_usd,'USD')}`;
  $('resultLow').textContent=p.low_local===null?money(p.low_usd,'USD'):money(p.low_local,loc.currency_code);
  $('resultHigh').textContent=p.high_local===null?money(p.high_usd,'USD'):money(p.high_local,loc.currency_code);
  $('confidenceScore').textContent=`${result.confidence.score}/100`;
  $('confidenceBar').style.width=`${result.confidence.score}%`;
  $('confidenceLabel').textContent=`${result.confidence.label} · ${result.confidence.meaning}`;
  const breakdown=[['Référence constructeur',result.breakdown.reference_msrp_usd],['Valeur après dépréciation',result.breakdown.age_value_usd],['Ajustement kilométrique',result.breakdown.mileage_adjustment_usd],['Ajustement marché',result.breakdown.market_adjustment_usd],['Ajustement par comparables',money(result.breakdown.comparable_adjustment_usd,'USD')],['Comparables vérifiés',result.breakdown.comparable_count ? `${result.breakdown.comparable_count} · médiane ${money(result.breakdown.comparable_median_usd,'USD')}` : 'Aucun'],['Poids des comparables',`${Math.round(result.breakdown.comparable_blend*100)} %`]];
  $('breakdownRows').innerHTML=breakdown.map(([label,value])=>`<div class="breakdown-row"><span>${escapeHtml(label)}</span><b>${money(value,'USD')}</b></div>`).join('')+result.breakdown.adjustments.map(a=>`<div class="breakdown-row"><span>${escapeHtml(a.label)}</span><b>${money(a.amount_usd,'USD')}</b></div>`).join('');
  $('repairTotal').textContent=result.breakdown.estimated_repairs_local===null?money(result.breakdown.estimated_repairs_usd,'USD'):money(result.breakdown.estimated_repairs_local,loc.currency_code);
  $('repairRows').innerHTML=result.breakdown.repair_items.length?result.breakdown.repair_items.map(r=>`<div class="repair-row"><span>${escapeHtml(r.label)}</span><b>${r.estimated_cost_local===null?money(r.estimated_cost_usd,'USD'):money(r.estimated_cost_local,loc.currency_code)}</b></div>`).join(''):'<div class="repair-row"><span>Aucun défaut mécanique déclaré</span><b>—</b></div>';
  $('resultWarnings').innerHTML=result.warnings.map(w=>`<p>${escapeHtml(w)}</p>`).join('');
  $('pdfLink').href=`/api/valuation/${encodeURIComponent(id)}/report.pdf`;
  $('resultId').textContent=`RÉFÉRENCE ${id} · ENGINE ${result.engine_version}`;
  $('newEstimateBtn').onclick=()=>{ $('valuationForm').reset();uploadedPhotos=[];$('photoPreviews').innerHTML='';selectedVehicle=null;resetVehiclePreview();$('resultContent').classList.add('hidden');$('resultEmpty').classList.remove('hidden');window.scrollTo({top:0,behavior:'smooth'});};
  $('resultPanel').scrollIntoView({behavior:'smooth',block:'start'});
}

async function loadDashboardRecent(){
  try{
    const items=await api('/history?limit=4');
    if(!items.length)return;
    $('dashboardRecent').classList.remove('empty-state','compact-empty');
    $('dashboardRecent').innerHTML=`<div class="table-scroll"><table class="history-table"><thead><tr><th>VÉHICULE</th><th>PAYS</th><th>FAIR PRICE</th><th>DATE</th><th></th></tr></thead><tbody>${items.map(i=>`<tr><td><strong>${escapeHtml(i.vehicle.make)} ${escapeHtml(i.vehicle.model)}</strong>${i.vehicle.year} · ${fmt(i.vehicle.mileage_km)} km</td><td>${escapeHtml(i.location.country)}</td><td>${i.fair_price_local==null?money(i.fair_price_usd,'USD'):money(i.fair_price_local,i.currency_code)}</td><td>${new Date(i.created_at).toLocaleDateString('fr-FR')}</td><td><button class="open-report" data-report="${escapeHtml(i.id)}">PDF ↗</button></td></tr>`).join('')}</tbody></table></div>`;
    document.querySelectorAll('[data-report]').forEach(b=>b.addEventListener('click',()=>window.open(`/api/valuation/${encodeURIComponent(b.dataset.report)}/report.pdf`,'_blank')));
  }catch(e){/* Dashboard remains usable when history is empty. */}
}

async function loadHistory(){
  const container=$('historyTable');container.innerHTML='<div class="empty-state"><span>◌</span><b>Chargement de l’historique</b></div>';
  try{
    const items=await api('/history?limit=100');
    if(!items.length){container.className='empty-state';container.innerHTML='<span>◷</span><b>Aucune estimation enregistrée</b><small>Vos futurs rapports apparaîtront dans cet espace.</small>';return;}
    container.className='';container.innerHTML=`<table class="history-table"><thead><tr><th>VÉHICULE</th><th>PAYS</th><th>FAIR PRICE</th><th>CONFIANCE</th><th>DATE</th><th>RAPPORT</th></tr></thead><tbody>${items.map(i=>`<tr><td><strong>${escapeHtml(i.vehicle.make)} ${escapeHtml(i.vehicle.model)}</strong>${i.vehicle.year} · ${fmt(i.vehicle.mileage_km)} km</td><td>${escapeHtml(i.location.country)}</td><td>${i.fair_price_local==null?money(i.fair_price_usd,'USD'):money(i.fair_price_local,i.currency_code)}</td><td>${i.confidence.score}/100</td><td>${new Date(i.created_at).toLocaleString('fr-FR')}</td><td><button class="open-report" data-report="${escapeHtml(i.id)}">Télécharger ↗</button></td></tr>`).join('')}</tbody></table>`;
    document.querySelectorAll('[data-report]').forEach(b=>b.addEventListener('click',()=>window.open(`/api/valuation/${encodeURIComponent(b.dataset.report)}/report.pdf`,'_blank')));
  }catch(error){container.className='empty-state';container.innerHTML=`<b>Impossible de lire l’historique</b><small>${escapeHtml(error.message)}</small>`;}
}
$('refreshHistory').addEventListener('click',loadHistory);

function populateCatalogBrandFilter(brands){$('catalogBrandFilter').innerHTML='<option value="">Toutes les marques</option>'+brands.map(b=>`<option value="${escapeHtml(b.name)}">${escapeHtml(b.name)}</option>`).join('');}
async function loadCatalog(){
  const q=$('catalogSearch').value.trim();const brand=$('catalogBrandFilter').value;
  const params=new URLSearchParams({limit:'500',offset:'0'});if(q)params.set('q',q);if(brand)params.set('brand',brand);
  try{
    const data=await api(`/catalog/models?${params}`);
    const items=data.items||[];$('catalogCount').textContent=`${fmt(data.total)} modèles`;
    const grid=$('catalogGrid');
    if(!items.length){grid.innerHTML='<div class="empty-state"><b>Aucun modèle trouvé</b><small>Importez le référentiel mondial via FAIR DATA.</small></div>';return;}
    grid.innerHTML=items.map(m=>`<article class="vehicle-card catalog-model-card"><img src="/static/car-placeholder.svg" alt="Visuel de ${escapeHtml(m.make)} ${escapeHtml(m.model)}"/><div class="vehicle-card-copy"><small>${escapeHtml(m.make.toUpperCase())} · MODÈLE</small><h3>${escapeHtml(m.model)}</h3><p>${m.year_start||'—'}–${m.year_end||'—'} · ${fmt(m.generation_count)} générations · ${fmt(m.engine_count)} motorisations</p><div class="vehicle-card-footer"><span>Catalogue technique</span><button type="button" data-model-details="${escapeHtml(m.id)}">Voir les générations ↗</button></div><div class="catalog-model-details" id="details-${escapeHtml(m.id)}"></div></div></article>`).join('');
    grid.querySelectorAll('[data-model-details]').forEach(button=>button.addEventListener('click',async()=>{
      const modelId=button.dataset.modelDetails, target=$(`details-${modelId}`);
      if(target.dataset.loaded==='1'){target.classList.toggle('hidden');return;}
      button.disabled=true;button.textContent='Chargement…';
      try{
        const [response, photoResponse]=await Promise.all([
          api(`/catalog/models/${encodeURIComponent(modelId)}/generations`),
          api(`/catalog/models/${encodeURIComponent(modelId)}/photos`)
        ]);
        const photoMarkup=(photoResponse.photos||[]).map(p=>`<figure class="catalog-model-photo"><img loading="lazy" src="${escapeHtml(p.image_path)}" alt="${escapeHtml(p.caption||'Photo du modèle')}"/><figcaption>${escapeHtml(p.caption||'Photo')} · ${escapeHtml(p.author||'Auteur non renseigné')} · ${escapeHtml(p.license)}</figcaption></figure>`).join('');
        target.innerHTML=(photoMarkup?'<div class="catalog-model-gallery">'+photoMarkup+'</div>':'<p>Aucune photo sous licence enregistrée pour ce modèle.</p>')+(response.generations||[]).map(g=>`<details class="catalog-generation"><summary><b>${escapeHtml(g.generation)}</b> · ${g.year_start||'—'}–${g.year_end||'—'} · ${fmt(g.engine_count)} motorisations</summary><div class="catalog-engine-list" data-generation="${escapeHtml(g.id)}">Chargement des motorisations…</div></details>`).join('')||'<p>Aucune génération documentée.</p>';
        target.dataset.loaded='1';target.classList.remove('hidden');button.textContent='Masquer les générations';
        target.querySelectorAll('[data-generation]').forEach(async container=>{
          try{
            const engines=await api(`/catalog/generations/${encodeURIComponent(container.dataset.generation)}/engines`);
            container.innerHTML=(engines.engines||[]).map(e=>`<div class="catalog-engine"><b>${escapeHtml(e.engine_label)}</b><small>${escapeHtml(e.fuel_type||'Carburant non renseigné')} · ${escapeHtml(e.transmission||'Boîte non renseignée')} · ${e.power_hp?fmt(e.power_hp)+' ch':'Puissance non renseignée'} · ${escapeHtml(e.drivetrain||'')}</small><small>${e.displacement_cc?fmt(e.displacement_cc)+' cm³ · ':''}${e.cylinders?fmt(e.cylinders)+' cylindres · ':''}${e.top_speed_kmh?fmt(e.top_speed_kmh)+' km/h':' '}</small><em>Fiche technique uniquement · prix non vérifié</em></div>`).join('')||'<p>Aucune motorisation documentée.</p>';
          }catch(error){container.textContent=error.message;}
        });
      }catch(error){target.textContent=error.message;button.textContent='Réessayer';}
      finally{button.disabled=false;}
    }));
  }catch(error){toast(error.message,true);}
}
let catalogSearchTimer;
$('catalogSearch').addEventListener('input',()=>{clearTimeout(catalogSearchTimer);catalogSearchTimer=setTimeout(loadCatalog,220);});
$('catalogBrandFilter').addEventListener('change',loadCatalog);

async function loadCatalogPhotoModelOptions(query=''){
  const params=new URLSearchParams({limit:'500'});if(query.trim())params.set('q',query.trim());
  try{
    const data=await api(`/catalog/models?${params}`);
    const select=$('catalogPhotoModel'),previous=select.value;
    select.innerHTML='<option value="">Choisir un modèle</option>'+(data.items||[]).map(m=>`<option value="${escapeHtml(m.id)}">${escapeHtml(m.make)} · ${escapeHtml(m.model)} · ${fmt(m.generation_count)} générations</option>`).join('');
    if((data.items||[]).some(m=>m.id===previous))select.value=previous;
  }catch(error){$('catalogPhotoFeedback').textContent=error.message;}
}
let catalogPhotoSearchTimer;
$('catalogPhotoModelSearch').addEventListener('input',()=>{clearTimeout(catalogPhotoSearchTimer);catalogPhotoSearchTimer=setTimeout(()=>loadCatalogPhotoModelOptions($('catalogPhotoModelSearch').value),250);});
$('uploadCatalogPhoto').addEventListener('click',async()=>{
  const modelId=$('catalogPhotoModel').value,file=$('catalogPhotoFile').files?.[0];
  if(!modelId||!file){toast('Choisissez un modèle et une image.',true);return;}
  if(!$('catalogPhotoRights').checked){toast('Confirmez les droits de cette image.',true);return;}
  const body=new FormData();body.append('file',file);
  body.append('author',$('catalogPhotoAuthor').value.trim());
  body.append('license_name',$('catalogPhotoLicense').value.trim());
  body.append('source_url',$('catalogPhotoSource').value.trim());
  body.append('attribution',$('catalogPhotoAttribution').value.trim());
  body.append('caption',$('catalogPhotoCaption').value.trim());
  body.append('rights_confirmed','true');
  const button=$('uploadCatalogPhoto'),feedback=$('catalogPhotoFeedback');
  button.disabled=true;button.textContent='Ajout de la photo…';
  try{
    const result=await api(`/admin/catalog/models/${encodeURIComponent(modelId)}/photos`,{method:'POST',body});
    feedback.textContent=`Photo ajoutée. Licence : ${result.license}. Attribution : ${result.attribution}`;
    $('catalogPhotoFile').value='';toast('Photo ajoutée à la galerie du modèle.');
    if(currentView==='catalog')loadCatalog();
  }catch(error){feedback.textContent=error.message;toast(error.message,true);}
  finally{button.disabled=false;button.textContent='Ajouter à la galerie →';}
});
$('adminLogin').addEventListener('click',async()=>{
  const entered=$('adminKey').value.trim();if(!entered){$('adminFeedback').textContent='Saisissez la clé administrateur.';return;}
  adminKeyValue=entered;
  try{const status=await api('/admin/status');$('adminWorkspace').classList.remove('hidden');$('adminVehicles').textContent=fmt(status.vehicles);$('adminCountries').textContent=fmt(status.countries);$('adminRates').textContent=fmt(status.fx_rates);$('adminValuations').textContent=fmt(status.valuations);$('adminGalleryCount').textContent=`${status.vehicle_photos||0} images · ${status.vehicles_with_photos||0} modèles`;$('adminFeedback').textContent='Accès administrateur accordé. Modifiez les taux et enrichissez le catalogue en utilisant des données validées.';$('adminFeedback').style.color='#38876d';toast('Espace FAIR DATA déverrouillé.');refreshGalleryVehicleOptions();loadCatalogPhotoModelOptions();}
  catch(error){adminKeyValue='';$('adminWorkspace').classList.add('hidden');$('adminFeedback').textContent=error.message;$('adminFeedback').style.color='#b45d54';}
});
$('fxForm').addEventListener('submit',async(e)=>{e.preventDefault();try{const response=await api('/admin/fx-rates',{method:'POST',body:JSON.stringify({currency_code:$('fxCurrency').value.toUpperCase(),units_per_usd:Number($('fxRate').value),as_of:$('fxDate').value,source:$('fxSource').value,status:$('fxStatus').value})});toast(`Taux ${response.currency_code} enregistré.`);const meta=await api('/meta');metaData=meta;updateCurrencyNotice();$('metricRates').textContent=fmt(meta.fx_rates.length);$('fxState').textContent=`${meta.fx_rates.length} devises`;$('adminRates').textContent=fmt(meta.fx_rates.length);}
catch(error){toast(error.message,true);}});
$('importComparables').addEventListener('click',async()=>{try{const parsed=JSON.parse($('comparableJson').value);if(!Array.isArray(parsed))throw new Error('Le JSON doit être un tableau.');const result=await api('/admin/comparables/import',{method:'POST',body:JSON.stringify(parsed)});toast(`${result.imported} comparables importés.`);const status=await api('/admin/status');$('adminValuations').textContent=fmt(status.valuations);$('comparableJson').value='';}catch(error){toast(`Import impossible : ${error.message}`,true);}});
$('vehicleForm').addEventListener('submit',async(e)=>{e.preventDefault();const data={id:$('vId').value.trim(),make:$('vMake').value.trim(),model:$('vModel').value.trim(),generation:$('vGeneration').value.trim()||null,trim:$('vTrim').value.trim()||null,year_start:Number($('vStart').value),year_end:Number($('vEnd').value),engine:$('vEngine').value.trim()||null,fuel:$('vFuel').value.trim()||null,transmission:$('vTransmission').value.trim()||null,body:null,msrp_usd:Number($('vMsrp').value),vehicle_class:$('vClass').value,image_path:$('vImagePath').value.trim()||'/static/car-placeholder.svg',source:'admin_verified_reference'};try{await api('/admin/vehicles',{method:'POST',body:JSON.stringify(data)});toast('Fiche véhicule enregistrée.');allVehicles=await api('/vehicles?limit=500');const brands=await api('/brands');populateBrands(brands);populateCatalogBrandFilter(brands);$('metricVehicles').textContent=fmt(allVehicles.length);$('adminVehicles').textContent=fmt(allVehicles.length);}
catch(error){toast(error.message,true);}});
$('importHierarchyCsv').addEventListener('click',async()=>{
  const file=$('hierarchyCsvFile').files?.[0];
  if(!file){toast('Sélectionnez le CSV des motorisations.',true);return;}
  const body=new FormData();body.append('file',file);
  body.append('source_url',$('hierarchySourceUrl').value.trim());
  body.append('data_license',$('hierarchyDataLicense').value.trim());
  body.append('source_name',$('hierarchySourceName').value.trim());
  const button=$('importHierarchyCsv'),feedback=$('hierarchyImportFeedback');
  button.disabled=true;button.textContent='Import du référentiel…';feedback.textContent='Validation et import des lignes 2016–2026 en cours…';
  try{
    const result=await api('/admin/catalog/import-hierarchy',{method:'POST',body});
    feedback.textContent=`${fmt(result.models_upserted)} modèles · ${fmt(result.generations_upserted)} générations · ${fmt(result.engines_upserted)} motorisations importés. ${fmt(result.skipped_rows)} lignes ignorées. Source : ${result.source} · licence : ${result.license}.`;
    toast('Catalogue hiérarchique importé.');$('hierarchyCsvFile').value='';
    const [brands,health]=await Promise.all([api('/brands'),api('/health')]);
    populateBrands(brands);populateCatalogBrandFilter(brands);$('metricVehicles').textContent=fmt(health.catalogue_records);
    $('adminVehicles').textContent=fmt(health.catalogue_records);$('catalogState').textContent=`${fmt(health.catalogue_records)} fiches techniques / versions`;
    if(currentView==='catalog')loadCatalog();
  }catch(error){feedback.textContent=error.message;toast(`Import mondial impossible : ${error.message}`,true);}
  finally{button.disabled=false;button.textContent='Importer le catalogue mondial →';}
});
$('importCatalog').addEventListener('click',async()=>{try{const parsed=JSON.parse($('catalogJson').value);if(!Array.isArray(parsed))throw new Error('Le JSON doit être un tableau.');const result=await api('/admin/catalog/import',{method:'POST',body:JSON.stringify(parsed)});toast(`${result.imported} fiches catalogue importées.`);allVehicles=await api('/vehicles?limit=500');const brands=await api('/brands');populateBrands(brands);populateCatalogBrandFilter(brands);$('metricVehicles').textContent=fmt((await api('/health')).catalogue_records);$('adminVehicles').textContent=$('metricVehicles').textContent;$('catalogJson').value='';}catch(error){toast(`Import catalogue impossible : ${error.message}`,true);}});
$('exportData').addEventListener('click',async()=>{try{const data=await api('/admin/export');const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='fair-value-data-export.json';a.click();URL.revokeObjectURL(url);toast('Export généré.');}catch(error){toast(error.message,true);}});

async function refreshGalleryVehicleOptions(query=''){
  try{
    const params=new URLSearchParams({limit:'5000'});if(query.trim())params.set('q',query.trim());
    const items=await api(`/vehicles?${params}`);const select=$('photoVehicleSelect');const previous=select.value;
    select.innerHTML='<option value="">Choisir le véhicule exact</option>'+items.map(v=>`<option value="${escapeHtml(v.id)}">${escapeHtml(v.make)} ${escapeHtml(v.model)} · ${escapeHtml(v.generation||'Génération ?')} · ${escapeHtml(v.trim||'Version ?')} (${v.year_start}–${v.year_end})</option>`).join('');
    if(items.some(v=>v.id===previous))select.value=previous;else if(items.length===1)select.value=items[0].id;
    if(select.value)await loadAdminVehiclePhotos(select.value);
  }catch(error){toast(`Catalogue photos : ${error.message}`,true);}
}
async function loadAdminVehiclePhotos(vehicleId){
  adminGalleryVehicleId=vehicleId;const container=$('photoAdminGalleryList');
  if(!vehicleId){container.innerHTML='<div class="gallery-empty">Choisissez un véhicule pour gérer sa bibliothèque d’images.</div>';$('adminGalleryCount').textContent='0 photo';return;}
  try{
    const data=await api(`/vehicles/${encodeURIComponent(vehicleId)}/photos`);
    if(adminGalleryVehicleId!==vehicleId)return;
    $('adminGalleryCount').textContent=`${data.photo_count} photo${data.photo_count>1?'s':''}`;
    if(!data.photos.length){container.innerHTML='<div class="gallery-empty">Aucune image enregistrée pour ce modèle. Importez ses vues ci-dessus.</div>';return;}
    container.innerHTML=data.photos.map(photo=>`<div class="photo-admin-item"><img src="${escapeHtml(photo.image_path)}" alt="${escapeHtml(photo.caption||'Photo')}"/><div><b>${escapeHtml(photo.caption||'Photo du véhicule')}</b><small>${escapeHtml(photoViewLabels[photo.view_type]||'Photo')}${photo.is_primary?' · Principale':''}</small></div>${photo.id?`<button type="button" class="photo-delete" data-delete-photo="${escapeHtml(photo.id)}">Supprimer</button>`:'<small>Image de couverture historique</small>'}</div>`).join('');
    container.querySelectorAll('[data-delete-photo]').forEach(button=>button.addEventListener('click',async()=>{if(!confirm('Supprimer définitivement cette photo de la galerie ?'))return;try{await api(`/admin/vehicle-photos/${encodeURIComponent(button.dataset.deletePhoto)}`,{method:'DELETE'});await loadAdminVehiclePhotos(vehicleId);if(selectedVehicle?.id===vehicleId)await loadVehicleGallery(vehicleId);toast('Photo supprimée.');}catch(error){toast(error.message,true);}}));
  }catch(error){container.innerHTML=`<div class="gallery-empty">${escapeHtml(error.message)}</div>`;}
}
let gallerySearchTimer;
$('photoVehicleSearch').addEventListener('input',()=>{clearTimeout(gallerySearchTimer);gallerySearchTimer=setTimeout(()=>refreshGalleryVehicleOptions($('photoVehicleSearch').value),220);});
$('photoVehicleSelect').addEventListener('change',()=>loadAdminVehiclePhotos($('photoVehicleSelect').value));
$('uploadVehicleGallery').addEventListener('click',async()=>{
  const vehicleId=$('photoVehicleSelect').value;const files=[...($('galleryPhotoFiles').files||[])];
  if(!vehicleId){toast('Choisissez d’abord un véhicule exact.',true);return;}
  if(!files.length){toast('Sélectionnez au moins une photo.',true);return;}
  if(files.length>40){toast('40 photos maximum par import.',true);return;}
  if(!$('photoRightsConfirmed').checked){toast('Confirmez les droits d’utilisation des images.',true);return;}
  if(!$('photoSourceNote').value.trim()){toast('Renseignez la source ou la licence des images.',true);return;}
  const body=new FormData();files.forEach(file=>body.append('files',file));body.append('view_type',$('photoViewType').value);body.append('caption',$('photoCaption').value.trim());body.append('source_note',$('photoSourceNote').value.trim());body.append('rights_confirmed','true');body.append('primary_index','0');
  const button=$('uploadVehicleGallery');button.disabled=true;button.textContent='Import des images…';
  try{const result=await api(`/admin/vehicles/${encodeURIComponent(vehicleId)}/photos`,{method:'POST',body});toast(`${result.uploaded} photo(s) ajoutée(s) à la galerie.`);$('galleryPhotoFiles').value='';$('photoCaption').value='';await loadAdminVehiclePhotos(vehicleId);if(selectedVehicle?.id===vehicleId)await loadVehicleGallery(vehicleId);const status=await api('/admin/status');$('adminGalleryCount').textContent=`${status.vehicle_photos} images · ${status.vehicles_with_photos} modèles`;}catch(error){toast(`Import photos impossible : ${error.message}`,true);}finally{button.disabled=false;button.textContent='Importer les photos →';}
});


$('uploadPhotoZip').addEventListener('click',async()=>{
  const file=$('photoZipFile').files?.[0];
  if(!file){toast('Sélectionnez une archive ZIP.',true);return;}
  if(!$('photoZipRights').checked){toast('Confirmez les droits d’utilisation de toutes les images.',true);return;}
  if(!$('photoZipSource').value.trim()){toast('Renseignez la source ou la licence.',true);return;}
  const body=new FormData();body.append('archive',file);body.append('source_note',$('photoZipSource').value.trim());body.append('rights_confirmed','true');
  const button=$('uploadPhotoZip');button.disabled=true;button.textContent='Import de l’archive…';$('photoZipFeedback').textContent='Import et validation des images en cours…';
  try{const result=await api('/admin/photo-library/import-zip',{method:'POST',body});$('photoZipFeedback').textContent=`${result.imported} images importées dans ${result.vehicles_updated} fiches véhicule.`;$('photoZipFile').value='';toast('Bibliothèque photo importée.');const status=await api('/admin/status');$('adminGalleryCount').textContent=`${status.vehicle_photos} images · ${status.vehicles_with_photos} modèles`;}catch(error){$('photoZipFeedback').textContent=error.message;toast(`Import ZIP impossible : ${error.message}`,true);}finally{button.disabled=false;button.textContent='Importer l’archive →';}
});
$('marketFactorForm').addEventListener('submit',async(event)=>{event.preventDefault();try{const result=await api('/admin/market-factors',{method:'POST',body:JSON.stringify({country_code:$('marketCountry').value.trim().toUpperCase(),factor:Number($('marketFactor').value),as_of:$('marketFactorDate').value,source:$('marketFactorSource').value.trim(),status:$('marketFactorStatus').value})});$('marketFactorFeedback').textContent=`Facteur ${result.country_code} enregistré (${result.status}).`;toast('Calibration pays enregistrée.');}catch(error){$('marketFactorFeedback').textContent=error.message;toast(error.message,true);}});

$('repairFactorForm').addEventListener('submit',async(event)=>{event.preventDefault();try{const result=await api('/admin/repair-factors',{method:'POST',body:JSON.stringify({country_code:$('repairCountry').value.trim().toUpperCase(),factor:Number($('repairFactor').value),as_of:$('repairFactorDate').value,source:$('repairFactorSource').value.trim(),status:$('repairFactorStatus').value})});$('repairFactorFeedback').textContent=`Facteur de réparation ${result.country_code} enregistré (${result.status}).`;toast('Facteur local de réparation enregistré.');}catch(error){$('repairFactorFeedback').textContent=error.message;toast(error.message,true);}});
$('runQualityCheck').addEventListener('click',async()=>{const target=$('qualityReport');target.textContent='Contrôle des référentiels et du backtest…';try{const report=await api('/admin/quality');const coverage=report.coverage;target.className='quality-report';target.innerHTML=`<div class="quality-head"><strong>${report.ready_for_public_launch?'PRÊT POUR REVUE':'MISE EN LIGNE BLOQUÉE'}</strong><span>${escapeHtml(report.status)}</span></div><div class="quality-metrics"><div><b>${fmt(coverage.vehicles)}</b><small>Fiches véhicules</small></div><div><b>${fmt(coverage.countries_in_registry)}</b><small>Pays référencés</small></div><div><b>${fmt(coverage.fx_currencies_fresh_verified)}</b><small>FX récents vérifiés</small></div><div><b>${fmt(coverage.recent_verified_comparables_usable)}</b><small>Ventes utilisables</small></div><div><b>${fmt(report.backtest.test_sales)}</b><small>Ventes de test</small></div><div><b>${report.backtest.mape_pct===null?'—':`${report.backtest.mape_pct}%`}</b><small>MAPE temporel</small></div></div><h4>Points à corriger</h4><ul>${report.blockers.map(item=>`<li>${escapeHtml(item)}</li>`).join('')||'<li>Aucun blocage détecté par ce contrôle. Une revue humaine reste obligatoire.</li>'}</ul><p>${escapeHtml(report.disclaimer)}</p>`;}catch(error){target.className='empty-state';target.textContent=error.message;}});

initialize();

if ('serviceWorker' in navigator) { window.addEventListener('load', () => navigator.serviceWorker.register('/service-worker.js').catch(() => {})); }
