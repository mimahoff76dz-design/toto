import json
from pathlib import Path
import pycountry
from babel.numbers import get_territory_currencies, get_currency_symbol, get_currency_name
from babel import Locale
from app.config import DATA_DIR

COUNTRIES_FILE = DATA_DIR / "countries.json"

def build_countries():
    if COUNTRIES_FILE.exists():
        return json.loads(COUNTRIES_FILE.read_text(encoding="utf-8"))
    result = []
    for country in pycountry.countries:
        code = getattr(country, "alpha_2", None)
        if not code:
            continue
        currency_list = get_territory_currencies(code, tender=True, non_tender=False)
        currency = currency_list[-1] if currency_list else "USD"
        try:
            name = country.name
            name_fr = Locale("fr").territories.get(code, name)
        except Exception:
            name_fr = getattr(country, "name", code)
        try:
            symbol = get_currency_symbol(currency, locale="fr")
            currency_name = get_currency_name(currency, locale="fr")
        except Exception:
            symbol, currency_name = currency, currency
        result.append({"code":code,"name":name_fr,"name_en":country.name,"currency":currency,"currency_symbol":symbol,"currency_name":currency_name})
    result.sort(key=lambda x: x["name"])
    COUNTRIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    COUNTRIES_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result

COUNTRIES = build_countries()
COUNTRY_BY_CODE = {c["code"]: c for c in COUNTRIES}
