"""Netto — gazetki publikowane przez platformę Tjek (osadzone na
https://www.netto.pl/gazetka-netto/). Publiczne API zwraca katalogi i oferty
w formacie JSON: heading, description, pricing.price, run_from, run_till,
catalog_page. Dealer Netto Polska: acc54D.

Zweryfikowano 30.11.2026 (katalog „Netto Gazetka T49A Food 2026”, 273 oferty,
m.in. „1+1 GRATIS” Antyperspirant Nivea, „3+1 GRATIS” Mus BoboVita).
Opis zawiera zwykle „Cena regularna: X za 1 szt.” oraz — czasem — krótszy
termin „Promocja obowiązuje od … do …”, który ma pierwszeństwo.
"""
from __future__ import annotations

import re

from .base import Adapter, AdapterResult, RawOffer
from ..normalize import (clean_text, guess_category, iso_to_warsaw_date,
                         parse_discount, parse_pl_range, parse_promo, parse_second_for, to_grosz)

API = "https://squid-api.tjek.com/v2"
DEALER = "acc54D"
VIEWER = "https://www.netto.pl/gazetka-netto/"


def offer_to_raw(o: dict, catalog: dict) -> RawOffer | None:
    heading = clean_text(o.get("heading"))
    desc = clean_text(o.get("description"))
    evidence = f"{heading} | {desc}"
    promo = parse_promo(desc) or parse_promo(heading) or parse_second_for(desc) or parse_second_for(heading)
    pr = o.get("pricing") or {}
    pieces = ((o.get("quantity") or {}).get("pieces") or {})
    if not promo:
        if pieces.get("min"):  # cena przy zakupie wielu sztuk — to nie rabat na produkt
            return None
        promo = parse_discount(f"{heading} {desc}", to_grosz(pr.get("price")), to_grosz(pr.get("pre_price")))
        if not promo:
            return None
    vf = iso_to_warsaw_date(o.get("run_from") or catalog.get("run_from"))
    vt = iso_to_warsaw_date(o.get("run_till") or catalog.get("run_till"))
    yr = vt.year if vt else (vf.year if vf else None)
    if yr:
        f2, t2 = parse_pl_range(re.sub(r"(?i).*?promocja obowiązuje", "", desc) if "obowiązuje" in desc.lower() else "", yr)
        if t2:
            vf, vt = (f2 or vf), t2
    reg = None
    if promo.discount_pct is not None:
        reg = to_grosz(pr.get("pre_price"))
    m = None if promo.discount_pct is not None else re.search(r"cena regularna\s*:?\s*([\d\s]+,\d{2})\s*(?:zł)?\s*za\s*1\s*szt", desc, re.I)
    if m:
        reg = to_grosz(m.group(1))
    elif promo.discount_pct is None:
        price = (o.get("pricing") or {}).get("price")
        pieces = ((o.get("quantity") or {}).get("pieces") or {})
        # cena za 1 szt. tylko gdy źródło nie wskazuje zakupu wielu sztuk
        if price is not None and not pieces.get("min") and re.search(r"za\s*1\s*szt|/\s*1\s*szt", desc, re.I):
            reg = to_grosz(price)
    size = None
    sm = re.search(r"\b(\d+(?:[.,]\d+)?\s?(?:ml|l|g|kg|szt\.?)(?:\b|$))", desc)
    if sm:
        size = sm.group(1)
    page = o.get("catalog_page")
    return RawOffer(
        store="Netto",
        product_name_pl=heading,
        pack_size=size,
        category=guess_category(heading),
        promo=promo,
        valid_from=vf,
        valid_to=vt,
        source_url=VIEWER,
        evidence_text=evidence,
        source_type="official_structured",
        confidence=0.95 if reg else 0.85,
        regular_unit_grosz=reg,
        bundle_grosz=to_grosz(pr.get("price")) if promo.discount_pct is not None else None,
        leaflet_id=f"netto-{catalog.get('id')}",
        page_number=int(page) if isinstance(page, int) else None,
        image_url=((o.get("images") or {}).get("view")),
        region="PL (gazetka ogólnopolska)",
    )


class NettoAdapter(Adapter):
    store_id = "netto"
    store_name = "Netto"

    def _offers(self, catalog_id: str) -> list[dict]:
        out: list[dict] = []
        for offset in range(0, 2000, 100):
            batch = self.session.get(f"{API}/offers?catalog_id={catalog_id}&limit=100&offset={offset}").json()
            out += batch
            if len(batch) < 100:
                break
        return out

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name)
        catalogs = self.session.get(f"{API}/catalogs?dealer_id={self.config.get('dealer_id', DEALER)}&limit=50").json()
        for c in catalogs:
            offers = self._offers(c["id"])
            res.leaflets.append({"id": c["id"], "label": c.get("label"), "run_from": c.get("run_from"),
                                 "run_till": c.get("run_till"), "offers": len(offers)})
            for o in offers:
                raw = offer_to_raw(o, c)
                if raw:
                    res.offers.append(raw)
        if not catalogs:
            res.status = "error"
            res.error_summary = "API nie zwróciło żadnej gazetki."
        return res
