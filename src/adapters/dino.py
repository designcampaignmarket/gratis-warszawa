"""Dino — gazetki jako obrazy stron + „hotspoty” produktów z API sklepu.

Zweryfikowano 3.12.2026:
- lista gazetek (publiczne API, bez logowania):
  https://api.marketdino.pl/api/v1/promo_news/promo-news/
  -> results[]: id, name („Gazetka 49 / 2026”, „Mikołajki”), active_from/active_to,
     pdf (bez warstwy tekstu), pages[]: file.file (obraz WEBP strony),
     hotspots[]: product.name, product.price, x_position/y_position (% strony),
- przeglądarka: https://marketdino.pl/gazetka/<id>.

Znaczek „N+M GRATIS” czytamy OCR (Tesseract wstępnie, potem EasyOCR tylko na stronach
z napisem „gratis”). Nazwę produktu bierzemy z hotspotu sklepu, gdy jednoznacznie pasuje
do odczytanego opisu kafelka, w przeciwnym razie z OCR. Kafelki bez nazwy -> review.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import time

from .base import Adapter, AdapterResult, RawOffer
from .leaflet_ocr import BiedronkaAdapter, _Cache, crop_exists, save_crop
from ..normalize import Promo, guess_category, iso_to_warsaw_date, to_grosz, today_warsaw

API = "https://api.marketdino.pl/api/v1/promo_news/promo-news/"
VIEW = "https://marketdino.pl/gazetka/{id}"


def _date(s: str):
    from datetime import date
    return date.fromisoformat(s[:10])


def parse_leaflets(data: dict) -> list[dict]:
    out = []
    for x in data.get("results") or []:
        try:
            vf, vt = _date(x["active_from"]), _date(x["active_to"])
        except (KeyError, TypeError, ValueError):
            continue
        pages = []
        for p in x.get("pages") or []:
            img = ((p.get("file") or {}).get("file") or "")
            if not img.startswith("https://"):
                continue
            hs = [{"name": h["product"]["name"], "price": h["product"].get("price"),
                   "x": float(h["x_position"]), "y": float(h["y_position"])}
                  for h in (p.get("hotspots") or [])
                  if h.get("product") and h.get("is_active", True) and h.get("x_position") is not None]
            pages.append({"no": p.get("no"), "img": img, "hotspots": hs})
        out.append({"id": x["id"], "name": x.get("name") or "", "valid_from": vf, "valid_to": vt, "pages": pages})
    return out


def regular_from_promo_unit(price, paid: int, free: int) -> int | None:
    """Hotspot Dino podaje cenę za sztukę w promocji („Cena za szt. przy zakupie 6 szt. – 2,66 zł”).
    Cena regularna = cena promocyjna × (N+M) / N; ceny w sklepie kończą się zwykle na 9 gr,
    więc zaokrąglamy do najbliższej takiej (±2 gr), np. 2,66 zł przy 4+2 -> 3,99 zł."""
    try:
        unit = round(float(str(price).replace(",", ".")) * 100)
    except (TypeError, ValueError):
        return None
    if unit <= 0 or paid <= 0:
        return None
    raw = round(unit * (paid + free) / paid)
    for d in (0, 1, -1, 2, -2):
        if (raw + d) % 10 == 9:
            return raw + d
    return raw


class DinoAdapter(Adapter):
    store_id = "dino"
    store_name = "Dino"

    @staticmethod
    def _prefilter(img_bytes: bytes) -> bool:
        return BiedronkaAdapter._prefilter(img_bytes)

    @staticmethod
    def _reader():
        if BiedronkaAdapter._reader is None:
            import easyocr
            BiedronkaAdapter._reader = easyocr.Reader(["pl", "en"], gpu=False, verbose=False)
        return BiedronkaAdapter._reader

    def _ocr(self, img_bytes: bytes) -> dict:
        import numpy as np
        from PIL import Image
        from ..extract import DINO_PLUS
        reader = self._reader()
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        res = reader.readtext(np.array(im))
        boxes = [[round(float(b[0][0])), round(float(b[0][1])), round(float(b[2][0])), round(float(b[2][1])), t,
                  round(float(c), 2)] for b, t, c in res]
        badges = {}
        for b in boxes:
            h = b[3] - b[1]
            if re.search(r"^\W*gr?at[i1l]s\W*$", b[4], re.I) and h >= 0.010 * im.height:
                has_num = any(DINO_PLUS.match(o[4]) and o[3] <= b[1] + 0.6 * h and b[1] - o[3] <= 1.5 * h
                              and min(o[2], b[2]) - max(o[0], b[0]) > 0 for o in boxes)
                if has_num:
                    continue
                bw = b[2] - b[0]
                c = im.crop((max(0, int(b[0] - 0.15 * bw)), max(0, int(b[1] - 2.6 * h)),
                             min(im.width, int(b[2] + 0.15 * bw)), int(b[1] + 0.1 * h)))
                if c.width > 5 and c.height > 5:
                    c = c.resize((c.width * 2, c.height * 2))
                    badges[f"{b[0]},{b[1]}"] = "".join(reader.readtext(np.array(c), allowlist="0123456789+", detail=0))
        return {"w": im.width, "h": im.height, "boxes": boxes, "badges": badges}

    def fetch(self) -> AdapterResult:
        from ..extract import OBox, dino_offers_from_page
        res = AdapterResult(store=self.store_name, status="ok")
        today = today_warsaw()
        started = time.monotonic()
        budget = float(self.config.get("time_budget_min", 30)) * 60
        leaflets = [l for l in parse_leaflets(self.session.get(API).json()) if l["valid_to"] >= today]
        if not leaflets:
            res.status = "error"
            res.error_summary = "Brak aktualnych gazetek Dino w API."
            return res
        cache = _Cache(os.path.join(self.cache_dir, "dino.json") if self.cache_dir else None)
        keep, pending = set(), 0
        for lf in leaflets[: int(self.config.get("max_leaflets", 6))]:
            viewer = VIEW.format(id=lf["id"])
            res.leaflets.append({"id": lf["id"], "url": viewer, "name": lf["name"],
                                 "valid_from": str(lf["valid_from"]), "valid_to": str(lf["valid_to"])})
            for pg in lf["pages"]:
                key = "v1:" + hashlib.sha1(pg["img"].encode()).hexdigest()
                keep.add(key)
                c = cache.get(key)
                if c is None:
                    if time.monotonic() - started > budget:
                        pending += 1
                        continue
                    try:
                        img = self.session.get(pg["img"]).content
                        c = self._ocr(img) if self._prefilter(img) else {"skip": True}
                    except Exception as e:  # jedna strona nie przerywa całości
                        res.error_summary = f"strona {pg['no']}: {type(e).__name__}: {e}"[:200]
                        continue
                    cache.set(key, c)
                if c.get("skip"):
                    continue
                boxes = [OBox(*b) for b in c["boxes"]]
                bmap = c.get("badges", {})

                def read_badge(x0, y0, x1, y1, _b=boxes, _m=bmap):
                    for o in _b:
                        k = f"{int(o.x0)},{int(o.y0)}"
                        if k in _m and abs(int(o.x0 - 0.15 * (o.x1 - o.x0)) - x0) <= 3:
                            return _m[k]
                    return None
                page_img = None
                for t in dino_offers_from_page(boxes, c["w"], c["h"], pg["hotspots"], read_badge=read_badge):
                    promo = Promo(t["paid"], t["free"], f"{t['paid']}+{t['free']} GRATIS")
                    page_url = f"{viewer}#strona-{pg['no']}"
                    if not t["name"]:
                        res.review.append({"store": "Dino", "status": "needs_review", "reason": "brak nazwy",
                                           "promo_label": promo.label, "page_number": pg["no"], "source_url": page_url,
                                           "evidence_text": t["evidence"][:400], "valid_from": str(lf["valid_from"]),
                                           "valid_to": str(lf["valid_to"])})
                        continue
                    ckey = f"{pg['img']}|{[round(v) for v in t['bbox']]}"
                    img_rel = crop_exists("dino", ckey)
                    if img_rel is None:
                        try:
                            from PIL import Image
                            if page_img is None:
                                page_img = Image.open(io.BytesIO(self.session.get(pg["img"]).content)).convert("RGB")
                            img_rel = save_crop("dino", ckey, page_img.crop(tuple(int(v) for v in t["bbox"])))
                        except Exception:
                            img_rel = None
                    reg = to_grosz(t["regular"]) if t.get("regular") and not t["cheapest_free"] else None
                    if reg is None and not t["cheapest_free"] and t.get("hotspot") and t["hotspot"].get("price"):
                        reg = regular_from_promo_unit(t["hotspot"]["price"], t["paid"], t["free"])
                    res.offers.append(RawOffer(
                        store="Dino", product_name_pl=t["name"], promo=promo,
                        valid_from=lf["valid_from"], valid_to=lf["valid_to"], source_url=page_url,
                        evidence_text=t["evidence"][:400], source_type="official_ocr", confidence=0.7,
                        pack_size=t.get("pack"), category=guess_category(t["name"]),
                        regular_unit_grosz=reg, leaflet_id=str(lf["id"]), page_number=pg["no"],
                        image_url=img_rel, region="PL (gazetka ogólnopolska)",
                        extra_conditions="najtańszy produkt gratis" if t["cheapest_free"] else ""))
        if pending:
            res.status = "partial"
            res.error_summary = f"Odczytano część stron; pozostało {pending} — dokończymy w kolejnym przebiegu."
        cache.save(keep)
        return res
