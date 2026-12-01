"""Kaufland — oficjalna strona ofert. Strona zawiera dane ofert jako obiekty
JSON osadzone w HTML (pola offerId, dateFrom, dateTo, title, detailTitle,
detailDescription, price, formattedOldPrice, loyaltyFormattedPrice…).

Zweryfikowano 30.11.2026 na https://sklep.kaufland.pl/oferta/przeglad.html
?kloffer-week=current (≈1300 ofert, m.in. „Kup 1+1 gratis” Danone Actimel).
Cena w Kauflandzie przy promocji wielosztukowej jest ceną ZESTAWU
(np. Desperados „Kup 2+1 gratis”: 11,98 zł, przed obniżką 17,97 zł = 3×5,99).
"""
from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal

from .base import Adapter, AdapterResult, RawOffer
from ..normalize import (clean_text, guess_category, iso_to_warsaw_date,
                         parse_discount, parse_promo, parse_second_for, to_grosz)

BASE = "https://sklep.kaufland.pl/oferta/przeglad.html?kloffer-week={week}"


def extract_offer_objects(html: str) -> list[dict]:
    """Wyciąga obiekty {"offerId": ...} z HTML (skaner nawiasów świadomy stringów)."""
    out: dict[str, dict] = {}
    for m in re.finditer(r'\{\s*"offerId"\s*:\s*"', html):
        i = m.start()
        depth, j, in_str, esc = 0, i, False, False
        n = len(html)
        while j < n:
            c = html[j]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        try:
            obj = json.loads(html[i:j + 1])
        except (json.JSONDecodeError, ValueError):
            continue
        oid = obj.get("offerId")
        if oid and oid not in out:
            out[oid] = obj
    return list(out.values())


def offer_to_raw(obj: dict, source_url: str) -> RawOffer | None:
    texts = [obj.get("title"), obj.get("subtitle"), obj.get("detailTitle"), obj.get("detailDescription")]
    evidence = " | ".join(clean_text(t) for t in texts if t)
    promo = parse_promo(evidence) or parse_second_for(evidence)
    loyalty = bool(obj.get("loyaltyDiscount")) or "z kartą" in evidence.lower()
    price = to_grosz(obj.get("loyaltyFormattedPrice") if loyalty and obj.get("loyaltyFormattedPrice")
                     else obj.get("formattedPrice") or obj.get("price"))
    old = to_grosz(obj.get("loyaltyFormattedOldPrice") if loyalty and obj.get("loyaltyFormattedOldPrice")
                   else obj.get("formattedOldPrice"))
    discount = obj.get("loyaltyDiscount") if loyalty else obj.get("discount")
    if not promo:
        # rabat ≥ 50% na pojedynczy produkt (nie dotyczy ofert wielosztukowych / „bonusbuy”)
        if obj.get("bonusbuy"):
            return None
        promo = parse_discount(evidence, price, old, pct_hint=discount if discount else None)
        if not promo:
            return None

    regular = bundle = None
    n, m = promo.paid_qty, promo.free_qty
    expected_discount = 100 * m / (n + m)
    if promo.discount_pct is not None:
        regular, bundle = old, price
    elif promo.second_price_grosz is not None:
        pass  # „drugi za 1 zł”: nie zgadujemy, czy cena dotyczy sztuki czy pary
    elif price is not None and old is not None and discount is not None and abs(float(discount) - expected_discount) <= 3:
        # cena = cena zestawu N+M, cena przed obniżką = (N+M)×cena regularna
        regular = int((Decimal(old) / (n + m)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        bundle = price
    # w innym przypadku nie zgadujemy, czy cena dotyczy sztuki czy zestawu

    name = " ".join(x for x in [clean_text(obj.get("title")), clean_text(obj.get("subtitle"))] if x)
    return RawOffer(
        store="Kaufland",
        product_name_pl=name,
        pack_size=clean_text(obj.get("unit")) or None,
        category=guess_category(name, obj.get("detailDescription")),
        promo=promo,
        valid_from=iso_to_warsaw_date(obj.get("dateFrom")),
        valid_to=iso_to_warsaw_date(obj.get("dateTo")),
        source_url=source_url,
        evidence_text=evidence,
        source_type="official_structured",
        confidence=0.95 if regular is not None else 0.85,
        regular_unit_grosz=regular if regular is not None else None,
        bundle_grosz=bundle,
        leaflet_id=f"kaufland-{obj.get('dateFrom')}",
        image_url=(obj["listImage"] + "?wid=400") if str(obj.get("listImage", "")).startswith("https://") else None,
        region="PL (oferta ogólnopolska)",
        loyalty_required=loyalty or None,
    )


class KauflandAdapter(Adapter):
    store_id = "kaufland"
    store_name = "Kaufland"

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name)
        for week in self.config.get("weeks", ["current", "next"]):
            url = BASE.format(week=week)
            html = self.session.get(url).text
            objs = extract_offer_objects(html)
            res.leaflets.append({"id": f"kaufland-{week}", "url": url, "objects": len(objs)})
            for obj in objs:
                raw = offer_to_raw(obj, url)
                if raw:
                    res.offers.append(raw)
        if not any(l["objects"] for l in res.leaflets):
            res.status = "error"
            res.error_summary = "Strona nie zawiera obiektów ofert — możliwa zmiana struktury."
        return res
