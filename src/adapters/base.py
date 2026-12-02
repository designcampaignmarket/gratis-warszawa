"""Wspólny interfejs adapterów sieci."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from ..http_client import PoliteSession
from ..normalize import (Promo, compute_pricing, detect_conditions, clean_text,
                         stable_id, TZ)


@dataclass
class RawOffer:
    """Surowy rekord z adaptera, zanim trafi do walidacji."""
    store: str
    product_name_pl: str
    promo: Promo
    valid_from: date | None
    valid_to: date | None
    source_url: str
    evidence_text: str
    source_type: str                       # official_structured / official_pdf / official_ocr
    confidence: float
    pack_size: str | None = None
    category: str | None = None
    regular_unit_grosz: int | None = None
    bundle_grosz: int | None = None
    leaflet_id: str | None = None
    page_number: int | None = None
    image_url: str | None = None
    region: str = "PL"
    extra_conditions: str = ""             # dodatkowy tekst do wykrycia karty/kuponu/limitu
    loyalty_required: bool | None = None   # nadpisuje wykrywanie, jeśli źródło mówi wprost


@dataclass
class AdapterResult:
    store: str
    offers: list[RawOffer] = field(default_factory=list)
    review: list[dict] = field(default_factory=list)   # do ręcznej weryfikacji
    leaflets: list[dict] = field(default_factory=list)
    status: str = "ok"
    error_summary: str | None = None
    checked_at: str = field(default_factory=lambda: datetime.now(TZ).isoformat(timespec="seconds"))


class Adapter:
    store_id: str = ""
    store_name: str = ""

    def __init__(self, config: dict, session: PoliteSession | None = None, cache_dir: str | None = None):
        self.config = config
        self.session = session or PoliteSession(min_interval=float(config.get("min_interval_s", 1.0)))
        self.cache_dir = cache_dir

    def fetch(self) -> AdapterResult:  # pragma: no cover - interfejs
        raise NotImplementedError


def to_record(raw: RawOffer, now_iso: str, allow_images: bool = False) -> dict:
    """RawOffer -> rekord zgodny ze schematem offers.json."""
    cond = detect_conditions(" ".join([raw.evidence_text, raw.extra_conditions]))
    if raw.loyalty_required is not None:
        cond["loyalty_required"] = raw.loyalty_required
    pricing = compute_pricing(raw.promo, raw.regular_unit_grosz, raw.bundle_grosz)

    parts = []
    if cond["loyalty_required"]:
        parts.append("Wymagana karta lub aplikacja lojalnościowa")
    if cond["coupon_required"]:
        parts.append("Wymagany kupon")
    if cond["purchase_limit"]:
        parts.append(f"Limit: {cond['purchase_limit']}")
    if cond["mix_allowed"]:
        parts.append("Można łączyć różne rodzaje")
    if cond["cheapest_free"]:
        parts.append("Gratis najtańszy produkt")
    conditions_pl = "; ".join(parts) if parts else None

    vf = raw.valid_from.isoformat() if raw.valid_from else None
    vt = raw.valid_to.isoformat() if raw.valid_to else None
    name = clean_text(raw.product_name_pl)
    pack = clean_text(raw.pack_size) or None
    oid = stable_id(raw.store, name, pack, raw.promo.label, vf, vt, conditions_pl)

    # Przy gratisie najtańszego lub mieszaniu rodzajów nie obiecujemy stałej ceny.
    fixed_price_ok = not cond["cheapest_free"]
    return {
        "id": oid,
        "store": raw.store,
        "product_name_pl": name,
        "category": raw.category,
        "pack_size": pack,
        "region": raw.region,
        "promo_label": raw.promo.label,
        "promo_kind": raw.promo.kind,
        "discount_pct": raw.promo.discount_pct,
        "promo_type": raw.promo.type_code,
        "is_equal_promo": raw.promo.is_equal,
        "paid_qty": raw.promo.paid_qty,
        "free_qty": raw.promo.free_qty,
        "regular_unit_price_grosz": pricing.regular_unit_price_grosz,
        "bundle_price_grosz": pricing.bundle_price_grosz if fixed_price_ok else None,
        "effective_unit_price_grosz": pricing.effective_unit_price_grosz if fixed_price_ok else None,
        "savings_grosz": pricing.savings_grosz if fixed_price_ok else None,
        "currency": "PLN",
        "valid_from": vf,
        "valid_to": vt,
        "loyalty_required": cond["loyalty_required"],
        "coupon_required": cond["coupon_required"],
        "purchase_limit": cond["purchase_limit"],
        "conditions_pl": conditions_pl,
        "conditions_ru": None,
        "source_url": raw.source_url,
        "source_type": raw.source_type,
        "leaflet_id": raw.leaflet_id,
        "page_number": raw.page_number,
        "evidence_text": clean_text(raw.evidence_text)[:300],
        "image_url": raw.image_url if allow_images else None,
        "confidence": round(float(raw.confidence), 2),
        "verification_status": "confirmed_source" if raw.source_type == "official_structured" else "auto_extracted",
        "last_seen_at": now_iso,
    }
