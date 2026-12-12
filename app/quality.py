"""Operational data-readiness checks and honest time-ordered comparable backtest."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone, timedelta, date
from statistics import median


def _is_fresh(as_of: str | None, days: int = 7) -> bool:
    if not as_of:
        return False
    try:
        parsed = date.fromisoformat(str(as_of)[:10])
    except (TypeError, ValueError):
        return False
    age = (datetime.now(timezone.utc).date() - parsed).days
    return 0 <= age <= days


def _backtest(rows: list[dict]) -> dict:
    """Time-ordered holdout: each test sale may only use earlier same-variant sales."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        key = (row["vehicle_id"], row["country_code"], row["currency_code"], row["sale_year"])
        groups[key].append(row)

    errors = []
    for group in groups.values():
        group.sort(key=lambda item: item["sold_at"])
        for idx, target in enumerate(group):
            history = [item for item in group[:idx] if item["sold_at"] < target["sold_at"]]
            if len(history) < 3:
                continue
            # Use up to the five most recent earlier sales, then normalize modestly for mileage.
            peers = history[-5:]
            base_price = median([float(peer["price"]) for peer in peers])
            base_km = median([float(peer["mileage_km"]) for peer in peers])
            km_delta = (base_km - float(target["mileage_km"])) / max(1.0, base_km)
            predicted = base_price * (1 + max(-0.12, min(0.12, km_delta * 0.08)))
            actual = float(target["price"])
            if actual > 0:
                errors.append(abs(predicted - actual) / actual * 100)

    if not errors:
        return {"status": "INSUFFICIENT_DATA", "test_sales": 0, "mape_pct": None, "median_absolute_error_pct": None, "p90_absolute_error_pct": None}
    ordered = sorted(errors)
    p90_index = min(len(ordered) - 1, int(0.90 * (len(ordered) - 1)))
    return {
        "status": "PRELIMINARY" if len(errors) < 100 else "MEASURABLE",
        "scope": "COMPARABLE_MEDIAN_BASELINE_ONLY",
        "test_sales": len(errors),
        "mape_pct": round(sum(errors) / len(errors), 2),
        "median_absolute_error_pct": round(median(errors), 2),
        "p90_absolute_error_pct": round(ordered[p90_index], 2),
        "note": "Backtest temporel limité à une médiane de ventes comparables antérieures et à un ajustement kilométrique simple. Il ne valide pas la dépréciation complète, les accidents, les réparations, les options, les taxes, ni la représentativité de l'échantillon."
    }


