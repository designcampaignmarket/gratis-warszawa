"""ALDI — oficjalna strona https://www.aldi.pl/oferty.html (HTML renderowany
po stronie serwera). Kafelki .product-tile w sekcjach, których id zawiera
termin, np. „pon--niedz--30-11-6-12-Tanio-i-swiezo-przez-caly-tydzien”.

Zweryfikowano 30.11.2026: m.in. „1+1 GRATIS” Mięso mielone z łopatki,
„3+1 GRATIS” Jogurt pitny Skyr. Cena na kafelku to cena regularna za
1 szt. (pole „CENA REGULARNA: … zł/szt.”). „3+1 AKCJA” bez słowa gratis
NIE jest traktowane jako darmowy produkt.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import Adapter, AdapterResult, RawOffer
from ..normalize import (clean_text, guess_category, parse_discount, parse_pl_range, parse_promo, parse_second_for, to_grosz,
                         today_warsaw)

URLS = ["https://www.aldi.pl/oferty.html"]


def _txt(el, sel):
    f = el.select_one(sel)
    return clean_text(f.get_text(" ")) if f else ""


def _brand(brand: str) -> str:
    """„TRADER JOE`S” -> „Trader Joe`s”; marki pisane normalnie zostają bez zmian."""
    if not brand or not brand.isupper():
        return brand
    return " ".join(w[:1] + w[1:].lower() for w in brand.split())


def section_dates(section_id: str, year: int) -> tuple[date | None, date | None]:
    """Termin z identyfikatora sekcji strony ALDI.

    - „pon--niedz--30-11-6-12-…”  -> 30.11–6.12 (dzień-miesiąc-dzień-miesiąc),
    - „pon--niedz--7-13-12-…”, „sob--niedz--12-13-12-…”, „nowosci-7-13-12-…” -> 7–13.12,
    - „Od-sr--9-12-…” (oferta od dnia, do wyczerpania zapasów) -> 9.12 do najbliższej niedzieli.
    """
    sid = section_id or ""
    m = re.search(r"(?<!\d)(\d{1,2})-(\d{1,2})-(\d{1,2})-(\d{1,2})(?!\d)", sid)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(4)) <= 12:
        return parse_pl_range(f"{m.group(1)}.{m.group(2)} - {m.group(3)}.{m.group(4)}", year)
    m = re.search(r"(?<!\d)(\d{1,2})-(\d{1,2})-(\d{1,2})(?!\d)", sid)
    if m and 1 <= int(m.group(3)) <= 12 and int(m.group(1)) <= int(m.group(2)):
        return parse_pl_range(f"{m.group(1)}.{m.group(3)} - {m.group(2)}.{m.group(3)}", year)
    m = re.match(r"^od-[a-ząćęłńóśźż]+--(\d{1,2})-(\d{1,2})(?!\d)", sid, re.I)
    if m and 1 <= int(m.group(2)) <= 12:
        start, _ = parse_pl_range(f"{m.group(1)}.{m.group(2)} - {m.group(1)}.{m.group(2)}", year)
        if start:
            return start, start + timedelta(days=6 - start.weekday())
    return None, None


def parse_offers_html(html: str, page_url: str, today: date | None = None) -> tuple[list[RawOffer], list[dict]]:
    today = today or today_warsaw()
    soup = BeautifulSoup(html, "html.parser")
    offers: list[RawOffer] = []
    review: list[dict] = []
    for tile in soup.select(".product-tile"):
        sec = tile
        while sec is not None and not (sec.get("id") and len(sec.get("id")) > 8):
            sec = sec.parent
        sec_id = sec.get("id") if sec is not None else ""
        brand = _txt(tile, ".product-tile__content__upper__brand-name")
        name = _txt(tile, ".product-tile__content__upper__product-name")
        promo_txt = _txt(tile, ".tag__promo")
        price = _txt(tile, ".tag__current")
        unit = _txt(tile, ".tag__marker--salesunit")
        add = _txt(tile, ".tag__marker--additional-info")
        evidence = " | ".join(x for x in [brand, name, promo_txt, price, unit, add] if x)
        cross = _txt(tile, ".tag__cross-price")
        promo = parse_promo(promo_txt) or parse_promo(add) or parse_second_for(promo_txt) or parse_second_for(add)
        disc_price = None
        if not promo:
            # rabat ≥ 50% na 1 szt.: cena bieżąca vs przekreślona / „CENA REGULARNA”
            m_old = re.search(r"CENA\s+REGULARNA\s*:?\s*([\d\s]+,\d{2})", add, re.I)
            old_g = to_grosz(cross) or (to_grosz(m_old.group(1)) if m_old else None)
            disc_price = to_grosz(price)
            promo = parse_discount(" ".join([promo_txt, add]), disc_price, old_g)
            if not promo:
                continue
        # rok: bieżący; jeśli sekcja dotyczy stycznia, a jest grudzień — następny
        year = today.year
        vf, vt = section_dates(sec_id, year)
        if vt and (today - vt).days > 60:  # np. grudzień -> sekcja ze styczniem
            vf, vt = (vf.replace(year=vf.year + 1) if vf else None), vt.replace(year=vt.year + 1)
        link = tile.select_one("a[href]")
        url = urljoin(page_url, link["href"]) if link else page_url
        if not url.startswith("https://"):
            url = page_url
        reg = None
        m = re.search(r"CENA\s+REGULARNA\s*:?\s*([\d\s]+,\d{2})\s*zł/szt", add, re.I)
        if promo.discount_pct is not None:
            reg = to_grosz(cross) or (to_grosz(m.group(1)) if m else None)
        elif m:
            reg = to_grosz(m.group(1))
        elif price:
            reg = to_grosz(price)  # na kafelkach N+M GRATIS cena to cena 1 szt.
        img = None
        ld = tile.select_one("script[type='application/ld+json']")
        if ld and ld.string:
            mm = re.search(r'"contentUrl"\s*:\s*"(https://[^"]+)"', ld.string)
            img = mm.group(1) if mm else None
        full_name = " ".join(x for x in [_brand(brand), name] if x)
        rec = RawOffer(
            store="Aldi",
            product_name_pl=full_name or name,
            pack_size=unit or None,
            category=guess_category(name, brand),
            promo=promo,
            valid_from=vf,
            valid_to=vt,
            source_url=url,
            evidence_text=evidence,
            source_type="official_structured",
            confidence=0.95 if reg else 0.8,
            regular_unit_grosz=reg,
            bundle_grosz=disc_price if promo.discount_pct is not None else None,
            leaflet_id=f"aldi-{sec_id[:40]}" if sec_id else "aldi-oferty",
            image_url=img,
            region="PL (oferta ogólnopolska)",
        )
        if vt is None:
            review.append({"store": "Aldi", "reason": "brak terminu w sekcji", "evidence": evidence, "url": url})
            continue
        offers.append(rec)
    return offers, review


class AldiAdapter(Adapter):
    store_id = "aldi"
    store_name = "Aldi"

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name)
        tiles = 0
        for url in self.config.get("urls", URLS):
            html = self.session.get(url).text
            tiles += html.count("product-tile__content")
            offers, review = parse_offers_html(html, url)
            res.offers += offers
            res.review += review
            res.leaflets.append({"id": url, "url": url, "tiles": html.count("product-tile__content")})
        if tiles == 0:
            res.status = "error"
            res.error_summary = "Brak kafelków produktów — możliwa zmiana struktury strony."
        return res
