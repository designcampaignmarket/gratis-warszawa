"""Ekstrakcja tekstu z gazetek: tekst PDF (PyMuPDF) i OCR obrazów (Tesseract pol+eng).

Zachowujemy współrzędne bloków tekstu. Nazwę, cenę i warunki łączymy
wyłącznie w obrębie jednego bloku/klastra wokół słowa „gratis”.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

from .normalize import clean_text, parse_promo


@dataclass
class Block:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


def pdf_page_blocks(pdf_bytes: bytes) -> list[list[Block]]:
    """Lista stron, każda z blokami tekstu (pusta lista, gdy brak warstwy tekstu)."""
    import pymupdf  # import leniwy — tylko gdy potrzebny

    pages: list[list[Block]] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            blocks = []
            for b in page.get_text("blocks"):
                x0, y0, x1, y1, txt = b[0], b[1], b[2], b[3], b[4]
                t = clean_text(txt)
                if t:
                    blocks.append(Block(x0, y0, x1, y1, t))
            pages.append(blocks)
    return pages


def preprocess_image(img):
    """Skalowanie, skala szarości, kontrast — przed OCR."""
    from PIL import ImageOps, ImageEnhance

    img = img.convert("L")
    if img.width < 1600:
        ratio = 1600 / img.width
        img = img.resize((int(img.width * ratio), int(img.height * ratio)))
    img = ImageOps.autocontrast(img)
    img = ImageEnhance.Sharpness(img).enhance(1.5)
    return img


def ocr_blocks(image_bytes: bytes, lang: str = "pol+eng") -> list[Block]:
    """OCR na poziomie bloków (Tesseract), z zachowaniem współrzędnych."""
    import pytesseract
    from PIL import Image

    img = preprocess_image(Image.open(io.BytesIO(image_bytes)))
    data = pytesseract.image_to_data(img, lang=lang, config="--psm 11", output_type=pytesseract.Output.DICT)
    groups: dict[tuple, list[int]] = {}
    for i, word in enumerate(data["text"]):
        if not word.strip() or float(data["conf"][i]) < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i])
        groups.setdefault(key, []).append(i)
    blocks = []
    for idxs in groups.values():
        words = [data["text"][i] for i in idxs]
        x0 = min(data["left"][i] for i in idxs)
        y0 = min(data["top"][i] for i in idxs)
        x1 = max(data["left"][i] + data["width"][i] for i in idxs)
        y1 = max(data["top"][i] + data["height"][i] for i in idxs)
        conf = [float(data["conf"][i]) for i in idxs]
        t = clean_text(" ".join(words))
        if t:
            b = Block(x0, y0, x1, y1, t)
            b.conf = sum(conf) / len(conf)  # type: ignore[attr-defined]
            blocks.append(b)
    return blocks


def promo_clusters(blocks: list[Block], radius: float) -> list[dict]:
    """Dla każdego bloku z rozpoznaną promocją N+M gratis zbiera bloki
    w promieniu `radius` (ten sam „kafelek” gazetki)."""
    out = []
    for b in blocks:
        promo = parse_promo(b.text)
        if not promo:
            continue
        near = [o for o in blocks if abs(o.cx - b.cx) <= radius and abs(o.cy - b.cy) <= radius * 1.2]
        near.sort(key=lambda o: (o.y0, o.x0))
        text = " | ".join(o.text for o in near)
        prices = re.findall(r"(?<!\d)(\d{1,3}[,.]\d{2})(?!\d)", text)
        out.append({"promo": promo, "anchor": b.text, "context": text[:600], "prices": prices,
                    "bbox": [round(b.x0), round(b.y0), round(b.x1), round(b.y1)]})
    return out