def build_quality_report(conn, country_count: int, admin_key_configured: bool) -> dict:
    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=365)).isoformat()
    vehicle_count = conn.execute("SELECT COUNT(*) n FROM vehicles WHERE active=1").fetchone()["n"]
    brand_count = conn.execute("SELECT COUNT(DISTINCT make) n FROM vehicles WHERE active=1").fetchone()["n"]
    photo_count = conn.execute("SELECT COUNT(*) n FROM vehicle_photos").fetchone()["n"]
    photo_vehicle_count = conn.execute("SELECT COUNT(DISTINCT vehicle_id) n FROM vehicle_photos").fetchone()["n"]
    fx_rows = [dict(r) for r in conn.execute("SELECT currency_code,as_of,status FROM fx_rates").fetchall()]
    fresh_fx = [r for r in fx_rows if r["status"] == "VERIFIED" and _is_fresh(r["as_of"], 7)]
    comp_rows_raw = conn.execute("""SELECT mc.vehicle_id,mc.country_code,mc.sale_year,mc.mileage_km,
            mc.price,mc.currency_code,mc.sold_at,fx.units_per_usd,fx.status fx_status,fx.as_of fx_as_of
        FROM market_comparables mc LEFT JOIN fx_rates fx ON fx.currency_code=mc.currency_code
        WHERE mc.verified=1 AND mc.sold_at>=? ORDER BY mc.sold_at""", (cutoff,)).fetchall()
    comp_rows = []
    for row in comp_rows_raw:
        d = dict(row)
        if not d["units_per_usd"] or d["fx_status"] != "VERIFIED" or not _is_fresh(d["fx_as_of"], 7):
            continue
        try:
            if date.fromisoformat(str(d["sold_at"])[:10]) > today:
                continue
        except (TypeError, ValueError):
            continue
        comp_rows.append(d)
    group_counts: dict[tuple, int] = defaultdict(int)
    for row in comp_rows:
        group_counts[(row["vehicle_id"], row["country_code"], row["currency_code"], row["sale_year"])] += 1
    eligible_keys = [key for key, n in group_counts.items() if n >= 10]
    eligible_groups = len(eligible_keys)
    supported_countries = len({key[1] for key in eligible_keys})
    photo_coverage_pct = round((photo_vehicle_count / vehicle_count) * 100, 1) if vehicle_count else 0.0
    backtest = _backtest(comp_rows)

    blockers = []
    if vehicle_count < 1000:
        blockers.append(f"Catalogue non mondial : {vehicle_count} fiches seulement dans la base actuelle.")
    if len(fresh_fx) == 0:
        blockers.append("Aucun taux de change récent et explicitement vérifié n'est configuré.")
    if len(fresh_fx) < 20:
        blockers.append(f"Couverture FX très incomplète : {len(fresh_fx)} devises récentes et vérifiées.")
    if len(comp_rows) < 250:
        blockers.append(f"Données de transactions insuffisantes : {len(comp_rows)} ventes comparables utilisables ; objectif minimal 250.")
    if eligible_groups < 25:
        blockers.append(f"Couverture trop faible des versions par marché : {eligible_groups} groupes modèle/pays disposent d'au moins dix ventes vérifiées ; objectif 25.")
    if supported_countries < 25:
        blockers.append(f"Couverture géographique insuffisante : {supported_countries} pays seulement possèdent au moins une version étayée ; objectif 25 pays.")
    if backtest["test_sales"] < 100:
        blockers.append("Backtest temporel insuffisant : au moins 100 ventes test hors période d'entraînement sont requises.")
    elif backtest["mape_pct"] is None or backtest["mape_pct"] > 15:
        blockers.append("Erreur du backtest supérieure au seuil provisoire de 15 % ou non mesurable : recalibrage nécessaire.")
    if photo_coverage_pct < 80:
        blockers.append(f"Couverture photo des fiches insuffisante : {photo_coverage_pct} % des véhicules ont une galerie ; objectif 80 %.")
    if not admin_key_configured:
        blockers.append("Clé administrateur forte non configurée.")

    return {
        "ready_for_public_launch": len(blockers) == 0,
        "status": "READY_FOR_REVIEW" if not blockers else "BLOCKED",
        "coverage": {
            "countries_in_registry": country_count,
            "vehicles": vehicle_count,
            "brands": brand_count,
            "vehicles_with_photos": photo_vehicle_count,
            "vehicle_photos": photo_count,
            "fx_currencies_total": len(fx_rows),
            "fx_currencies_fresh_verified": len(fresh_fx),
            "recent_verified_comparables_usable": len(comp_rows),
            "variant_market_groups_with_10plus_comparables": eligible_groups,
            "countries_with_supported_prices": supported_countries,
            "photo_coverage_pct": photo_coverage_pct,
        },
        "backtest": backtest,
        "blockers": blockers,
        "policy": {
            "min_comparables_for_market_evidence": 10,
            "min_supported_countries": 25,
            "min_supported_model_country_groups": 25,
            "fx_max_age_days": 7,
            "market_factor_max_age_days": 90,
            "backtest_min_test_sales": 100,
            "provisional_mape_threshold_pct": 15,
        },
        "disclaimer": "Cette vérification mesure la préparation des données et les contrôles techniques. Elle ne certifie pas à elle seule la précision d'une estimation dans chaque pays."
    }
