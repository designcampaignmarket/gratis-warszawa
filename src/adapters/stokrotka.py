"""Stokrotka — gazetki PDF z warstwą tekstu (odczyt automatyczny, bez OCR).

Zweryfikowano 2.12.2026:
- lista: https://stokrotka.pl/oferta/gazetki-promocyjne/ — kafelki z linkiem
  `<slug>-<id>.html` i terminem „OD 26-11-2026 DO 2-12-2026”,
- PDF: https://stokrotka.pl/oferta/gazetki-promocyjne/download-file,<slug>-<id>.html
  (application/pdf; np. „Supermarket” 67 stron z warstwą tekstu).

Na stronach: opis produktu WIELKIMI LITERAMI („KAWA MIELONA EDUSCHO 250 g; … Gratis nalicza się
przy kasie.”) i znaczek „1+1 GRATIS” / „drugi tańszy za 1 zł” / „-50%”. Sekcje mają własne
terminy („30.11-2.12 TYLKO W DNIACH”) — mają pierwszeństwo przed terminem gazetki.
Ceny nie są odczytywane (układ cyfr w PDF bywa rozbity) — strona pokazuje „sprawdź w gazetce”.
"""
from __future__ import annotations

import os
import re
from datetime import date

from .base import Adapter, AdapterResult, RawOffer
from .leaflet_ocr import _Cache, save_crop
from ..extract import Block, stokrotka_dates, stokrotka_offers_from_page
from ..normalize import Promo, guess_category, today_warsaw

LIST = "https://stokrotka.pl/oferta/gazetki-promocyjne/"
PDF = "https://stokrotka.pl/oferta/gazetki-promocyjne/download-file,{slug}.html"
VIEW = "https://stokrotka.pl/oferta/gazetki-promocyjne/{slug}.html"


def parse_leaflet_list(html: str) -> list[dict]:
    out = []
    for blk in html.split('class="CGP_IMAGE_LIST"')[1:]:
        m = re.search(r'href="https://stokrotka\.pl/oferta/gazetki-promocyjne/([a-z0-9-]+-\d+)\.html"', blk)
        d = re.search(r"OD\s+(\d{1,2})-(\d{1,2})-(\d{4})\s+DO\s+(\d{1,2})-(\d{1,2})-(\d{4})", blk)
        lab = re.search(r'data-ga-event-label="([^"]*)"', blk)
        if not m or not d:
            continue
        d1, m1, y1, d2, m2, y2 = map(int, d.groups())
        out.append({"slug": m.group(1), "valid_from": date(y1, m1, d1), "valid_to": date(y2, m2, d2),
                    "label": lab.group(1) if lab else m.group(1)})
    seen, uniq = set(), []
    for x in out:
        if x["slug"] not in seen:
            seen.add(x["slug"])
            uniq.append(x)
    return uniq


class StokrotkaAdapter(Adapter):
    store_id = "stokrotka"
    store_name = "Stokrotka"

    @staticmethod
    def _crop(page, bbox, key: str) -> str | None:
        import pymupdf
        from PIL import Image
        r = page.rect
        x0, y0, x1, y1 = bbox
        pad = 18
        clip = pymupdf.Rect(max(r.x0, x0 - pad), max(r.y0, y0 - pad), min(r.x1, x1 + pad), min(r.y1, y1 + pad))
        if clip.width < 40 or clip.height < 40:
            return None
        pix = page.get_pixmap(clip=clip, dpi=110)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return save_crop("stokrotka", key, im)

    def _process_pdf(self, pdf: bytes, key: str) -> dict:
        import pymupdf
        doc = pymupdf.open(stream=pdf, filetype="pdf")
        found, text_chars = [], 0
        for i, page in enumerate(doc, start=1):
            blocks = [Block(b[0], b[1], b[2], b[3], b[4]) for b in page.get_text("blocks") if b[6] == 0]
            text_chars += sum(len(b.text) for b in blocks)
            if not any(re.search(r"GRATIS|1\s*zł|[-–][5-9]\d%", b.text) for b in blocks):
                continue
            words = [Block(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
            for f in stokrotka_offers_from_page(words, blocks):
                img = None
                if f["bbox"] and f["name"]:
                    try:
                        img = self._crop(page, f["bbox"], f"{key}:{i}:{f['bbox']}")
                    except Exception:
                        img = None
                p = f["promo"]
                found.append({"page": i, "paid": p.paid_qty, "free": p.free_qty, "second": p.second_price_grosz,
                              "pct": p.discount_pct, "name": f["name"], "pack": f["pack"], "img": img,
                              "dates_text": f["dates_text"], "evidence": f["evidence"][:400]})
        return {"found": found, "no_text": text_chars < 500}

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name, status="ok")
        today = today_warsaw()
        leaflets = parse_leaflet_list(self.session.get(LIST).text)
        if not leaflets:
            res.status = "error"
            res.error_summary = "Nie znaleziono listy gazetek Stokrotki."
            return res
        skip = re.compile(self.config.get("skip_pattern", r"kupon|kalendarz"))
        active = [l for l in leaflets if l["valid_to"] >= today and not skip.search(l["slug"])]
        active = active[: int(self.config.get("max_leaflets", 6))]
        cache = _Cache(os.path.join(self.cache_dir, "stokrotka.json") if self.cache_dir else None)
        keep = set()
        for lf in active:
            slug, vf, vt = lf["slug"], lf["valid_from"], lf["valid_to"]
            viewer = VIEW.format(slug=slug)
            res.leaflets.append({"id": slug, "url": viewer, "valid_from": str(vf), "valid_to": str(vt)})
            key = f"v2:{slug}:{vf}:{vt}"
            keep.add(key)
            cached = cache.get(key)
            if cached is None or any(f.get("img") and not os.path.exists(os.path.join("site", f["img"]))
                                     for f in cached.get("found", [])):
                try:
                    r = self.session.get(PDF.format(slug=slug))
                    if not r.content.startswith(b"%PDF"):
                        continue
                    cached = self._process_pdf(r.content, key)
                except Exception as e:  # jedna wadliwa gazetka nie przerywa pozostałych
                    res.error_summary = f"{slug}: {e}"[:300]
                    continue
                cache.set(key, cached)
            for f in cached["found"]:
                promo = Promo(f["paid"], f["free"], f["evidence"][:60], second_price_grosz=f.get("second"),
                              discount_pct=f.get("pct"))
                sf, st = stokrotka_dates(f.get("dates_text"), vt.year)
                ofrom, oto = vf, vt
                if sf and st and st >= vf and sf <= vt:
                    ofrom, oto = max(sf, vf), min(st, vt)
                if f["name"]:
                    res.offers.append(RawOffer(
                        store="Stokrotka", product_name_pl=f["name"], promo=promo, valid_from=ofrom, valid_to=oto,
                        source_url=viewer, evidence_text=f["evidence"], source_type="official_pdf",
                        confidence=0.75, pack_size=f.get("pack"), category=guess_category(f["name"]),
                        leaflet_id=slug, page_number=f["page"], image_url=f.get("img"),
                        region="PL (gazetka sieciowa)"))
                else:
                    res.review.append({"store": "Stokrotka", "status": "needs_review",
                                       "reason": "nie rozpoznano opisu produktu", "promo_label": promo.label,
                                       "page_number": f["page"], "source_url": viewer,
                                       "evidence_text": f["evidence"], "valid_from": str(ofrom), "valid_to": str(oto)})
        cache.save(keep)
        if not res.offers and not res.leaflets:
            res.status = "error"
            res.error_summary = res.error_summary or "Brak aktualnych gazetek."
        return res
