"""Rossmann — gazetka na platformie Publitas (https://gazetka.rossmann.pl/ przekierowuje na bieżącą).

Zweryfikowano 1.12.2026: publiczne pliki przeglądarki gazetki (bez kluczy):
- <gazetka>/spreads.json — strony z warstwą tekstu (`pages[].text`, `number`),
- <gazetka>/page/<1|2-3|…>/hotspots_data.json — produkty: tytuł, cena (`price`),
  cena promocyjna (`discountedPrice`), zdjęcie (`photoSharingUrl`), link do sklepu (`webshopUrl`).

Rossmann rzadko ma promocje „N+N gratis” / „drugi za 1 zł” (w gazetce 26.11–2.12.2026: brak),
ale gdy się pojawią, adapter przypisze hasło promocji do produktu, którego nazwa stoi
najbliżej w tekście strony. Przypisania niejednoznaczne trafiają do review.json.
"""
from __future__ import annotations

import re
from datetime import date

from .base import Adapter, AdapterResult, RawOffer
from ..normalize import (clean_text, guess_category, norm_name, parse_discount, parse_promo, parse_second_for,
                         to_grosz, today_warsaw)

ROOT = "https://gazetka.rossmann.pl/"
LIST = "https://www.rossmann.pl/gazetka"
PROMO_SCAN = re.compile(r"(\d\s*\+\s*\d\s*(?:gratis|za\s*1\s*z[łl]))|(drug\w*\s+(?:produkt\s+)?(?:tańszy\s+)?za\s*1\s*z[łl])"
                        r"|((?:drugi|trzeci|czwarty)\s+(?:najtańszy\s+|tańszy\s+)?(?:produkt\s+)?gratis)", re.I)


def leaflet_dates(text: str):
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})\s*[-–]\s*(\d{2})\.(\d{2})\.(\d{4})", text or "")
    if not m:
        return None, None
    d1, m1, y1, d2, m2, y2 = map(int, m.groups())
    return date(y1, m1, d1), date(y2, m2, d2)


BRAND_RE = re.compile(r"na\s+(wybrane\s+)?produkty\s+", re.I)
BRAND_STOP = re.compile(r"^(cena|najniższa|tylko|100|\d)", re.I)


def brand_promo_near(text: str, start: int, end: int, window: int = 130):
    """„na (wybrane) produkty Marka1, Marka2 i Marka3” w pobliżu hasła promocji -> (tytuł, [marki])."""
    best = None
    for m in BRAND_RE.finditer(text):
        dist = m.start() - end if m.start() >= end else start - m.end()
        if dist > window or dist < -5:
            continue
        toks, words = [], []
        for tok in text[m.end(): m.end() + 80].split():
            core = tok.strip(",.;:")
            if BRAND_STOP.match(core) or not core:
                break
            if core.lower() in ("i", "oraz", "&"):
                toks.append(core)
                continue
            if not (core[0].isupper() or core[0] == "&"):
                break
            toks.append(tok)
            words.append(core)
        if not words:
            continue
        brands = " ".join(toks).strip(" ,;:")
        brands = re.sub(r"\s+(i|oraz|&)$", "", brands)
        title = ("Wybrane produkty " if m.group(1) else "Produkty ") + brands
        if best is None or dist < best[0]:
            best = (dist, title, words)
    return (best[1], best[2]) if best else None


def match_promos_to_products(page_text: str, products: list[dict]) -> tuple[list[tuple], list[str]]:
    """Hasło promocji -> produkt o najbliższej (w tekście strony) nazwie. Zwraca (dopasowania, niejednoznaczne)."""
    text = clean_text(page_text)
    low = text.lower()
    anchors = []
    for p in products:
        title = clean_text(p.get("title") or "")
        if not title:
            continue
        key = norm_name(title.split(",")[0])[:30]
        # pozycja nazwy w tekście (porównanie po znormalizowanych słowach marki + pierwszej części)
        first = title.split(",")[0].strip().lower()
        pos = low.find(first[:25])
        if pos < 0 and key:
            continue
        anchors.append((pos, p))
    matches, ambiguous = [], []
    for m in PROMO_SCAN.finditer(text):
        phrase = m.group(0)
        promo = parse_promo(phrase) or parse_second_for(phrase)
        if not promo:
            continue
        brand = brand_promo_near(text, m.start(), m.end())
        if brand:
            # „2+1 GRATIS na produkty Rimmel, Max Factor i Bourjois” — promocja na całą markę
            title, words = brand
            photo = next((p for p in products if any(w.lower() in (p.get("title") or "").lower() for w in words)), None)
            matches.append((promo, {"title": title, "photoSharingUrl": (photo or {}).get("photoSharingUrl"),
                                    "webshopUrl": None, "_brand": True}, phrase))
            continue
        near = sorted(((abs(pos - m.start()), p) for pos, p in anchors if pos >= 0), key=lambda x: x[0])
        if near and near[0][0] <= 250 and (len(near) == 1 or near[1][0] - near[0][0] > 40):
            matches.append((promo, near[0][1], phrase))
        else:
            ambiguous.append(text[max(0, m.start() - 120): m.end() + 120])
    return matches, ambiguous


