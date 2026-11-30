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
import json
import os
import re
from datetime import date

from .base import Adapter, AdapterResult
from ..extract import ocr_blocks, pdf_page_blocks, promo_clusters
from ..normalize import iso_to_warsaw_date, today_warsaw

LIDL_LIST = "https://www.lidl.pl/c/nasze-gazetki/s10008614"
LIDL_API = "https://endpoints.leaflets.schwarz/v4/flyer?flyer_identifier={fid}&region_id=0&region_code=0"
BIED_LIST = "https://www.biedronka.pl/pl/gazetki"
BIED_API = "https://leaflet-api.prod.biedronka.cloud/api/leaflets/{uuid}?ctx=web"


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

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name, status="partial")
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
            key = f"{fid}:{data.get('fileSize')}:{data.get('id')}"
            keep.add(key)
            cached = cache.get(key)
            if cached is None:
                cached = []
                if pdf_url and pdf_url.startswith("https://"):
                    pdf = self.session.get(pdf_url).content
                    pages = pdf_page_blocks(pdf)
                    for i, blocks in enumerate(pages, start=1):
                        if not blocks:
                            continue
                        clusters = promo_clusters(blocks, radius=self.config.get("cluster_radius_pt", 120))
                        cached += _review_items("Lidl", clusters, viewer, fid, i, vf, vt)
                    if not any(pages):
                        res.error_summary = "PDF bez warstwy tekstu — wymagany OCR (nie uruchomiono)."
                cache.set(key, cached)
            res.review += cached
        cache.save(keep)
        return res


class BiedronkaAdapter(Adapter):
    store_id = "biedronka"
    store_name = "Biedronka"

    def fetch(self) -> AdapterResult:
        res = AdapterResult(store=self.store_name, status="partial")
        today = today_warsaw()
        html = self.session.get(BIED_LIST).text
        presses = list(dict.fromkeys(re.findall(r"(press(?:adult)?,id,[a-z0-9]+,title,[a-z0-9-]+)", html)))
        max_leaflets = int(self.config.get("max_leaflets", 4))
        max_pages = int(self.config.get("max_pages", 40))
        cache = _Cache(os.path.join(self.cache_dir, "biedronka.json") if self.cache_dir else None)
        keep = set()
        done = 0
        for p in presses:
            if done >= max_leaflets:
                break
            m = re.search(r"od-(\d{1,2})-(\d{1,2})$", p)
            if not m:
                continue  # tylko gazetki z datą w tytule
            try:
                vf = date(today.year, int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
            if (today - vf).days > 14 or (vf - today).days > 14:
                continue
            url = f"https://www.biedronka.pl/pl/{p}"
            page_html = self.session.get(url).text
            mm = re.search(r"galleryLeaflet\.init\(\s*['\"]([0-9a-f-]{36})['\"]", page_html)
            if not mm:
                continue
            uuid = mm.group(1)
            data = self.session.get(BIED_API.format(uuid=uuid)).json()
            imgs = [x.get("image") for x in (data.get("images_mobile") or []) if x.get("image")]
            res.leaflets.append({"id": uuid, "url": url, "valid_from": vf.isoformat(), "pages": len(imgs)})
            done += 1
            for i, img_url in enumerate(imgs[:max_pages], start=1):
                if not img_url.startswith("https://"):
                    continue
                key = hashlib.sha1(img_url.encode()).hexdigest()
                keep.add(key)
                cached = cache.get(key)
                if cached is None:
                    img = self.session.get(img_url).content
                    blocks = ocr_blocks(img)
                    clusters = promo_clusters(blocks, radius=self.config.get("cluster_radius_px", 260))
                    cached = _review_items("Biedronka", clusters, url, uuid, i, vf, None)
                    cache.set(key, cached)
                res.review += cached
        cache.save(keep)
        return res
