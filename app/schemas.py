from typing import Optional, List, Literal
from pydantic import BaseModel, Field, ConfigDict, field_validator
import pycountry

ISO_CURRENCY_CODES = {item.alpha_3 for item in pycountry.currencies}

class ValuationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vehicle_id: str
    country_code: str = Field(min_length=2, max_length=2)
    year: int = Field(ge=1900, le=2100)
    mileage: float = Field(ge=0, le=2_000_000)
    mileage_unit: Literal["km", "mi"] = "km"
    fuel: Optional[str] = None
    transmission: Optional[str] = None
    currency_code: Optional[str] = None
    accident: bool = False
    accident_severity: Literal["none", "minor", "moderate", "severe"] = "none"
    structural_damage: bool = False
    airbags_deployed: bool = False
    repaired: bool = False
    repainted_panels: int = Field(default=0, ge=0, le=20)
    full_repaint: bool = False
    scratches: Literal["none", "light", "moderate", "heavy"] = "none"
    dents: Literal["none", "light", "moderate", "heavy"] = "none"
    rust: Literal["none", "surface", "structural"] = "none"
    mechanical_issues: List[str] = Field(default_factory=list, max_length=20)
    interior_condition: Literal["excellent", "good", "average", "poor"] = "good"
    maintenance_history: Literal["complete", "partial", "unknown"] = "partial"
    owners_count: int = Field(default=2, ge=1, le=50)
    import_status: Literal["local", "imported", "unknown"] = "unknown"
    options: List[str] = Field(default_factory=list, max_length=30)
    photos: List[str] = Field(default_factory=list, max_length=10)
    notes: Optional[str] = Field(default=None, max_length=1000)

class FxRateUpdate(BaseModel):
    currency_code: str = Field(min_length=3, max_length=3)
    units_per_usd: float = Field(gt=0, le=10_000_000)
    as_of: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = Field(min_length=3, max_length=250)
    status: Literal["VERIFIED", "INDICATIVE", "DEMO"] = "VERIFIED"

class VehicleCreate(BaseModel):
    id: str = Field(min_length=3, max_length=100)
    make: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=100)
    generation: Optional[str] = None
    trim: Optional[str] = None
    year_start: int = Field(ge=1900, le=2100)
    year_end: int = Field(ge=1900, le=2100)
    engine: Optional[str] = None
    fuel: Optional[str] = None
    transmission: Optional[str] = None
    body: Optional[str] = None
    msrp_usd: float = Field(gt=100, le=20_000_000)
    vehicle_class: str = "mainstream"
    image_path: str = Field(default="/static/car-placeholder.svg", min_length=1, max_length=300)
    source: str = Field(default="admin", min_length=3, max_length=250)

    @field_validator("image_path")
    @classmethod
    def local_image_only(cls, value: str) -> str:
        if not value.startswith("/static/") or value.startswith("//") or ".." in value.split("/"):
            raise ValueError("La photo doit être hébergée localement sous /static/.")
        return value


class ComparableCreate(BaseModel):
    id: Optional[str] = Field(default=None, min_length=3, max_length=100)
    vehicle_id: str = Field(min_length=3, max_length=100)
    country_code: str = Field(min_length=2, max_length=2)
    sale_year: int = Field(ge=1900, le=2100)
    mileage_km: float = Field(ge=0, le=2_000_000)
    price: float = Field(gt=0, le=100_000_000)
    currency_code: str = Field(min_length=3, max_length=3)
    sold_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = Field(min_length=3, max_length=250)
    verified: bool = False

    @field_validator("currency_code")
    @classmethod
    def valid_currency(cls, value: str) -> str:
        code = value.upper()
        if code not in ISO_CURRENCY_CODES:
            raise ValueError("Code devise ISO 4217 inconnu.")
        return code


class MarketFactorUpdate(BaseModel):
    country_code: str = Field(min_length=2, max_length=2)
    factor: float = Field(ge=0.5, le=2.0)
    as_of: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = Field(min_length=5, max_length=250)
    status: Literal["VERIFIED", "INDICATIVE"] = "INDICATIVE"
