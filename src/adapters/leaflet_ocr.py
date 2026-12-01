"""Lidl (PDF) i Biedronka (obrazy + OCR) — adaptery w trybie WERYFIKACJI.

Obie sieci publikują gazetki wyłącznie jako PDF / obrazy stron (stan na
30.11.2026). Wyniki automatycznego odczytu trafiają do site/data/review.json,
a NIE do listy potwierdzonych ofert, dopóki właścicielka nie sprawdzi jakości
i nie ustawi `publish: true` w config/sources.yaml.

Źródła (zweryfikowane w przeglądarce 30.11.2026):
- Lidl: lista gazetek https://www.lidl.pl/c/nasze-gazetki/s10008614,
  API https://endpoints.leaflets.schwarz/v4/flyer?flyer_identifier=…
  (startDate/endDate, pdfUrl, pages[].altText).
- Biedronka: lista https://www.biedronka.pl/pl/gazetki -> strony press,id,…
  zawierają galleryLeaflet.init("<uuid>"); API
  https://leaflet-api.prod.biedronka.cloud/api/leaflets/<uuid>?ctx=web
  zwraca adresy obrazów stron (images_mobile).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
from datetime import date, timedelta

from .base import Adapter, AdapterResult, RawOffer
from ..extract import lidl_offers_from_blocks, ocr_blocks, pdf_page_blocks, promo_clusters
from ..normalize import (Promo, guess_category, iso_to_warsaw_date, parse_pl_range, to_grosz,
                         today_warsaw)

LIDL_LIST = "https://www.lidl.pl/c/nasze-gazetki/s10008614"
LIDL_API = "https://endpoints.leaflets.schwarz/v4/flyer?flyer_identifier={fid}&region_id=0&region_code=0"
BIED_LIST = "https://www.biedronka.pl/pl/gazetki"
BIED_API = "https://leaflet-api.prod.biedronka.cloud/api/leaflets/{uuid}?ctx=web"


IMG_DIR = os.environ.get("GRATIS_IMG_DIR", os.path.join("site", "img"))


def save_crop(store: str, key: str, pil_image) -> str:
    """Zapisuje wycinek gazetki (JPEG, maks. 480 px szerokości) i zwraca ścieżkę względną dla strony."""
    from PIL import Image
    folder = os.path.join(IMG_DIR, store)
    os.makedirs(folder, exist_ok=True)
    name = hashlib.sha1(key.encode()).hexdigest()[:16] + ".jpg"
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        im = pil_image.convert("RGB")
        if im.width > 480:
            im = im.resize((480, int(im.height * 480 / im.width)), Image.LANCZOS)
        im.save(path, "JPEG", quality=72, optimize=True)
    return f"img/{store}/{name}"


def crop_exists(store: str, key: str) -> str | None:
    name = hashlib.sha1(key.encode()).hexdigest()[:16] + ".jpg"
    return f"img/{store}/{name}" if os.path.exists(os.path.join(IMG_DIR, store, name)) else None


class _Cache:
    """Prosty cache przetworzonych stron (hash treści -> wynik)."""

    def __init__(self, path: str | None):
        self.path = path
        self.data: dict = {}
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, json.JSONDecodeError):
                self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def save(self, keep: set[str]):
        if not self.path:
            return
        self.data = {k: v for k, v in self.data.items() if k in keep}  # ograniczenie rozrostu
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)


def _review_items(store, clusters, url, leaflet_id, page, vf, vt):
    items = []
    for c in clusters:
        items.append({
            "store": store, "leaflet_id": leaflet_id, "page_number": page, "source_url": url,
            "promo_label": c["promo"].label, "anchor": c["anchor"][:200], "context": c["context"],
            "prices_seen": c["prices"][:6], "valid_from": vf.isoformat() if vf else None,
            "valid_to": vt.isoformat() if vt else None, "status": "needs_review",
        })
    return items


class LidlAdapter(Adapter):
    store_id = "lidl"
    store_name = "Lidl"
    _doc_cache: dict = {}

    def _crop_pdf(self, pdf: bytes, page_no: int, bbox, key: str) -> str:
        """Wycinek strony PDF wokół ceny i opisu (zdjęcie produktu jest zwykle nad ceną)."""
        import pymupdf
        from PIL import Image
        doc = self._doc_cache.get(id(pdf))
        if doc is None:
            self._doc_cache.clear()
            doc = pymupdf.open(stream=pdf, filetype="pdf")
            self._doc_cache[id(pdf)] = doc
        page = doc[page_no - 1]
        r = page.rect
        x0, y0, x1, y1 = bbox
        w = max(x1 - x0, 120)
        clip = pymupdf.Rect(max(r.x0, x0 - 0.4 * w), max(r.y0, y0 - 0.55 * w), min(r.x1, x1 + 0.4 * w), min(r.y1, y1 + 0.9 * w))
        pix = page.get_pixmap(clip=clip, dpi=110)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return save_crop("lidl", key, im)

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name, status="ok")
        today = today_warsaw()
        html = self.session.get(LIDL_LIST).text
        fids = list(dict.fromkeys(re.findall(r"/gazetki/([a-z0-9-]+)/ar/\d", html)))
        include = re.compile(self.config.get("include_pattern", r"^gazetka-"))
        fids = [f for f in fids if include.search(f)][: int(self.config.get("max_flyers", 3))]
        cache = _Cache(os.path.join(self.cache_dir, "lidl.json") if self.cache_dir else None)
        keep = set()
        for fid in fids:
            data = self.session.get(LIDL_API.format(fid=fid)).json().get("flyer") or {}
            vf = iso_to_warsaw_date(data.get("offerStartDate") or data.get("startDate"))
            vt = iso_to_warsaw_date(data.get("offerEndDate") or data.get("endDate"))
            viewer = f"https://www.lidl.pl/l/pl/gazetki/{fid}/ar/0"
            res.leaflets.append({"id": fid, "url": viewer, "valid_from": str(vf), "valid_to": str(vt),
                                 "pages": len(data.get("pages") or [])})
            if vt and vt < today:
                continue
            pdf_url = data.get("pdfUrl")
            key = f"v6:{fid}:{data.get('fileSize')}:{data.get('id')}"
            keep.add(key)
            cached = cache.get(key)
            if cached is None:
                cached = {"found": [], "no_text": False}
                if pdf_url and pdf_url.startswith("https://"):
                    pdf = self.session.get(pdf_url).content
                    pages = pdf_page_blocks(pdf)
                    cached["no_text"] = not any(pages)
                    doc = None
                    for i, blocks in enumerate(pages, start=1):
                        for f in lidl_offers_from_blocks(blocks, radius=self.config.get("cluster_radius_pt", 260)):
                            img = None
                            if f.get("bbox") and f["name"]:
                                try:
                                    img = self._crop_pdf(pdf, i, f["bbox"], f"{key}:{i}:{f['bbox']}")
                                except Exception:
                                    img = None
                            cached["found"].append({"page": i, "paid": f["promo"].paid_qty, "free": f["promo"].free_qty,
                                                    "second": f["promo"].second_price_grosz,
                                                    "pct": f["promo"].discount_pct,
                                                    "name": f["name"], "regular": f["regular"], "img": img,
                                                    "dates_text": f["dates_text"], "evidence": f["evidence"][:400]})
                cache.set(key, cached)
            if cached.get("no_text"):
                res.error_summary = "PDF bez warstwy tekstu — wymagany OCR."
            year = (vt or today).year
            for f in cached["found"]:
                promo = Promo(f["paid"], f["free"], f["evidence"][:60], second_price_grosz=f.get("second"),
                              discount_pct=f.get("pct"))
                ofrom, oto = parse_pl_range(f["dates_text"] or "", year)
                ofrom, oto = (ofrom or vf), (oto or vt)
                if f["name"] and f["regular"] and oto:
                    res.offers.append(RawOffer(
                        store="Lidl", product_name_pl=f["name"], promo=promo, valid_from=ofrom, valid_to=oto,
                        source_url=viewer, evidence_text=f["evidence"], source_type="official_pdf",
                        confidence=0.8, category=guess_category(f["name"]),
                        regular_unit_grosz=to_grosz(f["regular"]), leaflet_id=fid, page_number=f["page"],
                        image_url=f.get("img"), region="PL (gazetka ogólnopolska)"))
                else:
                    res.review.append({"store": "Lidl", "status": "needs_review", "reason": "nie rozpoznano opisu produktu",
                                       "promo_label": promo.label, "page_number": f["page"], "source_url": viewer,
                                       "evidence_text": f["evidence"], "valid_from": str(ofrom), "valid_to": str(oto)})
        cache.save(keep)
        return res


def _badge_lookup(boxes, bmap, x0, y0, x1, y1):
    for b in boxes:
        k = f"{int(b.x0)},{int(b.y0)}"
        if k in bmap and abs(int(b.x0 - 0.1 * (b.x1 - b.x0)) - x0) <= 3 and abs(int(b.y0 - 1.6 * b.h) - y0) <= 3:
            return bmap[k]
    return None


class BiedronkaAdapter(Adapter):
    """Biedronka: obrazy stron -> EasyOCR (pol+eng) -> kafelki „N+M GRATIS”.
    Wyniki per strona są zapisywane w cache, więc każda strona jest czytana tylko raz.
    Limit czasu (`time_budget_min`) gwarantuje, że przebieg się zakończy i cache zostanie zapisany;
    nieprzeczytane strony zostaną dokończone w kolejnym przebiegu."""
    store_id = "biedronka"
    store_name = "Biedronka"
    _reader = None

    @staticmethod
    def _prefilter(img_bytes: bytes) -> bool:
        """Szybki Tesseract: czy strona w ogóle zawiera „gratis” / „N+N”? (oszczędza czas EasyOCR)."""
        try:
            import pytesseract
            from PIL import Image
            im = Image.open(io.BytesIO(img_bytes)).convert("L")
            t = pytesseract.image_to_string(im, lang="pol+eng", config="--psm 11").lower()
            return bool(re.search(r"gr?at[i1l]s|\d\s*\+\s*[\d\]|]", t))
        except Exception:
            return True  # brak Tesseracta -> nie pomijamy strony

    def _read_digits_crop(self, img_url: str, box, page_imgs: dict) -> str:
        """Ponowny OCR małego wycinka (tylko cyfry) — np. „1” pod napisem „DRUGI ZA”."""
        import numpy as np
        from PIL import Image
        if BiedronkaAdapter._reader is None:
            import easyocr
            BiedronkaAdapter._reader = easyocr.Reader(["pl", "en"], gpu=False, verbose=False)
        if img_url not in page_imgs:
            page_imgs[img_url] = Image.open(io.BytesIO(self.session.get(img_url).content)).convert("RGB")
        im = page_imgs[img_url]
        x0, y0, x1, y1 = box
        c = im.crop((max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)))
        if c.width < 5 or c.height < 5:
            return ""
        c = c.resize((c.width * 2, c.height * 2))
        return "".join(BiedronkaAdapter._reader.readtext(np.array(c), allowlist="0123456789", detail=0))

    def _ocr(self, img_bytes: bytes):
        import numpy as np
        from PIL import Image
        from ..extract import OBox
        if BiedronkaAdapter._reader is None:
            import easyocr
            BiedronkaAdapter._reader = easyocr.Reader(["pl", "en"], gpu=False, verbose=False)
        reader = BiedronkaAdapter._reader
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        res = reader.readtext(np.array(im))
        boxes = [OBox(float(b[0][0]), float(b[0][1]), float(b[2][0]), float(b[2][1]), t, float(c)) for b, t, c in res]

        def read_badge(x0, y0, x1, y1):
            c = im.crop((max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)))
            if c.width < 5 or c.height < 5:
                return None
            c = c.resize((c.width * 2, c.height * 2))
            r = reader.readtext(np.array(c), allowlist="0123456789+", detail=0)
            return "".join(r) or None
        return boxes, im.width, im.height, read_badge

    def fetch(self) -> AdapterResult:
        from ..extract import OBox, biedronka_offers_from_boxes, page_dates
        res = AdapterResult(store=self.store_name, status="ok")
        today = today_warsaw()
        started = time.monotonic()
        budget = float(self.config.get("time_budget_min", 45)) * 60
        html = self.session.get(BIED_LIST).text
        presses = list(dict.fromkeys(re.findall(r"(press,id,[a-z0-9]+,title,[a-z0-9-]+)", html)))
        max_leaflets = int(self.config.get("max_leaflets", 8))
        max_pages = int(self.config.get("max_pages", 120))
        cache = _Cache(os.path.join(self.cache_dir, "biedronka.json") if self.cache_dir else None)
        keep = set()
        done = 0
        pending_pages = 0
        ocr_errors = 0
        first_error = None
        for p in presses:
            if done >= max_leaflets:
                break
            m = re.search(r"od-(\d{1,2})-(\d{1,2})$", p)
            if not m or re.search(self.config.get("skip_pattern", r"home-od"), p):
                continue  # tylko gazetki spożywcze z datą startu w tytule
            try:
                start = date(today.year, int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
            if start - today > timedelta(days=60):
                start = start.replace(year=start.year - 1)
            if (today - start).days > 13 or (start - today).days > 10:
                continue
            url = f"https://www.biedronka.pl/pl/{p}"
            page_html = self.session.get(url).text
            mm = re.search(r"galleryLeaflet\.init\(\s*['\"]([0-9a-f-]{36})['\"]", page_html)
            if not mm:
                continue
            uuid = mm.group(1)
            data = self.session.get(BIED_API.format(uuid=uuid)).json()
            imgs = [x.get("image") for x in (data.get("images_mobile") or []) if x.get("image")]
            res.leaflets.append({"id": uuid, "url": url, "valid_from": start.isoformat(), "pages": len(imgs)})
            done += 1
            pages_data = []
            for i, img_url in enumerate(imgs[:max_pages], start=1):
                if not img_url.startswith("https://"):
                    continue
                key = "v4:" + hashlib.sha1(img_url.encode()).hexdigest()
                keep.add(key)
                cached = cache.get(key)
                if cached is None:
                    if time.monotonic() - started > budget:
                        pending_pages += 1
                        continue
                    img = self.session.get(img_url).content
                    if not self._prefilter(img):
                        cached = {"skip": True}
                        cache.set(key, cached)
                        pages_data.append((i, cached))
                        continue
                    try:
                        boxes, w, h, rb = self._ocr(img)
                    except Exception as e:  # pojedyncza strona nie psuje całej gazetki
                        import logging, traceback
                        ocr_errors += 1
                        if ocr_errors == 1:
                            logging.getLogger("gratis").error("Biedronka OCR strona %s:\n%s", i, traceback.format_exc())
                            first_error = f"{type(e).__name__}: {e}"[:200]
                        res.error_summary = f"Błędy OCR na {ocr_errors} stronach (pierwszy: {first_error})"
                        if ocr_errors >= 5 and not res.offers and not pages_data:
                            raise
                        continue
                    badges = {}
                    for g in boxes:
                        if re.search(r"gr?at[i1l]s", g.text, re.I) and g.h >= 0.017 * h:
                            bw = g.x1 - g.x0
                            badges[f"{int(g.x0)},{int(g.y0)}"] = rb(int(g.x0 - 0.1 * bw), int(g.y0 - 1.6 * g.h),
                                                                    int(g.x1 + 0.1 * bw), int(g.y0 + 0.1 * g.h))
                    cached = {"w": w, "h": h, "badges": badges,
                              "boxes": [[round(b.x0), round(b.y0), round(b.x1), round(b.y1), b.text, round(b.conf, 2)] for b in boxes]}
                    cache.set(key, cached)
                pages_data.append((i, cached))
            # odczyt kafelków z zapisanych ramek OCR (szybkie — bez ponownego OCR)
            parsed = []
            page_imgs = {}
            key_by_page = {i: "v4:" + hashlib.sha1(imgs[i - 1].encode()).hexdigest() for i, _ in pages_data}
            for i, c in pages_data:
                if c.get("skip"):
                    continue
                boxes = [OBox(*b) for b in c["boxes"]]
                bmap = c.get("badges", {})
                text = " ".join(b.text for b in sorted(boxes, key=lambda o: (o.y0, o.x0)))
                pf, pt = page_dates(text, start.year)
                dmap = c.setdefault("digits", {})

                def _read_digits(x0, y0, x1, y1, _i=i, _c=c, _key=key_by_page.get(i)):
                    k = f"{x0},{y0},{x1},{y1}"
                    if k not in _c["digits"]:
                        _c["digits"][k] = self._read_digits_crop(imgs[_i - 1], (x0, y0, x1, y1), page_imgs)
                        if _key:
                            cache.set(_key, _c)
                    return _c["digits"][k]
                tiles = biedronka_offers_from_boxes(
                    boxes, c["w"], c["h"],
                    read_badge=lambda x0, y0, x1, y1, _b=boxes, _m=bmap: _badge_lookup(_b, _m, x0, y0, x1, y1),
                    read_digits=_read_digits)
                parsed.append((i, {"dates": [pf.isoformat() if pf else None, pt.isoformat() if pt else None],
                                   "tiles": tiles}))
            pages_data = parsed
            # termin gazetki: najczęstszy zakres wielodniowy znaleziony na stronach
            ranges = [tuple(c["dates"]) for _, c in pages_data if c["dates"][0] and c["dates"][1] and c["dates"][0] != c["dates"][1]]
            leaflet_range = max(set(ranges), key=ranges.count) if ranges else (None, None)
            for i, c in pages_data:
                vf, vt = c["dates"]
                if not vt:
                    vf, vt = leaflet_range
                for t in c["tiles"]:
                    promo = Promo(t["paid"], t["free"], t["evidence"][:60], second_price_grosz=t.get("second_price"),
                                  discount_pct=t.get("discount_pct"))
                    page_url = f"{url}#page={i}"
                    if not t["name"] or not vt:
                        res.review.append({"store": "Biedronka", "status": "needs_review",
                                           "reason": "brak nazwy" if not t["name"] else "brak terminu",
                                           "promo_label": promo.label, "page_number": i, "source_url": page_url,
                                           "evidence_text": t["evidence"], "valid_from": vf, "valid_to": vt})
                        continue
                    img_rel = None
                    if t.get("bbox"):
                        ckey = f"{imgs[i - 1]}|{t['bbox']}"
                        img_rel = crop_exists("biedronka", ckey)
                        if img_rel is None:
                            try:
                                if i not in page_imgs:
                                    from PIL import Image
                                    page_imgs[i] = Image.open(io.BytesIO(self.session.get(imgs[i - 1]).content)).convert("RGB")
                                img_rel = save_crop("biedronka", ckey, page_imgs[i].crop(tuple(t["bbox"])))
                            except Exception:
                                img_rel = None
                    extra = []
                    if t["cheapest_free"]:
                        extra.append("najtańszy produkt gratis")
                    if t["limit"]:
                        extra.append(f"Limit: {t['limit']}")
                    name = t["name"].strip(" ,.;")
                    res.offers.append(RawOffer(
                        store="Biedronka", product_name_pl=name,
                        promo=promo, valid_from=date.fromisoformat(vf) if vf else start,
                        valid_to=date.fromisoformat(vt), source_url=page_url, evidence_text=t["evidence"],
                        source_type="official_ocr", confidence=0.65, category=guess_category(name),
                        regular_unit_grosz=to_grosz(t["regular"]) if t["regular"] and not t["cheapest_free"] else None,
                        leaflet_id=uuid, page_number=i, region="PL (gazetka ogólnopolska)", image_url=img_rel,
                        extra_conditions="; ".join(extra),
                        loyalty_required=True if re.search(r"kart[ęe]\s*mb|apk", t["evidence"], re.I) else None))
        if pending_pages:
            res.status = "partial"
            res.error_summary = f"Odczytano część stron; pozostało {pending_pages} — zostaną odczytane w kolejnym przebiegu."
        cache.save(keep)
        return res
