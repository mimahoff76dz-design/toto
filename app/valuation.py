from datetime import datetime, timezone, timedelta, date
from statistics import median
from app.database import db_session
from app.countries import COUNTRY_BY_CODE

CLASS_PARAMS = {
    "mainstream": {"annual": 0.115, "floor": 0.16, "expected_km": 15000, "repair_factor": 1.0},
    "utility": {"annual": 0.105, "floor": 0.18, "expected_km": 18000, "repair_factor": 1.10},
    "premium": {"annual": 0.12, "floor": 0.15, "expected_km": 14000, "repair_factor": 1.15},
    "performance": {"annual": 0.10, "floor": 0.20, "expected_km": 10000, "repair_factor": 1.30},
    "sports": {"annual": 0.09, "floor": 0.24, "expected_km": 9000, "repair_factor": 1.35},
    "luxury": {"annual": 0.115, "floor": 0.18, "expected_km": 12000, "repair_factor": 1.25},
    "exotic": {"annual": 0.075, "floor": 0.33, "expected_km": 6000, "repair_factor": 1.60},
    "ultra_luxury": {"annual": 0.08, "floor": 0.30, "expected_km": 6000, "repair_factor": 1.60},
    "collector_exotic": {"annual": 0.04, "floor": 0.50, "expected_km": 4000, "repair_factor": 1.80},
    "electric_mainstream": {"annual": 0.145, "floor": 0.12, "expected_km": 15000, "repair_factor": 1.0},
    "electric_premium": {"annual": 0.145, "floor": 0.12, "expected_km": 14000, "repair_factor": 1.15},
    "electric_luxury": {"annual": 0.15, "floor": 0.12, "expected_km": 13000, "repair_factor": 1.25},
}
# No hard-coded country price premiums are applied. A country factor is used only
# when an administrator imports a dated, sourced, explicitly verified calibration.
COUNTRY_MARKET_FACTORS = {}

REPAIR_COSTS_USD = {
    "engine": 2200, "gearbox": 1800, "clutch": 900, "suspension": 650,
    "brakes": 450, "electronics": 550, "oil_leak": 500, "battery": 350,
    "air_conditioning": 600, "cooling": 700, "exhaust": 500, "turbo": 1500,
    "hybrid_battery": 2800, "ev_battery": 6500, "unknown": 900,
}
ISSUE_LABELS = {
    "engine":"Anomalie moteur", "gearbox":"Boîte de vitesses", "clutch":"Embrayage",
    "suspension":"Suspension", "brakes":"Freinage", "electronics":"Électronique",
    "oil_leak":"Fuite d'huile", "battery":"Batterie", "air_conditioning":"Climatisation",
    "cooling":"Refroidissement", "exhaust":"Échappement", "turbo":"Turbo",
    "hybrid_battery":"Batterie hybride", "ev_battery":"Batterie haute tension", "unknown":"Défaut non précisé"
}


def _round(v):
    return round(float(v), 2)


def _fresh_verified_date(value, max_age_days=7):
    """True only for an explicitly verified date that is recent and not in the future."""
    if not value:
        return False
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return False
    today = datetime.now(timezone.utc).date()
    age = (today - parsed).days
    return 0 <= age <= max_age_days


