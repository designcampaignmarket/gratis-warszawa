"""Auchan — gazetki na https://www.auchan.pl/pl/gazetki (aplikacja JavaScript).

Strona jest otwierana w przeglądarce bez interfejsu (Playwright) tak jak przez zwykłego
użytkownika: baner cookies -> „Kontynuuj bez akceptacji”, reklamowe okno -> Escape,
bramka wiekowa gazetek z alkoholem -> „TAK”.

Zgoda: właścicielka serwisu (osoba pełnoletnia) 30.11.2026 wyraźnie zgodziła się,
aby program potwierdzał w jej imieniu bramkę „Czy masz ukończone 18 lat?”.

Obrazy stron (≈1900×2900 px) -> EasyOCR -> extract.auchan_offers_from_boxes.
Nie używamy żadnych kluczy API ani ukrytych interfejsów.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import time
from datetime import date

from .base import Adapter, AdapterResult, RawOffer
from .leaflet_ocr import _Cache, crop_exists, save_crop
from ..normalize import Promo, guess_category, to_grosz, today_warsaw

LIST_URL = "https://www.auchan.pl/pl/gazetki"


def _dates(text: str):
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})\s*-\s*(\d{2})\.(\d{2})\.(\d{4})", text)
    if not m:
        return None, None
    d1, m1, y1, d2, m2, y2 = map(int, m.groups())
    return date(y1, m1, d1), date(y2, m2, d2)


class AuchanAdapter(Adapter):
    store_id = "auchan"
    store_name = "Auchan"
    _reader = None

    # ---------- przeglądarka ----------
    async def _collect(self, max_leaflets: int):
        from playwright.async_api import async_playwright
        leaflets = []
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            ctx = await browser.new_context(locale="pl-PL", viewport={"width": 1280, "height": 1800})
            pg = await ctx.new_page()
            await pg.goto(LIST_URL, wait_until="networkidle", timeout=90000)
            await pg.wait_for_timeout(2500)
            items = await pg.eval_on_selector_all(
                'a[href*="/pl/gazetka/"]',
                'els=>els.map(e=>[e.getAttribute("href"), (e.closest("div,li,article")||e).innerText.replace(/\\s+/g," ")])')
            seen = set()
            for href, txt in items:
                if not href or href in seen or "katalog-zabawki" in href:
                    continue
                seen.add(href)
                vf, vt = _dates(txt)
                leaflets.append({"url": "https://www.auchan.pl" + href if href.startswith("/") else href,
                                 "title": txt[:120], "valid_from": vf, "valid_to": vt})
            leaflets = leaflets[:max_leaflets]
            for lf in leaflets:
                await pg.goto(lf["url"], wait_until="networkidle", timeout=90000)
                await pg.wait_for_timeout(2000)
                for sel in ['button:has-text("Kontynuuj bez akceptacji")', 'button:has-text("Odrzucam wszystkie")']:
                    try:
                        await pg.locator(sel).first.click(timeout=2500)
                        break
                    except Exception:
                        pass
                await pg.keyboard.press("Escape")
                await pg.wait_for_timeout(600)
                try:  # bramka wiekowa — za zgodą właścicielki (patrz opis modułu)
                    await pg.get_by_role("button", name=re.compile(r"^\s*TAK\s*$", re.I)).first.click(timeout=6000)
                except Exception:
                    pass
                await pg.wait_for_timeout(3000)
                body = await pg.inner_text("body")
                m = re.search(r"\b1\s*/\s*(\d+)\b", body)
                total = int(m.group(1)) if m else 60
                urls: list[str] = []
                for _ in range(total + 2):
                    for u in await pg.eval_on_selector_all(
                            "img", "els=>els.filter(e=>e.naturalWidth>800).map(e=>(e.currentSrc||e.src))"):
                        if "cms-content" in u and u.startswith("https://") and u not in urls:
                            urls.append(u)
                    try:
                        await pg.get_by_role("button", name="Następny obraz").first.click(timeout=3000)
                        await pg.wait_for_timeout(700)
                    except Exception:
                        break
                lf["pages"] = urls
            await browser.close()
        return leaflets

    # ---------- OCR ----------
    def _ocr(self, img_bytes: bytes):
        import numpy as np
        from PIL import Image
        from ..extract import OBox
        if AuchanAdapter._reader is None:
            import easyocr
            AuchanAdapter._reader = easyocr.Reader(["pl", "en"], gpu=False, verbose=False)
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        res = AuchanAdapter._reader.readtext(np.array(im))
        return [OBox(float(b[0][0]), float(b[0][1]), float(b[2][0]), float(b[2][1]), t, float(c)) for b, t, c in res], im

    def fetch(self) -> AdapterResult:
        import asyncio
        from ..extract import OBox, auchan_badge_offers, auchan_offers_from_boxes, auchan_section_dates
        res = AdapterResult(store=self.store_name, status="ok")
        today = today_warsaw()
        started = time.monotonic()
        budget = float(self.config.get("time_budget_min", 40)) * 60
        leaflets = asyncio.run(self._collect(int(self.config.get("max_leaflets", 3))))
        if not leaflets or not any(lf.get("pages") for lf in leaflets):
            # strona auchan.pl nie wczytała się (np. 18.12.2026: plik aplikacji zwracał błąd 502) —
            # zgłaszamy błąd zamiast „0 ofert”, żeby było to widać w „Status sklepów”
            res.status = "error"
            res.error_summary = "Strona gazetek Auchan nie wczytała się — spróbujemy przy kolejnej aktualizacji."
            return res
        cache = _Cache(os.path.join(self.cache_dir, "auchan.json") if self.cache_dir else None)
        keep, pending = set(), 0
        for lf in leaflets:
            vf, vt = lf["valid_from"], lf["valid_to"]
            res.leaflets.append({"url": lf["url"], "title": lf["title"], "pages": len(lf.get("pages", [])),
                                 "valid_from": str(vf), "valid_to": str(vt)})
            if vt and vt < today:
                continue
            for i, u in enumerate(lf.get("pages", []), start=1):
                key = "v1:" + hashlib.sha1(u.encode()).hexdigest()
                keep.add(key)
                c = cache.get(key)
                im = None
                if c is None:
                    if time.monotonic() - started > budget:
                        pending += 1
                        continue
                    boxes, im = self._ocr(self.session.get(u).content)
                    c = {"w": im.width, "h": im.height,
                         "boxes": [[round(b.x0), round(b.y0), round(b.x1), round(b.y1), b.text, round(b.conf, 2)] for b in boxes]}
                    cache.set(key, c)
                boxes = [OBox(*b) for b in c["boxes"]]
                tiles = auchan_badge_offers(boxes, c["w"], c["h"])   # układ od 17.12.2026 (znaczek „2+1 GRATIS”)
                seen_names = {t["name"].lower() for t in tiles}
                tiles += [t for t in auchan_offers_from_boxes(boxes, c["w"], c["h"]) if t["name"].lower() not in seen_names]
                for t in tiles:
                    t["name"] = re.sub(r"(?<=[a-ząćęłńóśźż])q(?=[a-ząćęłńóśźż])", "ą", t["name"])  # OCR: „kqpieli” -> „kąpieli”
                    sf, st = auchan_section_dates(boxes, t["x"], t["y"], c["w"], (vt or today).year)
                    ofrom, oto = (sf or vf), (st or vt)
                    if not oto or oto < today:
                        continue
                    ckey = f"{u}|{t['bbox']}"
                    img_rel = crop_exists("auchan", ckey)
                    if img_rel is None:
                        try:
                            if im is None:
                                from PIL import Image
                                im = Image.open(io.BytesIO(self.session.get(u).content)).convert("RGB")
                            img_rel = save_crop("auchan", ckey, im.crop(tuple(t["bbox"])))
                        except Exception:
                            img_rel = None
                    promo = Promo(t["paid"], t["free"], t["evidence"][:60], second_price_grosz=t.get("second_price"),
                                  discount_pct=t.get("discount_pct"))
                    res.offers.append(RawOffer(
                        store="Auchan", product_name_pl=t["name"], promo=promo, valid_from=ofrom, valid_to=oto,
                        source_url=lf["url"], evidence_text=t["evidence"], source_type="official_ocr",
                        confidence=0.65, category=guess_category(t["name"]), pack_size=t.get("pack"),
                        regular_unit_grosz=to_grosz(t["regular"]) if t["regular"] else None,
                        leaflet_id=lf["url"].rsplit("/", 1)[-1], page_number=i, image_url=img_rel,
                        region="PL (gazetka ogólnopolska; hipermarkety/supermarkety wg tytułu)",
                        extra_conditions="najtańszy produkt gratis" if t["cheapest_free"] else ""))
        if pending:
            res.status = "partial"
            res.error_summary = f"Odczytano część stron; pozostało {pending} — dokończenie w kolejnym przebiegu."
        cache.save(keep)
        return res