class RossmannAdapter(Adapter):
    store_id = "rossmann"
    store_name = "Rossmann"

    def _leaflets(self) -> list[str]:
        urls = []
        r = self.session.get(ROOT)
        if "gazetka.rossmann.pl/" in r.url and r.url.rstrip("/") != ROOT.rstrip("/"):
            urls.append(r.url if r.url.endswith("/") else r.url + "/")
        try:
            html = self.session.get(LIST).text
            for slug in re.findall(r"gazetka\.rossmann\.pl/([a-z0-9\-]+)/", html):
                if "moja-drogeria" in slug:
                    continue
                u = f"{ROOT}{slug}/"
                if u not in urls:
                    urls.append(u)
        except Exception:
            pass
        return urls[: int(self.config.get("max_leaflets", 4))]

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name, status="ok")
        today = today_warsaw()
        for base in self._leaflets():
            spreads = self.session.get(base + "spreads.json").json()
            all_text = " ".join(clean_text(p.get("text") or "") for s in spreads for p in s.get("pages", []))
            vf, vt = leaflet_dates(all_text)
            res.leaflets.append({"url": base, "valid_from": str(vf), "valid_to": str(vt), "spreads": len(spreads)})
            if vt and vt < today:
                continue
            for s in spreads:
                pages = s.get("pages", [])
                label = "-".join(str(p.get("number")) for p in pages)
                text = " ".join(clean_text(p.get("text") or "") for p in pages)
                hs = self.session.get(f"{base}page/{label}/hotspots_data.json").json()
                products = [pr for h in hs if h.get("type") == "product" for pr in (h.get("products") or [])]
                matches, ambiguous = match_promos_to_products(text, products) if PROMO_SCAN.search(text) else ([], [])
                matched_ids = {id(pr) for _, pr, _ in matches}
                low = text.lower()
                for pr in products:  # rabat ≥ 50% na pojedynczy produkt (cena vs cena promocyjna z danych gazetki)
                    if id(pr) in matched_ids:
                        continue
                    first = clean_text(pr.get("title") or "").split(",")[0].lower()[:25]
                    pos = low.find(first) if first else -1
                    ctx = low[max(0, pos - 160): pos + 220] if pos >= 0 else ""
                    d = parse_discount(ctx, to_grosz(pr.get("discountedPrice")), to_grosz(pr.get("price")))
                    if d:
                        matches.append((d, pr, f"{pr.get('price')} -> {pr.get('discountedPrice')} zł"))
                        if "z apk" in ctx:
                            pr["_app"] = True
                for amb in ambiguous:
                    res.review.append({"store": "Rossmann", "status": "needs_review", "reason": "niejednoznaczne przypisanie",
                                       "source_url": f"{base}page/{pages[0].get('number')}", "evidence_text": amb[:300]})
                for promo, pr, phrase in matches:
                    url = pr.get("webshopUrl") or f"{base}page/{pages[0].get('number')}"
                    img = pr.get("photoSharingUrl")
                    res.offers.append(RawOffer(
                        store="Rossmann", product_name_pl=clean_text(pr.get("title")), promo=promo,
                        valid_from=vf, valid_to=vt, source_url=url if url.startswith("https://") else base,
                        evidence_text=f"{phrase} | {pr.get('title')}", source_type="official_structured",
                        confidence=0.75, category=guess_category(pr.get("title")),
                        regular_unit_grosz=to_grosz(pr.get("price")),
                        bundle_grosz=to_grosz(pr.get("discountedPrice")) if promo.discount_pct is not None else None,
                        loyalty_required=True if pr.get("_app") else None, leaflet_id=base.rstrip("/").rsplit("/", 1)[-1],
                        page_number=int(pages[0].get("number")) if str(pages[0].get("number", "")).isdigit() else None,
                        image_url=img if isinstance(img, str) and img.startswith("https://") else None,
                        region="PL (gazetka ogólnopolska)", extra_conditions=text if "apk" in phrase.lower() else ""))
        if not res.leaflets:
            res.status = "error"
            res.error_summary = "Nie znaleziono bieżącej gazetki."
        return res