def calculate_valuation(payload: dict, vehicle: dict, conn=None):
    # Catalogue-only records have no verified manufacturer price. Never calculate
    # a synthetic valuation from a missing MSRP.
    if not vehicle.get("pricing_available", float(vehicle.get("msrp_usd") or 0) > 0) or float(vehicle.get("msrp_usd") or 0) <= 0:
        raise ValueError("Cette fiche est disponible à titre technique uniquement : aucun prix de référence vérifié n'est enregistré, donc FAIR VALUE ne peut pas calculer d'estimation.")
    own_conn = conn is None
    if own_conn:
        context = db_session()
        conn = context.__enter__()
    try:
        country = COUNTRY_BY_CODE.get(payload["country_code"])
        if not country:
            raise ValueError("Pays non reconnu dans le référentiel ISO.")
        currency = (payload.get("currency_code") or country["currency"]).upper()
        rate_row = conn.execute("SELECT * FROM fx_rates WHERE currency_code=?", (currency,)).fetchone()
        fx_as_of = rate_row["as_of"] if rate_row else None
        fx_status = rate_row["status"] if rate_row else "MISSING"
        fx_current = bool(rate_row and fx_status == "VERIFIED" and _fresh_verified_date(fx_as_of, 7))
        # Never present a stale/demo exchange rate as a current local-currency price.
        rate = float(rate_row["units_per_usd"]) if fx_current else None

        market_factor_row = conn.execute(
            "SELECT * FROM country_market_factors WHERE country_code=?", (payload["country_code"],)
        ).fetchone()
        market_factor_verified = bool(
            market_factor_row
            and market_factor_row["status"] == "VERIFIED"
            and _fresh_verified_date(market_factor_row["as_of"], 90)
        )
        repair_factor_row = conn.execute(
            "SELECT * FROM country_repair_factors WHERE country_code=?", (payload["country_code"],)
        ).fetchone()
        country_repair_factor_verified = bool(
            repair_factor_row
            and repair_factor_row["status"] == "VERIFIED"
            and _fresh_verified_date(repair_factor_row["as_of"], 90)
        )

        year = int(payload["year"])
        age = max(0, datetime.now(timezone.utc).year - year)
        cls = vehicle.get("vehicle_class") or "mainstream"
        params = CLASS_PARAMS.get(cls, CLASS_PARAMS["mainstream"])
        msrp = float(vehicle["msrp_usd"])
        # Smooth piecewise depreciation: fast in early years, slower on older vehicles.
        annual = params["annual"]
        depreciation_factor = 1.0
        for age_year in range(age):
            if age_year < 1:
                step = min(0.22, annual * 1.45)
            elif age_year < 4:
                step = annual
            elif age_year < 8:
                step = annual * 0.78
            elif age_year < 15:
                step = annual * 0.50
            else:
                step = annual * 0.22
            depreciation_factor *= (1 - step)
        depreciation_factor = max(params["floor"], depreciation_factor)
        age_value = msrp * depreciation_factor

        mileage_km = float(payload["mileage"]) * (1.609344 if payload.get("mileage_unit") == "mi" else 1.0)
        expected = max(0, age) * params["expected_km"]
        mileage_delta = 0.0 if expected < 1000 else max(-0.16, min(0.12, (expected - mileage_km) / max(expected, 1) * 0.11))
        mileage_value = age_value * mileage_delta
        subtotal = age_value + mileage_value

        market_factor = float(market_factor_row["factor"]) if market_factor_verified else 1.0
        market_value = subtotal * (market_factor - 1.0)
        subtotal *= market_factor
        algorithmic_market_value = subtotal

        # If enough verified local sold-price evidence exists, blend its robust median
        # with the transparent reference model. All comparables are normalized to USD
        # and adjusted for age and mileage before calculating the median.
        comparable_cutoff = (datetime.now(timezone.utc).date() - timedelta(days=365)).isoformat()
        comparable_rows = conn.execute("""SELECT mc.*, fx.units_per_usd AS fx_rate,
                fx.status AS fx_status, fx.as_of AS fx_as_of
            FROM market_comparables mc
            LEFT JOIN fx_rates fx ON fx.currency_code=mc.currency_code
            WHERE mc.vehicle_id=? AND mc.country_code=? AND mc.verified=1
              AND mc.sale_year BETWEEN ? AND ? AND mc.sold_at>=?
            ORDER BY mc.sold_at DESC LIMIT 200""",
            (vehicle["id"], payload["country_code"], max(1900, year-2), min(2100, year+2), comparable_cutoff)).fetchall()
        comparable_usd = []
        for comp in comparable_rows:
            if not comp["fx_rate"] or comp["fx_status"] != "VERIFIED" or not _fresh_verified_date(comp["fx_as_of"], 7):
                continue
            try:
                sold_date = date.fromisoformat(str(comp["sold_at"])[:10])
                if sold_date > datetime.now(timezone.utc).date():
                    continue
            except (TypeError, ValueError):
                continue
            comp_usd = float(comp["price"]) / float(comp["fx_rate"])
            comp_age = max(0, datetime.now(timezone.utc).year - int(comp["sale_year"]))
            comp_dep = 1.0
            for age_year in range(comp_age):
                if age_year < 1: step = min(0.22, annual * 1.45)
                elif age_year < 4: step = annual
                elif age_year < 8: step = annual * 0.78
                elif age_year < 15: step = annual * 0.50
                else: step = annual * 0.22
                comp_dep *= (1-step)
            comp_dep = max(params["floor"], comp_dep)
            target_dep = max(params["floor"], depreciation_factor)
            comp_expected = max(0, comp_age) * params["expected_km"]
            comp_mileage_delta = 0.0 if comp_expected < 1000 else max(-0.16, min(0.12, (comp_expected - float(comp["mileage_km"])) / max(comp_expected, 1) * 0.11))
            target_mileage_delta = mileage_delta
            comparable_usd.append(comp_usd * (target_dep / max(comp_dep, 0.01)) * ((1 + target_mileage_delta) / max(0.5, 1 + comp_mileage_delta)))
        comparable_count = len(comparable_usd)
        comparable_median = median(comparable_usd) if comparable_usd else None
        if comparable_count >= 10:
            comparable_blend = min(0.80, 0.65 + 0.01 * (comparable_count - 10))
        elif comparable_count >= 3:
            comparable_blend = 0.20
        else:
            comparable_blend = 0.0
        comparable_mad_pct = (
            median([abs(value - comparable_median) for value in comparable_usd]) / comparable_median
            if comparable_median else None
        )
        comparable_adjustment = 0.0
        if comparable_median is not None and comparable_blend:
            comparable_adjustment = (comparable_median - algorithmic_market_value) * comparable_blend
            subtotal = algorithmic_market_value + comparable_adjustment

        condition_adjustments = []
        cosmetic_pct = {"none":0,"light":-0.008,"moderate":-0.025,"heavy":-0.055}
        scratch_adj = subtotal * cosmetic_pct[payload.get("scratches", "none")]
        dent_adj = subtotal * {"none":0,"light":-0.008,"moderate":-0.02,"heavy":-0.045}[payload.get("dents", "none")]
        rust_adj = subtotal * {"none":0,"surface":-0.025,"structural":-0.13}[payload.get("rust", "none")]
        panels_repainted = 0 if payload.get("full_repaint") else min(5, payload.get("repainted_panels", 0))
        paint_adj = subtotal * (-(0.008 * panels_repainted) - (0.035 if payload.get("full_repaint") else 0))
        condition_adjustments.extend([
            {"label":"Rayures", "amount_usd":_round(scratch_adj)},
            {"label":"Bosses", "amount_usd":_round(dent_adj)},
            {"label":"Corrosion", "amount_usd":_round(rust_adj)},
            {"label":"Peinture / panneaux repeints", "amount_usd":_round(paint_adj)},
        ])

        accident_pct = {"none":0.0,"minor":0.035,"moderate":0.10,"severe":0.23}[payload.get("accident_severity", "none")]
        if not payload.get("accident", False):
            accident_pct = 0.0
        if payload.get("structural_damage"):
            accident_pct += 0.16
        if payload.get("airbags_deployed"):
            accident_pct += 0.08
        if payload.get("repaired") and not payload.get("structural_damage") and not payload.get("airbags_deployed"):
            # Properly repaired non-structural damage retains a history discount, but
            # should be penalized less than an unresolved defect of the same severity.
            accident_pct *= 0.65
        accident_adj = -subtotal * min(0.55, accident_pct)
        condition_adjustments.append({"label":"Historique d'accident / structure", "amount_usd":_round(accident_adj)})

        interior_adj = subtotal * {"excellent":0.015,"good":0,"average":-0.025,"poor":-0.07}[payload.get("interior_condition", "good")]
        maintenance_adj = subtotal * {"complete":0.025,"partial":0,"unknown":-0.025}[payload.get("maintenance_history", "partial")]
        owner_adj = subtotal * max(-0.035, min(0.01, (2 - int(payload.get("owners_count", 2))) * 0.008))
        import_adj = subtotal * {"local":0.0,"imported":-0.012,"unknown":-0.004}[payload.get("import_status", "unknown")]
        condition_adjustments.extend([
            {"label":"Habitacle", "amount_usd":_round(interior_adj)},
            {"label":"Historique d'entretien", "amount_usd":_round(maintenance_adj)},
            {"label":"Nombre de propriétaires", "amount_usd":_round(owner_adj)},
            {"label":"Statut d'importation", "amount_usd":_round(import_adj)},
        ])

        repair_factor = params["repair_factor"] * (float(repair_factor_row["factor"]) if country_repair_factor_verified else 1.0)
        repair_items = []
        raw_repairs = []
        seen_issues = set()
        for issue in payload.get("mechanical_issues", []):
            if issue in seen_issues:
                continue
            seen_issues.add(issue)
            cost = REPAIR_COSTS_USD.get(issue, REPAIR_COSTS_USD["unknown"]) * repair_factor
            raw_repairs.append({"code":issue,"label":ISSUE_LABELS.get(issue, issue),"raw_cost_usd":cost})
        raw_total = sum(item["raw_cost_usd"] for item in raw_repairs)
        repairs_usd = min(raw_total, subtotal * 0.35)
        repair_scale = (repairs_usd / raw_total) if raw_total > 0 else 1.0
        for item in raw_repairs:
            repair_items.append({"code":item["code"],"label":item["label"],"estimated_cost_usd":_round(item["raw_cost_usd"] * repair_scale)})
        if repair_items:
            condition_adjustments.append({"label":"Défauts mécaniques déclarés (coût estimé)", "amount_usd":_round(-repairs_usd)})
        else:
            condition_adjustments.append({"label":"Défauts mécaniques déclarés", "amount_usd":0.0})

        condition_sum = sum(x["amount_usd"] for x in condition_adjustments)
        fair_usd = max(300, subtotal + condition_sum)
        # Rare/collector models do not automatically appreciate; market evidence is needed.
        if age >= 25 and cls in {"sports","exotic","collector_exotic","ultra_luxury"}:
            fair_usd *= 1.04
        fair_usd = _round(fair_usd)

        # The range reflects evidence availability, not a statistically validated prediction interval.
        if comparable_count >= 10:
            band_pct = max(0.10, min(0.28, (1.4826 * (comparable_mad_pct or 0.0)) + 0.08))
        elif comparable_count >= 3:
            band_pct = 0.24
        else:
            band_pct = 0.35
        if payload.get("accident") or payload.get("structural_damage"):
            band_pct += 0.04
        if payload.get("maintenance_history") == "unknown":
            band_pct += 0.03
        band_pct = min(0.40, band_pct)
        low_usd = _round(fair_usd * (1 - band_pct))
        high_usd = _round(fair_usd * (1 + band_pct))

        # Confidence is a data-completeness indicator, not statistical proof of accuracy.
        # A data-completeness score, deliberately not marketed as an accuracy probability.
        confidence = 25
        confidence += 10 if vehicle.get("source") not in {"seed_reference", "seed"} else 0
        confidence += 8 if payload.get("maintenance_history") == "complete" else 0
        confidence += 6 if payload.get("mileage", None) is not None else 0
        confidence += 5 if len(payload.get("photos", [])) >= 3 else 0
        confidence += 5 if fx_current else 0
        confidence += 5 if market_factor_verified else 0
        confidence += min(30, comparable_count * 6)
        confidence = min(90, confidence)

        local = None
        local_low = None
        local_high = None
        if rate is not None:
            local = _round(fair_usd * rate)
            local_low = _round(low_usd * rate)
            local_high = _round(high_usd * rate)
        warnings = ["Cette sortie est indicative tant qu'un backtest indépendant et des ventes comparables locales suffisantes n'ont pas validé le modèle."]
        if comparable_count < 3:
            warnings.append("Moins de trois ventes locales récentes, vérifiées et convertibles sont disponibles pour cette version : aucune cotation de marché n'est possible.")
        elif comparable_count < 10:
            warnings.append(f"Seulement {comparable_count} comparables sont disponibles. Dix ventes comparables minimum sont exigées pour qualifier le prix d'étayé.")
        else:
            warnings.append(f"L'estimation intègre {comparable_count} ventes comparables locales récentes et vérifiées, avec une pondération de {round(comparable_blend*100)} %.")
        if not market_factor_verified:
            warnings.append("Aucun coefficient de marché national récent et vérifié n'est configuré ; aucun ajustement pays arbitraire n'est appliqué.")
        if not country_repair_factor_verified:
            warnings.append("Les coûts de réparation sont des ordres de grandeur génériques : aucun coefficient local de pièces et main-d'œuvre vérifié n'est configuré.")
        if vehicle.get("source") in {"seed_reference", "seed"}:
            warnings.append("Fiche véhicule issue du catalogue de démonstration. Remplacer/valider le prix de référence avant usage professionnel.")
        if not rate_row:
            warnings.append(f"Aucun taux de change configuré pour {currency}. Valeur locale non calculée.")
        elif not fx_current:
            warnings.append(f"Taux {currency} non exploitable pour une conversion actuelle (statut {fx_status}, référence {fx_as_of or 'non datée'}). Importez un taux vérifié des 7 derniers jours.")
        if payload.get("structural_damage") or payload.get("airbags_deployed"):
            warnings.append("Un contrôle physique par un professionnel est fortement recommandé : une inspection par déclaration ne remplace pas un diagnostic structurel.")
        if payload.get("options"):
            warnings.append("Les options déclarées sont conservées dans le dossier, mais leur valeur résiduelle n'est pas encore calculée automatiquement faute de barème par marché.")
        if len(payload.get("photos", [])):
            warnings.append("Les photos sont des pièces jointes déclaratives ; aucune détection automatique de dommage n'est exécutée dans cette version.")

        return {
            "engine_version":"FV-0.3.1",
            "created_at":datetime.now(timezone.utc).isoformat(),
            "vehicle":{"id":vehicle["id"],"make":vehicle["make"],"model":vehicle["model"],"generation":vehicle.get("generation"),"trim":vehicle.get("trim"),"year":year,"engine":vehicle.get("engine"),"fuel":payload.get("fuel") or vehicle.get("fuel"),"transmission":payload.get("transmission") or vehicle.get("transmission"),"body":vehicle.get("body"),"mileage_km":round(mileage_km)},
            "location":{"country_code":payload["country_code"],"country":country["name"],"currency_code":currency,"currency_symbol":country["currency_symbol"] if currency == country["currency"] else currency},
            "pricing":{"fair_price_usd":fair_usd,"low_usd":low_usd,"high_usd":high_usd,"fair_price_local":local,"low_local":local_low,"high_local":local_high,"currency_code":currency,"fx_units_per_usd":rate,"fx_status":fx_status,"fx_as_of":fx_as_of,"fx_source":rate_row["source"] if rate_row else None,"fx_current_verified":fx_current,"band_percent":round(band_pct*100,1),"market_status":"MARKET_SUPPORTED" if comparable_count >= 10 else "LIMITED_EVIDENCE" if comparable_count >= 3 else "INDICATIVE_ONLY","market_supported":comparable_count >= 10,"price_label":"Valeur étayée par comparables" if comparable_count >= 10 else "Prix indicatif — données de marché insuffisantes"},
            "breakdown":{"reference_msrp_usd":_round(msrp),"age_years":age,"depreciation_factor":round(depreciation_factor,4),"age_value_usd":_round(age_value),"mileage_adjustment_usd":_round(age_value*mileage_delta),"market_factor":market_factor,"market_factor_verified":market_factor_verified,"market_factor_as_of":market_factor_row["as_of"] if market_factor_verified else None,"market_adjustment_usd":_round(market_value),"algorithmic_market_value_usd":_round(algorithmic_market_value),"comparable_adjustment_usd":_round(comparable_adjustment),"comparable_count":comparable_count,"comparable_median_usd":_round(comparable_median) if comparable_median is not None else None,"comparable_mad_pct":round(comparable_mad_pct,4) if comparable_mad_pct is not None else None,"comparable_blend":round(comparable_blend,3),"adjustments":condition_adjustments,"estimated_repairs_usd":_round(repairs_usd),"estimated_repairs_local":_round(repairs_usd*rate) if rate is not None else None,"repair_cost_factor":float(repair_factor_row["factor"]) if country_repair_factor_verified else None,"repair_cost_factor_verified":country_repair_factor_verified,"repair_items":[{**item,"estimated_cost_local":_round(item["estimated_cost_usd"]*rate) if rate is not None else None} for item in repair_items]},
            "confidence":{"score":confidence,"label":"Données limitées" if confidence < 50 else "Données partielles" if confidence < 70 else "Données mieux documentées","meaning":"Score de complétude des données, jamais une probabilité de précision."},
            "warnings":warnings,
            "photos":payload.get("photos",[]),
            "market_evidence":{"status":"MARKET_SUPPORTED" if comparable_count >= 10 else "LIMITED_EVIDENCE" if comparable_count >= 3 else "INDICATIVE_ONLY","eligible_comparables":comparable_count,"minimum_for_market_supported":10,"country_factor_verified":market_factor_verified,"fx_current_verified":fx_current,"backtest_required":True},
            "methodology":{"basis":"Référence de catalogue + dépréciation indicative par segment + kilométrage + ajustements d'état déclarés + comparables locaux récents si disponibles.","limitations":["Une référence MSRP n'est pas un prix de transaction d'occasion.","Un marché n'est pas considéré comme étayé sans au moins cinq ventes comparables locales, récentes, vérifiées et convertibles.","Le score indique la complétude des données et non l'exactitude prédictive.","Un backtest hors échantillon sur des transactions réelles reste obligatoire avant toute mise en production commerciale.","Les coûts de réparation sont des ordres de grandeur non calibrés par atelier, région et disponibilité des pièces.","Les options, modifications et équipements ne sont pas encore valorisés individuellement."]}
        }
    finally:
        if own_conn:
            context.__exit__(None, None, None)
