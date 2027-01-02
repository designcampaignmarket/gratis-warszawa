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


# --------------------------------------------------------------------------
# Lidl: blok opisu produktu ma stały format
#   „<Nazwa> <gramatura> Cena poza promocją: 4,99/opak. Cena za 1 opak. przy zakupie 2 opak.: 2,49/opak.”
# --------------------------------------------------------------------------

LIDL_DESC = re.compile(r"cena poza promocją\s*:\s*(\d{1,4},\d{2})\s*/\s*(opak|szt|pusz|but|kg|zestaw)", re.I)
LIDL_DATES = re.compile(r"od\s+(?:pon|wt|śr|czw|pt|sob|ndz)\.?,?\s*\d{1,2}\.\d{1,2}.{0,25}?do\s+(?:pon|wt|śr|czw|pt|sob|ndz)\.?,?\s*\d{1,2}\.\d{1,2}(?:\.\d{4})?", re.I)


def _dist(a: Block, b: Block) -> float:
    return ((a.cx - b.cx) ** 2 + (a.cy - b.cy) ** 2) ** 0.5


LIDL_OLD = re.compile(r"(cena przed obniżką|najniższa cena z 30 dni)[^:]{0,60}:\s*(?:1\s*(?:kg|l|szt\.?|opak\.?)\s*=\s*)?(\d{1,4},\d{2})", re.I)
LIDL_PCT = re.compile(r"^\s*[-–]\s?(\d{2})\s?%\s*$")


def lidl_discounts_from_blocks(blocks: list[Block], radius: float = 260) -> list[dict]:
    """Rabat ≥ 50% na produkt: znaczek „-50%” + najbliższy opis z „cena przed obniżką: X”."""
    from .normalize import MULTI_EXCLUDE, Promo, DISCOUNT_MIN_PCT
    out = []
    for a in blocks:
        m = LIDL_PCT.match(a.text)
        if not m or int(m.group(1)) < DISCOUNT_MIN_PCT:
            continue
        pct = int(m.group(1))
        cands = []
        for b in blocks:
            if b is a or _dist(a, b) > radius:
                continue
            mo = LIDL_OLD.search(b.text)
            if not mo:
                continue
            cands.append((_dist(a, b), b, mo))
        dates = None
        dc = [(_dist(a, b), b) for b in blocks if LIDL_DATES.search(b.text) and _dist(a, b) <= radius * 1.5]
        if dc:
            dates = LIDL_DATES.search(min(dc, key=lambda x: x[0])[1].text).group(0)
        if not cands:
            continue
        dist, d, mo = min(cands, key=lambda x: x[0])
        if MULTI_EXCLUDE.search(d.text):
            continue  # najbliższy opis dotyczy zakupu wielu sztuk / drugiego produktu
        name = clean_text(d.text[: min([i for i in (d.text.find("*"), mo.start()) if i >= 0])])
        name = re.sub(r"^(supercena|nowość|tylko w lidlu)\s*", "", name, flags=re.I).strip(" ,.-|")
        prev = next((o for o in out if o["desc"] is d.text), None)
        if prev is not None:
            if prev["_dist"] <= dist:
                continue
            out.remove(prev)
        out.append({"_dist": dist, "promo": Promo(1, 0, a.text, discount_pct=pct), "name": name or None, "regular": mo.group(2),
                    "unit": None, "dates_text": dates, "anchor": a.text, "desc": d.text,
                    "evidence": f"{a.text} | {d.text}",
                    "bbox": [min(a.x0, d.x0), min(a.y0, d.y0), max(a.x1, d.x1), max(a.y1, d.y1)]})
    return out


def lidl_offers_from_blocks(blocks: list[Block], radius: float = 260) -> list[dict]:
    """Zwraca dopasowania {promo, name, regular, dates_text, anchor, desc, evidence}.
    Opis wybierany jest jako NAJBLIŻSZY blok z „Cena poza promocją:”; odrzucamy opisy
    zwykłych obniżek („cena przed obniżką”) i niespójne („przy zakupie K” ≠ N+M).
    Brak pewnego opisu -> pozycja bez nazwy (trafia do weryfikacji)."""
    from .normalize import parse_second_for
    out = lidl_discounts_from_blocks(blocks, radius)
    for a in blocks:
        promo = parse_promo(a.text) or parse_second_for(a.text)
        if not promo:
            continue
        cands = []
        for b in blocks:
            if b is a or _dist(a, b) > radius:
                continue
            m = LIDL_DESC.search(b.text)
            if not m or re.search(r"cena przed obniżką", b.text, re.I):
                continue
            k = re.search(r"przy zakupie\s+(\d+)", b.text, re.I)
            if k and int(k.group(1)) != promo.paid_qty + promo.free_qty:
                continue
            cands.append((_dist(a, b), b, m))
        dates = None
        dcands = [(_dist(a, b), b) for b in blocks if LIDL_DATES.search(b.text) and _dist(a, b) <= radius * 1.5]
        if LIDL_DATES.search(a.text):
            dates = LIDL_DATES.search(a.text).group(0)
        elif dcands:
            dates = LIDL_DATES.search(min(dcands, key=lambda x: x[0])[1].text).group(0)
        if not cands:
            out.append({"promo": promo, "name": None, "regular": None, "dates_text": dates, "anchor": a.text,
                        "desc": None, "evidence": a.text})
            continue
        _, d, m = min(cands, key=lambda x: x[0])
        name = clean_text(d.text[: m.start()])
        name = re.sub(r"^(supercena|nowość|tylko w lidlu)\s*", "", name, flags=re.I)
        name = re.sub(r"\*.*$", "", name).strip(" ,.-|")
        out.append({"promo": promo, "name": name or None, "regular": m.group(1), "unit": m.group(2),
                    "dates_text": dates, "anchor": a.text, "desc": d.text,
                    "evidence": f"{a.text} | {d.text}",
                    "bbox": [min(a.x0, d.x0), min(a.y0, d.y0), max(a.x1, d.x1), max(a.y1, d.y1)]})
    return out


# --------------------------------------------------------------------------
# Biedronka: OCR (EasyOCR) stron gazetki -> kafelki „N+N GRATIS”
# Układ kafelka: żółty znaczek „N+N” + „GRATIS”; nazwa pod znaczkiem (WIELKIMI
# LITERAMI) albo nagłówek „WSZYSTKIE …” na prawo od znaczka; niżej
# „Cena za 1 szt. poza promocją: X,XX”, „Limit dzienny N szt. gratis na kartę MB”.
# --------------------------------------------------------------------------

BADGE_RE = re.compile(r"^\s*(\d{1,2})\s*[+]\s*(\d{1,2}|[\]|lI])\s*\*?\s*$")
BADGE_INLINE_RE = re.compile(r"(\d{1,2})\s*\+\s*(\d{1,2})\s*\*?\s*grat", re.I)
PRICE_RE = re.compile(r"(?<![\d,])(\d{1,3}[,.]\d{2})(?![\d])")
STOP_WORDS = re.compile(r"(cena|limit|oferta|rabat|miesz|dowoln|najta|tańsz|tansz|produkt|gratis|grat|z karta|z kartą|apk|moja|"
                        r"rabat|każd|kazd|poza|promoc|przed obni|szt\.|^\W*$)", re.I)


@dataclass
class OBox:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    conf: float = 1.0

    @property
    def h(self):
        return self.y1 - self.y0


def _fix_badge(t: str) -> str:
    t = t.replace("]", "1").replace("|", "1").replace("I", "1").replace("l", "1").replace(" ", "")
    return t


def _is_upper_name(t: str) -> bool:
    letters = [c for c in t if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) / len(letters) >= 0.7


def _aligned_group(cands: list[OBox], max_gap_factor: float = 1.8) -> list[OBox]:
    """Pierwszy blok linii wyrównanych do lewej, idących jedna pod drugą."""
    if not cands:
        return []
    cands = sorted(cands, key=lambda o: o.y0)
    grp = [cands[0]]
    for o in cands[1:]:
        last = grp[-1]
        if abs(o.x0 - grp[0].x0) <= 22 and 0 <= o.y0 - last.y0 <= max_gap_factor * max(last.h, 14):
            grp.append(o)
        elif o.y0 - last.y0 > max_gap_factor * max(last.h, 14):
            break
    return grp


JUNK_NAME = re.compile(r"^(dowo|dowoz|drugi\s*za|teraz|z\s*kart|zkart|poniedzia|wtorek|środa|sroda|czwartek|piątek|"
                       r"sobota|niedziela|tylko|\d+\s*%|miesz|limit|cena|super\s*cena|nowość|hit\b)", re.I)


def plausible_name(name: str) -> bool:
    """Odrzuca przekłamania OCR i fragmenty dekoracji zamiast nazwy produktu."""
    n = name.strip()
    if not n or not n[0].isalpha() or JUNK_NAME.search(n):
        return False
    words = re.findall(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]{2,}", n)
    if len(words) < 2:
        return len(words) == 1 and len(words[0]) >= 6 and words[0].upper() != "WSZYSTKIE"
    if words[0].upper() == "WSZYSTKIE" and len(words) < 3 and len(words[-1]) < 4:
        return False
    return True


def _tile_bbox(boxes, g, top, y_end, lim_box, page_w, page_h):
    """Prostokąt kafelka do wycinka: od znaczka do linii „Limit…”, w prawo do sąsiedniego znaczka."""
    big = 0.025 * page_h
    x0 = max(0, g.x0 - 0.04 * page_w)
    x1 = g.x0 + 0.42 * page_w
    y0 = max(0, top - 0.035 * page_h)
    # dół
    if lim_box is not None:
        y1 = lim_box.y1 + 0.012 * page_h
    else:
        below = [o for o in boxes if o.h >= big and o.y0 > g.y1 + 0.05 * page_h and o.x1 > x0 and o.x0 < x1 and o is not g]
        y1 = min([o.y0 - 0.06 * page_h for o in below], default=y_end + 0.03 * page_h)
        y1 = min(y1, g.y1 + 0.22 * page_h)
    # prawo: najbliższy duży element (znaczek innej promocji) obok
    right = [o for o in boxes if o.h >= big and o.x0 > g.x1 + 0.08 * page_w and o.y1 > y0 and o.y0 < y1 and o is not g]
    if right:
        x1 = min(x1, min(o.x0 for o in right) - 0.015 * page_w)
    return [int(max(0, x0)), int(max(0, y0)), int(min(page_w, max(x1, g.x1 + 0.1 * page_w))), int(min(page_h, max(y1, g.y1 + 0.05 * page_h)))]


BIED_DESC = re.compile(r"^[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{2,}[a-ząćęłńóśźż\s,'’.\-]*")
BIED_DESC_JUNK = re.compile(r"^(limit|cena|najta|tańsz|tansz|miesz|dowol|oferta|kup|przy|każd|kazd|teraz|tylko|od\b|do\b|"
                            r"codzien|biedronk|super|nowo|hit|zobacz|sprawd|aplik|karta|moja|wybran|różne|rozne)", re.I)
UP_STOP = re.compile(STOP_WORDS.pattern.replace("produkt|", ""), re.I)
PACK_ONLY = re.compile(r"^\s*\d+([.,]\d+)?\s?(ml|g|l|kg|szt\.?)\s*$", re.I)


def _bied_fallback_name(cell, g, top, page_w, page_h):
    """Nazwa, gdy pod znaczkiem nie ma nagłówka WIELKIMI LITERAMI.

    1) nagłówek WIELKIMI LITERAMI nad znaczkiem / obok niego („SOK JABŁKOWY | RIVIVA 1L”),
    2) opis drobnym drukiem z gramaturą („Śledzik na raz Lisner; 100g”) — napisy z opakowań
       na zdjęciach (bez gramatury) są pomijane.
    """
    good = [o for o in cell if o.conf >= 0.3]
    ups = [o for o in good if o.conf >= 0.5 and _is_upper_name(o.text) and o.y0 <= g.y1 + 0.01 * page_h
           and o.h < 0.035 * page_h and not UP_STOP.search(o.text)
           and not re.search(r"rodzaj|\b(od|do)\b\s*\d|taniej|%|^\W*(e|em|mo|moj)\W|produkty?\s*grat|^\W*polsk",
                             o.text, re.I)
           and not JUNK_NAME.search(clean_text(o.text)) and len(re.sub(r"\W", "", o.text)) >= 4]
    upper_name = None
    grp = _aligned_group(ups, 2.2)
    if grp:
        name = re.sub(r"\*+", "", " ".join(clean_text(o.text) for o in grp))
        name = re.sub(r"\s+([,;:])", r"\1", re.sub(r"\s+", " ", name)).strip(" ,;:|")
        if re.fullmatch(r"WSZYSTKIE|PRODUKTY|WSZYSTKIE PRODUKTY", name):
            name = ""
        if plausible_name(name) and len(name) >= 6:
            if len(name.split()) >= 2:
                return name
            upper_name = name  # pojedynczy wyraz (np. „STRONG”) — wolimy opis z gramaturą, jeśli jest
    desc = [o for o in good if BIED_DESC.match(clean_text(o.text)) and not BIED_DESC_JUNK.match(clean_text(o.text))
            and not STOP_WORDS.search(o.text) and len(re.findall(r"[a-ząćęłńóśźż]", o.text)) >= 4
            and o.h < 0.03 * page_h]
    for first in sorted(desc, key=lambda o: o.y0):
        parts = [clean_text(first.text)]
        nxt = [o for o in good if o is not first and abs(o.x0 - first.x0) <= 25
               and 0 < o.y0 - first.y0 <= 1.9 * max(first.h, 14)
               and not STOP_WORDS.search(o.text) and not BIED_DESC_JUNK.match(clean_text(o.text))
               and not PRICE_RE.search(o.text.replace(" ", ""))]
        if nxt:
            parts.append(clean_text(min(nxt, key=lambda o: o.y0).text))
        name = re.sub(r"\s+", " ", " ".join(parts)).strip(" ,;:|")
        if re.search(r"\d\s?(g|ml|l|kg)\b|\d+x\d|rolk|na wagę|szt", name, re.I) and plausible_name(name):
            return re.sub(r"\s*(przed\s*obni\S*|/).*$", "", name).strip(" ,;:")
    return upper_name

def _bied_tile(boxes, g, top, page_w, page_h, min_h):
    """Szczegóły kafelka Biedronki od kotwicy g (słowo „GRATIS” albo „DRUGI ZA”)."""
    # granice kafelka: kolumna znaczka; dół = następny znaczek „GRATIS” poniżej albo +30% strony
    x_lo, x_hi = g.x0 - 0.04 * page_w, g.x0 + 0.33 * page_w
    y_end = g.y1 + 0.28 * page_h
    for o in boxes:
        if o is not g and abs(o.x0 - g.x0) < 0.1 * page_w and g.y1 < o.y0 < y_end + 0.2 * page_h and (
                (re.search(r"gr?at[i1l]s", o.text, re.I) and o.h >= min_h)
                or (re.search(r"drug[il1]\s*z[a@]", o.text, re.I) and o.h >= 0.6 * min_h and len(o.text) <= 14)):
            y_end = min(y_end, o.y0 - (2.2 * o.h if re.search(r"grat", o.text, re.I) else 0.05 * page_h))
    cell = [o for o in boxes if x_lo <= o.x0 <= x_hi and top - 0.035 * page_h <= o.y0 <= y_end
            and (o.x1 - o.x0) < 0.45 * page_w]
    good = [o for o in cell if o.conf >= 0.3]
    # nazwa pod znaczkiem
    below = [o for o in good if o.y0 > g.y1 - 2 and o.x0 <= g.x0 + 0.06 * page_w
             and (_is_upper_name(o.text) or re.fullmatch(r"\s*\d+\s?(ML|G|L|KG|SZT\.?)\s*", o.text, re.I))
             and not STOP_WORDS.search(o.text) and not re.search(r"rodzaj|\b(od|do)\b\s*\d", o.text, re.I)]
    name_parts = [clean_text(o.text) for o in _aligned_group(below)]
    if len(name_parts) == 1 and len(name_parts[0]) <= 5:
        name_parts = []  # pojedynczy krótki wyraz to zwykle przekłamanie logo
    # nagłówek na prawo od znaczka („WSZYSTKIE …”)
    right = [o for o in good if o.x0 > g.x1 - 10 and top - 0.035 * page_h <= o.y0 <= g.y1
             and _is_upper_name(o.text) and not STOP_WORDS.search(o.text)]
    header = [clean_text(o.text) for o in _aligned_group(right)]
    if header and header[0].upper().startswith("WSZYST") and len(" ".join(header).split()) >= 2:
        name = " ".join(header)
    elif name_parts:
        name = " ".join(name_parts)
    else:
        name = None  # nagłówek bez „WSZYSTKIE” bywa elementem dekoracji — nie zgadujemy
    if name and not plausible_name(name):
        name = None
    if name is None:
        name = _bied_fallback_name(cell, g, top, page_w, page_h)
    cell_text = " | ".join(clean_text(o.text) for o in sorted(cell, key=lambda o: (round(o.y0 / 12), o.x0)))
    lim_box = next((o for o in cell if re.search(r"limit", o.text, re.I) and o.y0 > g.y1), None)
    y_lim = lim_box.y0 if lim_box else y_end
    prices = [o for o in cell if PRICE_RE.search(o.text) and g.y1 < o.y0 < y_lim + 5
              and not re.search(r"\b(od|do)\b|\d[.,]\d{1,2}\s*[-–]", o.text, re.I) and o.x0 <= g.x0 + 0.2 * page_w
              and o.h < 0.03 * page_h]
    regular = PRICE_RE.search(min(prices, key=lambda o: o.y0).text).group(1).replace(".", ",") if prices else None
    if regular is None:
        # „Cena za 1 szt. poza promocją: 4,99” — OCR często: „Cenaza Iszt.”, „pozapromocja:”
        labels = [o for o in cell if re.search(r"cena\s*za\s*[1il]\s*(szt|opak)|poza\s*promoc", o.text, re.I)]
        cand = []
        for lab in labels:
            for o in cell:
                mp = PRICE_RE.search(o.text)
                if not mp or "/" in o.text or re.search(r"\b(od|do)\b|z\s*30", o.text, re.I) or o.h >= 0.03 * page_h:
                    continue
                dy = abs((o.y0 + o.y1) / 2 - (lab.y0 + lab.y1) / 2)
                dx = max(0.0, o.x0 - lab.x1, lab.x0 - o.x1)
                if dy <= 3.5 * max(lab.h, 12) and dx <= 0.12 * page_w:
                    cand.append((dy + dx, mp.group(1)))
        if cand:
            regular = min(cand)[1].replace(".", ",")
    after = " | ".join(clean_text(o.text) for o in sorted(cell, key=lambda o: o.y0) if o.y0 > g.y0)
    lim = re.search(r"limit\s*dzienny\s*(\d+)\s*(szt|opak)", after, re.I)
    return {"name": name, "regular": regular,
            "limit": f"{lim.group(1)} {lim.group(2)}. dziennie" if lim else None,
            "cheapest_free": bool(re.search(r"najta|tańsz|tansz", after, re.I)),
            "cell_text": cell_text, "after": after,
            "bbox": _tile_bbox(boxes, g, top, y_end, lim_box, page_w, page_h)}


def biedronka_offers_from_boxes(boxes: list[OBox], page_w: float, page_h: float, read_badge=None,
                                read_digits=None) -> list[dict]:
    """Kafelki „N+M GRATIS” ze strony Biedronki.

    Kotwicą jest DUŻE słowo „GRATIS” ze znaczka. Liczby N+M odczytujemy z pola nad nim
    (`read_badge(x0, y0, x1, y1)` — ponowny OCR wycinka z listą znaków 0-9+), a gdy go
    nie ma — z rozpoznanego tekstu. Zwraca {paid, free, name, regular, limit, cheapest_free, evidence}.
    """
    out = []
    min_h = 0.017 * page_h
    for g in boxes:
        if not re.search(r"gr?at[i1l]s", g.text, re.I) or g.h < min_h:
            continue
        bw = g.x1 - g.x0
        bx0, by0, bx1, by1 = g.x0 - 0.1 * bw, g.y0 - 1.6 * g.h, g.x1 + 0.1 * bw, g.y0 + 0.1 * g.h
        badge_txt = None
        m = BADGE_INLINE_RE.search(g.text)
        if m:
            badge_txt = f"{m.group(1)}+{m.group(2)}"
        if badge_txt is None and read_badge is not None:
            badge_txt = read_badge(int(bx0), int(by0), int(bx1), int(by1))
        if badge_txt is None or not BADGE_RE.match(_fix_badge(badge_txt or "")):
            above = [o for o in boxes if o is not g and o.y1 <= g.y0 + 0.3 * g.h and o.y0 >= by0 - g.h * 0.3
                     and o.x0 <= g.x1 and o.x1 >= g.x0]
            badge_txt = next((clean_text(o.text) for o in above if BADGE_RE.match(_fix_badge(clean_text(o.text)))), None)
        m = BADGE_RE.match(_fix_badge(badge_txt or ""))
        if not m or not m.group(2).isdigit():
            continue
        paid, free = int(m.group(1)), int(m.group(2))
        if not (1 <= paid <= 9 and 1 <= free <= 9):
            continue
        top = by0
        d = _bied_tile(boxes, g, top, page_w, page_h, min_h)
        out.append({
            "paid": paid, "free": free, "name": d["name"], "regular": d["regular"], "limit": d["limit"],
            "cheapest_free": d["cheapest_free"], "evidence": f"{paid}+{free} GRATIS | " + d["cell_text"][:350],
            "bbox": d["bbox"],
        })
    # „DRUGI ZA 1 ZŁ”: kotwica „DRUGI ZA”, pod nią duże „1 zł”; nazwa jak w kafelku gratis
    for g in boxes:
        if not re.search(r"drug[il1]\s*z[a@]", g.text, re.I) or g.h < 0.6 * min_h or len(clean_text(g.text)) > 14:
            continue
        under = [o for o in boxes if o is not g and g.y1 - 5 <= o.y0 <= g.y1 + 3.5 * g.h and o.x0 < g.x1 and o.x1 > g.x0]
        d = _bied_tile(boxes, g, g.y0, page_w, page_h, min_h)
        one_big = any(re.fullmatch(r"\s*1\s*(z[łl1]?)?\s*", clean_text(o.text), re.I) for o in under)
        one_text = re.search(r"za\s*1(?![,.\d])\s*z[łl1]", d["after"], re.I)
        other_price = any(re.fullmatch(r"\s*([2-9]|\d{2})\s*(z[łl1]?)?\s*", clean_text(o.text), re.I) for o in under)
        if not (one_big or one_text or other_price) and read_digits is not None:
            gw = g.x1 - g.x0
            dig = read_digits(int(g.x0 - 0.15 * gw), int(g.y1), int(g.x1 + 0.15 * gw), int(g.y1 + 3.2 * g.h))
            dig = re.sub(r"\D", "", dig or "")
            one_big, other_price = dig == "1", bool(dig) and dig != "1"
        if not (one_big or one_text) or (other_price and not one_text):
            continue
        out.append({
            "paid": 1, "free": 1, "second_price": 100, "name": d["name"], "regular": d["regular"],
            "limit": d["limit"], "cheapest_free": False,
            "evidence": "DRUGI ZA 1 ZŁ | " + d["cell_text"][:350], "bbox": d["bbox"],
        })
    # rabat ≥ 50% na produkt: duży znaczek „-50%” / „60% TANIEJ”; NIE „drugi 50% taniej”
    from .normalize import DISCOUNT_MIN_PCT, MULTI_EXCLUDE
    for g in boxes:
        m = re.match(r"^\s*[-–]?\s?(\d{2})\s?%(\s*taniej)?\s*$", clean_text(g.text), re.I)
        if not m or g.h < min_h or int(m.group(1)) < DISCOUNT_MIN_PCT or int(m.group(1)) > 95:
            continue
        d = _bied_tile(boxes, g, g.y0, page_w, page_h, min_h)
        near_top = " ".join(clean_text(o.text) for o in boxes
                            if abs(o.x0 - g.x0) < 0.12 * page_w and g.y0 - 0.06 * page_h <= o.y0 <= g.y1 + 0.04 * page_h)
        if MULTI_EXCLUDE.search(near_top) or MULTI_EXCLUDE.search(d["after"][:200]) or re.search(r"\bdo\b", near_top, re.I):
            continue
        out.append({
            "paid": 1, "free": 0, "discount_pct": int(m.group(1)), "name": d["name"], "regular": None,
            "limit": d["limit"], "cheapest_free": False,
            "evidence": f"-{m.group(1)}% | " + d["cell_text"][:350], "bbox": d["bbox"],
        })
    return out


PAGE_DATE_PATTERNS = [
    (re.compile(r"tylko\s+w?\s*(?:poniedzia\w*|wtor\w*|środ\w*|czwart\w*|piąt\w*|sobot\w*|niedziel\w*)?\s*(\d{1,2})[.,](\d{1,2})(?![.,\-–]\s*\d)", re.I), "single"),
    (re.compile(r"(\d{1,2})[.,](\d{1,2})\s*[-–]\s*(\d{1,2})[.,](\d{1,2})"), "range"),
]


def _near(ref, m: int, d: int):
    """Data d.m w roku najbliższym dacie odniesienia (grudzień/styczeń na przełomie roku)."""
    from datetime import date as _d
    best = None
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try:
            c = _d(y, m, d)
        except ValueError:
            continue
        if best is None or abs((c - ref).days) < abs((best - ref).days):
            best = c
    return best


def page_dates(text: str, ref):
    """Daty z nagłówka strony Biedronki: „TYLKO W PONIEDZIAŁEK 30.11”, „30.12-2.01”.

    ref: data startu gazetki (albo rok — wtedy 1 lipca tego roku). Rok każdej daty to ten,
    w którym leży najbliżej startu gazetki: „30.12-2.01” z gazetki od 29.12.2026 ->
    30.12.2026–2.01.2027 (przed 2.01.2027 wychodziło 30.12.2025–2.01.2026 i oferty znikały).
    """
    from datetime import date as _d
    if isinstance(ref, int):
        ref = _d(ref, 7, 1)
    t = clean_text(text)
    m = PAGE_DATE_PATTERNS[1][0].search(t)
    if m:
        d1, m1, d2, m2 = map(int, m.groups())
        a = _near(ref, m1, d1)
        if a:
            b = _near(a, m2, d2)
            if b and b < a:
                try:
                    b = b.replace(year=b.year + 1)
                except ValueError:
                    b = None
            if b:
                return a, b
    m = PAGE_DATE_PATTERNS[0][0].search(t)
    if m:
        d = _near(ref, int(m.group(2)), int(m.group(1)))
        if d:
            return d, d
    return None, None


# --------------------------------------------------------------------------
# Auchan: OCR stron gazetki. Opis produktu (pogrubiona nazwa + gramatura + „cena za 1 szt. – X zł”)
# stoi pod dużą ceną promocyjną. Znaczek „2+1 GRATIS” bywa nieczytelny dla OCR (pionowy napis),
# więc typ promocji ustalamy z tekstu („trzeci najtańszy produkt gratis”) albo z RACHUNKU:
# cena promocyjna za sztukę × K == cena regularna × N  (np. 6,65 × 3 = 9,98 × 2 → 2+1 GRATIS).
# Dzięki temu „1+1 za 1 zł” (8,49 × 2 ≠ 15,98 × 1) NIE zostaje uznane za gratis.
# --------------------------------------------------------------------------

AU_NAME_BAD = re.compile(r"(cena|ceno|przy z|rodzaj|wybran|najni|taniej|miksuj|dowolnie|oferta|regulamin|szt\.|opak|\d+\s?(g|ml|l|kg)\b|%|zł)", re.I)
AU_DESC_HINT = re.compile(r"(rodzaj|wybran|\d+\s?(g|ml|l|kg|szt\.?|rolek)\b|cena)", re.I)
AU_REG = re.compile(r"c[ce]n[ao]\s*z[a0o]\s*[1l\]]\s*(?:s[z2]t|[oc]p[ao]k|[oc]puk|op)\.?[^\d]{0,8}(\d{1,3}[,.]\d{2})", re.I)
AU_K = re.compile(r"przy\s*z[ao]ku?p[il1]e\s*(\d{1,2})", re.I)


def _name_like(t: str) -> bool:
    t = clean_text(t)
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 4 or not t[:1].isalpha() or not t[:1].isupper():
        return False
    lower = sum(c.islower() for c in letters) / len(letters)
    return lower >= 0.4 and not AU_NAME_BAD.search(t)


def auchan_offers_from_boxes(boxes: list[OBox], page_w: float, page_h: float) -> list[dict]:
    out, used = [], set()
    good = [b for b in boxes if b.conf >= 0.2]
    for n in good:
        if id(n) in used or n.conf < 0.5 or not _name_like(n.text):
            continue
        # linie opisu wyrównane do lewej pod nazwą
        col = sorted([o for o in good if abs(o.x0 - n.x0) <= 0.015 * page_w and n.y0 <= o.y0 <= n.y0 + 0.08 * page_h],
                     key=lambda o: o.y0)
        grp = [n]
        for o in col[1:]:
            if o.y0 - grp[-1].y0 <= 2.2 * max(grp[-1].h, 12):
                grp.append(o)
        name_parts = [n.text]
        for o in grp[1:]:
            letters = sum(c.isalpha() for c in o.text)
            if (letters >= 3 and not re.match(r"\s*\d", o.text) and not AU_DESC_HINT.search(o.text)
                    and not AU_NAME_BAD.search(o.text) and len(name_parts) < 3):
                name_parts.append(o.text)
            else:
                break
        def rows(lines):
            out_rows = []
            for ln in lines:
                cand = sorted([o for o in good if abs((o.y0 + o.y1) / 2 - (ln.y0 + ln.y1) / 2) <= 0.6 * max(ln.h, 12)
                               and ln.x0 - 5 <= o.x0 <= ln.x0 + 0.35 * page_w], key=lambda o: o.x0)
                row, right = [], ln.x0 - 5
                for o in cand:  # tylko przylegające fragmenty (bez tekstu z sąsiedniej kolumny)
                    if row and o.x0 - right > 0.03 * page_w:
                        break
                    row.append(o)
                    right = max(right, o.x1)
                out_rows.append(" ".join(clean_text(o.text) for o in row))
            return out_rows
        desc_rows = rows(grp)
        desc_text = " | ".join(desc_rows)
        if not AU_DESC_HINT.search(desc_text):
            continue
        # etykieta nad nazwą („cena za 1 szt. przy zakupie 3 szt.”)
        above = [o for o in good if abs(o.x0 - n.x0) <= 0.04 * page_w and n.y0 - 0.06 * page_h <= o.y0 < n.y0]
        above_text = " | ".join(rows(sorted(above, key=lambda o: o.y0)))
        full = above_text + " | " + desc_text
        from .normalize import parse_second_for
        promo = (parse_promo(" ".join(desc_rows)) or parse_promo(above_text.replace(" | ", " "))
                 or parse_second_for(" ".join(desc_rows)) or parse_second_for(above_text.replace(" | ", " ")))
        regular_val = None
        for r_ in desc_rows:
            if re.search(r"przy", r_, re.I):
                continue
            mm = AU_REG.search(r_.replace("—", "-"))
            if mm:
                regular_val = mm.group(1).replace(".", ",")
                break
        cheapest = bool(re.search(r"najta|tańsz|tansz", full, re.I))
        method = "text"
        if not promo:
            k = AU_K.search(full)
            # duża cena promocyjna nad opisem: same cyfry, wysoka czcionka
            bigs = [o for o in good if re.fullmatch(r"\d{3,4}", clean_text(o.text)) and o.h >= 0.022 * page_h
                    and n.y0 - 0.16 * page_h <= o.y0 <= n.y0 + 0.03 * page_h and n.x0 - 0.2 * page_w <= o.x0 <= n.x0 + 0.3 * page_w]
            if not (k and regular_val and bigs):
                from .normalize import DISCOUNT_MIN_PCT, MULTI_EXCLUDE, Promo
                pcts = [o for o in good if re.fullmatch(r"\s*[-–]?\s?(\d{2})\s?%(\s*taniej)?\s*", clean_text(o.text), re.I)
                        and n.y0 - 0.18 * page_h <= o.y0 <= n.y0 + 0.02 * page_h
                        and n.x0 - 0.2 * page_w <= o.x0 <= n.x0 + 0.3 * page_w]
                if not pcts or k or MULTI_EXCLUDE.search(full):
                    continue
                pb = min(pcts, key=lambda o: abs(n.y0 - o.y0) + abs(n.x0 - o.x0))
                pct = int(re.search(r"(\d{2})", pb.text).group(1))
                if pct < DISCOUNT_MIN_PCT or pct > 95:
                    continue
                promo = Promo(1, 0, pb.text, discount_pct=pct)
                regular_val = None
                method = "pct"
            if promo is not None and promo.discount_pct is not None:
                pass
            elif not (k and regular_val and bigs):
                continue
        if not promo:
            K = int(k.group(1))
            big = min(bigs, key=lambda o: abs(n.y0 - o.y0) + abs(n.x0 - o.x0))
            promo_unit = int(clean_text(big.text))  # grosze
            reg = int(regular_val.replace(",", ""))
            found = None
            if K == 2 and abs(promo_unit * 2 - (reg + 100)) <= 4:   # „1+1 za 1 zł”: (P + 1,00) / 2
                from .normalize import Promo
                promo = Promo(1, 1, f"rachunek: {promo_unit / 100:.2f}×2 = {regular_val} + 1,00", second_price_grosz=100)
                K = 0
            for free in range(1, K):
                paid = K - free
                if abs(promo_unit * K - reg * paid) <= 2 * K:
                    found = (paid, free)
                    break
            if promo is None:
                if not found or not (1 <= found[0] <= 9 and 1 <= found[1] <= 9):
                    continue
                from .normalize import Promo
                promo = Promo(found[0], found[1], f"rachunek: {promo_unit / 100:.2f}×{K} = {regular_val}×{found[0]}")
            method = "price"
        for o in grp:
            used.add(id(o))
        x0 = max(0, n.x0 - 0.03 * page_w)
        y0 = max(0, n.y0 - 0.30 * page_h)
        x1 = min(page_w, n.x0 + 0.42 * page_w)
        y1 = min(page_h, grp[-1].y1 + 0.01 * page_h)
        out.append({"paid": promo.paid_qty, "free": promo.free_qty, "second_price": promo.second_price_grosz,
                    "discount_pct": promo.discount_pct,
                    "name": " ".join(clean_text(p) for p in name_parts),
                    "regular": regular_val if not cheapest else None, "cheapest_free": cheapest, "method": method,
                    "evidence": f"{promo.label} | {above_text} | {desc_text}"[:400],
                    "bbox": [int(x0), int(y0), int(x1), int(y1)], "y": n.y0, "x": n.x0})
    return out


AU_SECTION = re.compile(r"(\d{1,2})(?:[.,](\d{1,2}))?\s*[-–]\s*(\d{1,2})[.,](\d{1,2})")


def auchan_section_dates(boxes: list[OBox], x: float, y: float, page_w: float, year: int):
    """Daty sekcji („PIĄTEK-SOBOTA 27-28.11”, „PONIEDZIAŁEK-ŚRODA 30.11-2.12”) nad kafelkiem."""
    from datetime import date as _d
    best = None
    for b in boxes:
        tt = re.sub(r"(?<=[\d.])[lI|](?=[\d\-–]|$)", "1", clean_text(b.text).replace(" ", ""))
        m = AU_SECTION.search(tt)
        if not m or b.y0 > y or b.h < 18:
            continue
        if best is None or b.y0 > best[0].y0:
            best = (b, m)
    if not best:
        return None, None
    d1, m1, d2, m2 = best[1].groups()
    m1 = m1 or m2
    try:
        return _d(year, int(m1), int(d1)), _d(year, int(m2), int(d2))
    except ValueError:
        return None, None


# --------------------------------------------------------------------------
# Stokrotka: PDF z warstwą tekstu. Kafelek = opis produktu (WIELKIE LITERY,
# „500 g; …”, „Gratis nalicza się przy kasie.”) + znaczek „N+N GRATIS” /
# „drugi tańszy za 1 zł” / „-50%” zwykle pod opisem lub obok zdjęcia.
# Nagłówki sekcji: „30.11-2.12 TYLKO W DNIACH”, „Od czwartku do soboty • 26-28.11”.
# --------------------------------------------------------------------------

ST_PLUS = re.compile(r"^([1-9])\+([1-9])$")
ST_PCT = re.compile(r"^[-–](\d{2})%$")
ST_SECOND_WORD = re.compile(r"^(drug(?:i|a|ie)|trzeci\w*|czwart\w*|kolejn\w*)$", re.I)
ST_DATES = re.compile(r"(\d{1,2})(?:\.(\d{1,2}))?\s*[-–]\s*(\d{1,2})\.(\d{1,2})(?!\d)")
ST_NAME_CUT = re.compile(r";|\s(?:Gratis|Rabat) nalicza|\sNajniższa cena|\sCena nie|\sLimit|\sNie dotyczy|\s[Pp]rzy zakupie|"
                         r"\s\d+,\d+(?:-\d+,\d+)?\s*zł/")
ST_PACK = re.compile(r"\s(\d[\d,\-–. x]*\s?(?:g|kg|ml|l|szt\.?|t\.|opak\.?|rolk[ai]|rolek|kaps\.?|tabl\.?)(?:\W.*)?)$", re.I)
ST_JUNK = re.compile(r"^(SUPERCENA|TYLKO|SPRZEDAŻ|PROMOCJE|PROMOCJA|HITY|CENA|NOWOŚĆ|LIMIT|GRATIS|OD|DO|KUPON|"
                     r"1/2|LITRA|WWW|OFERTA|ALKOHOL|Z APLIKACJĄ|BEZ APLIKACJI|PRZY|NAJNIŻSZA)\b")
ST_OK_CHARS = re.compile(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźżÉéÈèÄäÖöÜüÔôÁá0-9\s,.;:%/()&'’!+\-–\"„”*®]")
_UP_START = re.compile(r"^[A-ZĄĆĘŁŃÓŚŹŻÉÄÖÜ][A-ZĄĆĘŁŃÓŚŹŻÉÄÖÜ’'&!.\-]{2,}")


def _readable(t: str) -> bool:
    t = t.strip()
    return bool(t) and sum(1 for ch in t if ST_OK_CHARS.match(ch)) / len(t) >= 0.97


def _merge_desc_blocks(blocks: list[Block]) -> list[Block]:
    """Skleja opis rozbity na kilka bloków („PŁYN DO PŁUKANIA,” / „ZAPACHOWE LENOR” / „987 ml; …”)."""
    bl = sorted(blocks, key=lambda b: (b.y0, b.x0))
    used, out = set(), []
    for i, b in enumerate(bl):
        if i in used:
            continue
        cur = Block(b.x0, b.y0, b.x1, b.y1, b.text)
        while _UP_START.match(clean_text(cur.text)) and ";" not in cur.text and "nalicza" not in cur.text:
            nxt = next((j for j, c in enumerate(bl) if j not in used and j != i and 0 <= c.y0 - cur.y1 <= 3
                        and min(c.x1, cur.x1) - max(c.x0, cur.x0) > 0), None)
            if nxt is None:
                break
            c = bl[nxt]
            used.add(nxt)
            cur = Block(min(cur.x0, c.x0), cur.y0, max(cur.x1, c.x1), c.y1, cur.text + " " + c.text)
        out.append(cur)
    return out


def stokrotka_name(text: str) -> tuple[str | None, str | None]:
    """Opis kafelka -> (nazwa, gramatura). Zwraca (None, None), gdy blok nie wygląda na opis produktu."""
    t = clean_text(text)
    if re.match(r"^1/2\s|^\d+\s*(?:/|LITR)", t):
        return None, None
    t = re.sub(r"^[\d\s,]+(?=[A-ZĄĆĘŁŃÓŚŹŻ]{3})", "", t)
    if not _UP_START.match(t) or ST_JUNK.match(t) or not _readable(t[:80]):
        return None, None
    m = ST_NAME_CUT.search(t)
    head = t[: m.start()] if m else t[:90]
    pack = None
    mp = ST_PACK.search(head)
    if mp:
        pack = mp.group(1).strip(" ,.")
        mu = re.match(r"^[\d,\-–. x]*?\s?(?:\d+(?:,\d+)?\s?(?:g|kg|ml|l|szt\.?|t\.|opak\.?|rolk[ai]|rolek|kaps\.?|tabl\.?))"
                      r"(?:\s?[-–x]\s?\d+(?:,\d+)?\s?(?:g|kg|ml|l|szt\.?|t\.?))*", pack, re.I)
        if mu:
            pack = mu.group(0).strip(" ,.-–")  # „1 kg 444” -> „1 kg”, „500 ml PŁYN VAN” -> „500 ml”
        head = head[: mp.start()]
    name = head.strip(" ,.-–")
    words = name.split()
    if len(words) < 2 and not pack:
        return None, None  # pojedyncze słowo bez gramatury to zwykle urwany fragment opisu
    if len(name) < 4 or len(words) > 12 or not any(re.search(r"[A-ZĄĆĘŁŃÓŚŹŻ]{3}", w) for w in words):
        return None, None
    return name, pack


def _section_dates_text(blocks: list[Block], anchor: Block) -> str | None:
    """Najbliższy nagłówek z datami NAD znaczkiem (sekcje „TYLKO W DNIACH” obejmują całą szerokość strony)."""
    cands = [b for b in blocks if b.y0 <= anchor.y0 and ST_DATES.search(b.text)
             and re.search(r"tylko w dniach|od\s+\w+\s+do\s+\w+|•", b.text, re.I)]
    if not cands:
        return None
    return ST_DATES.search(max(cands, key=lambda b: b.y0).text).group(0)


def stokrotka_dates(text: str | None, year: int):
    """'30.11-2.12' / '26-28.11' -> (date, date)."""
    from datetime import date as _d
    m = ST_DATES.search(text or "")
    if not m:
        return None, None
    d1, m1, d2, m2 = m.group(1), m.group(2) or m.group(4), m.group(3), m.group(4)
    try:
        y1 = year - 1 if int(m1) > int(m2) else year
        return _d(y1, int(m1), int(d1)), _d(year, int(m2), int(d2))
    except ValueError:
        return None, None


def stokrotka_offers_from_page(words: list[Block], blocks: list[Block]) -> list[dict]:
    """words: słowa strony (PyMuPDF get_text('words')), blocks: bloki tekstu. Zwraca dopasowania."""
    from .normalize import DISCOUNT_MIN_PCT, Promo
    ws = sorted(words, key=lambda w: (round(w.y0), w.x0))
    anchors = []  # (Block, Promo)

    def near_second_word(a: Block, dy: float = 22) -> bool:
        for w in ws:
            if ST_SECOND_WORD.match(w.text.strip(".,")) and a.y0 - dy <= w.cy <= a.y1 + 4 \
                    and w.x0 <= a.x1 + 25 and w.x1 >= a.x0 - 25:
                return True
        return False

    for i, w in enumerate(ws):
        t = w.text.strip()
        m = ST_PLUS.match(t)
        if m:
            g = next((v for v in ws if v is not w and v.text.upper().startswith("GRATIS") and (
                (w.y0 < v.y0 <= w.y1 + 14 and abs(v.cx - w.cx) <= 40)
                or (abs(v.cy - w.cy) <= 6 and 0 <= v.x0 - w.x1 <= 15))), None)
            if g is not None:
                anchors.append((Block(min(w.x0, g.x0), min(w.y0, g.y0), max(w.x1, g.x1), max(w.y1, g.y1),
                                      f"{t} GRATIS"), Promo(int(m.group(1)), int(m.group(2)), f"{t} GRATIS")))
            continue
        low = t.lower()
        is_1zl = low in ("za1zł", "1zł") or (low == "1" and i + 1 < len(ws) and ws[i + 1].text.lower().startswith("zł"))
        if is_1zl:
            if near_second_word(w, 30):
                anchors.append((Block(w.x0, w.y0, w.x1, w.y1, "drugi za 1 zł"),
                                Promo(1, 1, "drugi za 1 zł", second_price_grosz=100)))
            continue
        m = ST_PCT.match(t)
        if m and int(m.group(1)) >= DISCOUNT_MIN_PCT:
            if near_second_word(w):
                continue  # „-50% drugie tańsze” — rabat na drugi produkt, nie na sztukę
            anchors.append((Block(w.x0, w.y0, w.x1, w.y1, t), Promo(1, 0, t, discount_pct=int(m.group(1)))))

    descs = []
    for b in _merge_desc_blocks(blocks):
        name, pack = stokrotka_name(b.text)
        if name:
            descs.append((b, name, pack))
    pairs = []
    for ai, (a, promo) in enumerate(anchors):
        for di, (b, name, pack) in enumerate(descs):
            if b.y0 > a.y0:
                continue  # opis kafelka stoi nad znaczkiem lub na jego wysokości
            vy = max(0.0, a.y0 - b.y1)
            hx = max(0.0, b.x0 - a.x1, a.x0 - b.x1)
            if vy > 200 or hx > 170:
                continue
            pairs.append((1.5 * hx + vy, ai, di))
    out, used_a, used_d = [], set(), set()
    for score, ai, di in sorted(pairs):
        if ai in used_a or di in used_d:
            continue
        used_a.add(ai)
        used_d.add(di)
        a, promo = anchors[ai]
        b, name, pack = descs[di]
        if promo.discount_pct is not None and re.search(r"przy zakupie\s+[2-9]|drug[iae]\s+tańsz", b.text, re.I):
            continue
        out.append({"promo": promo, "name": name, "pack": pack, "anchor": a.text, "desc": b.text,
                    "dates_text": _section_dates_text(blocks, a),
                    "evidence": f"{a.text} | {clean_text(b.text)[:300]}",
                    "bbox": [min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1)]})
    for ai, (a, promo) in enumerate(anchors):
        if ai not in used_a:
            out.append({"promo": promo, "name": None, "pack": None, "anchor": a.text, "desc": None,
                        "dates_text": _section_dates_text(blocks, a), "evidence": a.text, "bbox": None})
    return out


# --------------------------------------------------------------------------
# Dino: strony gazetki to obrazy (PDF bez warstwy tekstu), ale API sklepu podaje
# „hotspoty” — dokładne nazwy produktów z pozycją (%) na stronie. OCR szuka znaczka
# „N+M GRATIS”; nazwę bierzemy z hotspotu, którego nazwa najlepiej pasuje do tekstu
# wokół znaczka (opis kafelka: „Figurka Mikołaj Deliss 60 g … przy zakupie 6 szt.”).
# --------------------------------------------------------------------------

DINO_PLUS = re.compile(r"^\W*([1-9]\d?)\s*\+\s*([1-9]\d?)\W*$")
DINO_STOP = {"cena", "przy", "zakupie", "szt", "najnizsza", "dni", "przed", "obnizka", "rodzaje", "gratis",
             "promocji", "bez", "opak", "zl", "kg", "mix", "ml", "the", "dla", "pusz", "puszka"}


def _dino_words(t: str) -> set[str]:
    from .normalize import norm_name
    return {w for w in norm_name(t).split() if len(w) >= 3 and not any(c.isdigit() for c in w) and w not in DINO_STOP}


def dino_clean_name(name: str) -> str:
    t = clean_text(name)
    t = re.sub(r"\s+(?:BN|ZI|WI|LA|JE)\d{2}\b", "", t)
    t = re.sub(r"\s*\((?:P|K)\)\s*$", "", t)
    return re.sub(r"\s+szt\.?$", "", t).strip()


DINO_JUNK_LINE = re.compile(r"^(cena|najni|przed|obni|cena bez|promocji|za szt|przy zakupie|mieszaj|dowoln|\W*$)", re.I)


def _dino_block(boxes, anchor, page_w):
    """Linie opisu nad „Cena przy zakupie …” wyrównane do tej samej lewej krawędzi."""
    col = [o for o in boxes if abs(o.x0 - anchor.x0) <= 0.03 * page_w and o.y1 <= anchor.y0 + 4 and o is not anchor]
    lines, cur = [], anchor
    for o in sorted(col, key=lambda o: -o.y0):
        if cur.y0 - o.y1 > 1.2 * max(cur.h, 30):
            break
        if DINO_JUNK_LINE.match(clean_text(o.text)):
            break
        if re.search(r"[@#{}\[\]<>|~^]", o.text):
            break  # logo / napis z opakowania nad opisem
        lines.insert(0, o)
        cur = o
        if len(lines) >= 4:
            break
    below = [o for o in boxes if o.y0 >= anchor.y0 - 4 and o.y0 <= anchor.y0 + 6 * anchor.h
             and o.x0 >= anchor.x0 - 0.03 * page_w and o.x0 <= anchor.x0 + 0.35 * page_w]
    return lines, below


def dino_offers_from_page(boxes: list[OBox], page_w: float, page_h: float, hotspots: list[dict],
                          read_badge=None) -> list[dict]:
    """Kafelki „N+M GRATIS” ze strony Dino. hotspots: [{name, price, x, y}] (x, y w % strony).

    Znaczek: „N+M” nad słowem „GRATIS”. Opis kafelka: linie nad „Cena przy zakupie 1 szt.”
    (nazwa, gramatura), dalej „Cena za szt. przy zakupie K szt.”, gdzie K = N+M.
    Nazwa: z hotspotu sklepu, jeśli jednoznacznie pasuje do odczytanego opisu, inaczej z OCR.
    """
    out = []
    for g in boxes:
        if not re.search(r"^\W*gr?at[i1l]s\W*$", g.text, re.I) or g.h < 0.010 * page_h:
            continue
        above = [o for o in boxes if o is not g and DINO_PLUS.match(o.text) and o.y1 <= g.y0 + 0.6 * g.h
                 and g.y0 - o.y1 <= 1.5 * g.h and min(o.x1, g.x1) - max(o.x0, g.x0) > 0.3 * (g.x1 - g.x0)]
        m = DINO_PLUS.match(min(above, key=lambda o: g.y0 - o.y1).text) if above else None
        if not m and read_badge is not None:
            bw = g.x1 - g.x0
            txt = read_badge(int(g.x0 - 0.15 * bw), int(g.y0 - 2.6 * g.h), int(g.x1 + 0.15 * bw), int(g.y0 + 0.1 * g.h))
            m = DINO_PLUS.match(txt or "")
        if not m:
            continue
        paid, free = int(m.group(1)), int(m.group(2))
        if paid > 20 or free > 20 or free > paid:
            continue
        badge = min([g] + above, key=lambda o: o.y0)
        k = paid + free
        # „Cena przy zakupie” należąca do znaczka: na prawo/pod znaczkiem, najbliżej
        cands = []
        for o in boxes:
            if not re.match(r"^\W*cena\s+przy\s+zakup", clean_text(o.text), re.I):
                continue
            if not (g.x0 - 0.1 * page_w <= o.x0 <= g.x1 + 0.35 * page_w and badge.y0 - 0.06 * page_h <= o.y0 <= g.y1 + 0.22 * page_h):
                continue
            lines, below = _dino_block(boxes, o, page_w)
            btxt = " ".join(clean_text(b.text) for b in sorted(below, key=lambda b: (round(b.y0 / 15), b.x0)))
            confirm = bool(re.search(rf"zakupie\s*{k}\s*(szt|opak)|\b{k}\s*(szt|opak)", btxt, re.I))
            d = ((o.x0 - g.x1) ** 2 + (o.y0 - g.y0) ** 2) ** 0.5
            cands.append((not confirm, d, o, lines, btxt))
        cands.sort(key=lambda c: (c[0], c[1]))
        rec = {"paid": paid, "free": free, "name": None, "pack": None, "hotspot": None, "regular": None,
               "cheapest_free": False, "evidence": f"{paid}+{free} GRATIS", "bbox": [badge.x0, badge.y0, g.x1, g.y1]}
        if cands:
            _, _, o, lines, btxt = cands[0]
            texts = [clean_text(b.text) for b in lines]
            if len(texts) >= 2 and re.fullmatch(r"[A-ZĄĆĘŁŃÓŚŹŻ0-9]+", texts[0]):
                texts = texts[1:]  # pojedynczy wyraz z logo nad opisem
            pack = None
            if texts and re.search(r"\d\s?(g|kg|ml|l|szt)\b|rodzaj", texts[-1], re.I):
                pack = texts.pop()
            ocr_name = re.sub(r"\s*-\s*-?\s*", "-", re.sub(r"[\"“”„]", "", " ".join(texts))).strip(" ,;-")
            mr = re.search(r"przy\s*zakupie\s*1\s*(?:szt|opak)\.?\s*[-–~]?\s*\(?(\d{1,3}[,.]\d{2})", btxt, re.I)
            rec["regular"] = mr.group(1).replace(".", ",") if mr else None
            rec["cheapest_free"] = bool(re.search(r"najta[nń]sz", btxt, re.I))
            rec["evidence"] = f"{paid}+{free} GRATIS | {ocr_name} | {pack or ''} | {btxt[:200]}"
            multi = bool(re.search(r"rodzaj", pack or "", re.I)) and len(_dino_words(ocr_name)) >= 3
            best = None if multi else _dino_match_hotspot(ocr_name, pack, hotspots)
            ow = _dino_words(ocr_name)
            if not re.match(r"[A-ZĄĆĘŁŃÓŚŹŻ]", ocr_name):
                ow = set()  # urwany opis (zaczyna się małą literą) — nie zgadujemy
            if best is not None:
                rec["name"], rec["hotspot"] = dino_clean_name(best["name"]), best
            elif len(ow) >= 1 and len(ocr_name) >= 6 and sum(c.isalpha() for c in ocr_name) >= 0.7 * len(ocr_name.replace(" ", "")):
                rec["name"], rec["pack"] = ocr_name, pack
            ys = [b.y1 for b in lines] + [o.y1]
            rec["bbox"] = [max(0, min(badge.x0, o.x0) - 0.25 * page_w), max(0, min([badge.y0] + [b.y0 for b in lines]) - 0.04 * page_h),
                           min(page_w, max(g.x1, max(b.x1 for b in lines + [o])) + 0.02 * page_w), min(page_h, max(ys) + 0.10 * page_h)]
        if rec["name"] is None and not cands:
            hsp = _dino_hotspot_by_text(boxes, g, badge, page_w, page_h, hotspots)
            if hsp is not None:
                rec["name"], rec["hotspot"] = dino_clean_name(hsp["name"]), hsp
                hx, hy = hsp["x"] * page_w / 100, hsp["y"] * page_h / 100
                rec["bbox"] = [max(0, min(badge.x0, hx) - 0.12 * page_w), max(0, min(badge.y0, hy) - 0.10 * page_h),
                               min(page_w, max(g.x1, hx) + 0.12 * page_w), min(page_h, max(g.y1, hy) + 0.12 * page_h)]
        out.append(rec)
    return out


def _dino_pack(t: str | None):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s?(kg|g|ml|l)\b", t or "", re.I)
    if not m:
        return None
    return m.group(1).replace(",", ".").lstrip("0") + m.group(2).lower()


def _dino_match_hotspot(ocr_name: str, pack: str | None, hotspots: list[dict]):
    """Hotspot pasujący do odczytanego opisu: słowa nazwy + zgodna gramatura."""
    ow = _dino_words(ocr_name)
    op = _dino_pack(pack) or _dino_pack(ocr_name)
    cands = []
    for hsp in hotspots:
        hw = _dino_words(hsp["name"])
        hp = _dino_pack(hsp["name"])
        if op and hp and op != hp:
            continue  # inna gramatura -> inny produkt
        common = len(hw & ow) if hw and ow else 0
        jac = common / len(hw | ow) if hw and ow else 0.0
        cover = common / len(hw) if hw else 0.0
        cands.append((jac, common, cover, op is not None and op == hp, hsp))
    cands.sort(key=lambda c: (-c[0], -c[1]))
    if cands and cands[0][0] >= 0.5 and (len(cands) == 1 or cands[0][0] > cands[1][0]):
        return cands[0][4]
    strong = [c for c in cands if c[1] >= 2 and c[2] >= 0.5]
    if len(strong) == 1:
        return strong[0][4]
    same_pack = [c for c in cands if c[3]]
    if len(same_pack) == 1 and (same_pack[0][1] >= 1 or not ow or len(ocr_name) < 12):
        return same_pack[0][4]
    return None


def _dino_hotspot_by_text(boxes, g, badge, page_w, page_h, hotspots):
    """Zapasowo: hotspot, którego nazwa najlepiej pokrywa się z tekstem wokół znaczka (z wagą odległości)."""
    gcx, gcy = (g.x0 + g.x1) / 2, (g.y0 + g.y1) / 2
    near = [o for o in boxes if abs((o.x0 + o.x1) / 2 - gcx) <= 0.4 * page_w
            and badge.y0 - 0.10 * page_h <= (o.y0 + o.y1) / 2 <= g.y1 + 0.25 * page_h]
    scored = []
    for hsp in hotspots:
        hw = _dino_words(hsp["name"])
        if not hw:
            continue
        score, seen = 0.0, set()
        for o in sorted(near, key=lambda o: ((o.x0 + o.x1) / 2 - gcx) ** 2 + ((o.y0 + o.y1) / 2 - gcy) ** 2):
            common = (hw & _dino_words(o.text)) - seen
            if not common:
                continue
            seen |= common
            d = (((o.x0 + o.x1) / 2 - gcx) ** 2 + ((o.y0 + o.y1) / 2 - gcy) ** 2) ** 0.5
            score += sum(len(w) for w in common) / (1 + d / (0.12 * page_w)) ** 2
        scored.append((score, hsp))
    scored.sort(key=lambda t: -t[0])
    if scored and scored[0][0] >= 2.5 and (len(scored) == 1 or scored[0][0] >= 1.5 * scored[1][0]):
        return scored[0][1]
    return None


# Auchan (od 17.12.2026): duży znaczek „2+1 |GRATIS” (napis GRATIS pionowo — OCR widzi „2+1/”),
# pod nim cena regularna („cena za 1 szt. poza promocją 7,98”), a opis produktu pod ceną albo obok
# niej: „Czekolada Wedel | wybrane rodzaje, 80-100 g | cena za 1 szt. przy zakupie 3 szt. – 5,32 zł”.
AU_BADGE = re.compile(r"^\s*([1-9])\s*\+\s*([1-9])\s*\W?\s*$")
AU_PRZY = re.compile(r"[zs][a-z]{0,2}kupi[ec]\s*(\d{1,2})\b", re.I)
AU_LABEL_LINE = re.compile(r"(cena|ceno|cnoz|cna\b|przy|kupi[ec]|sprzed|obni|samoobs|najni|poza\s*promoc|taniej)", re.I)
AU_NAME_START = re.compile(r"^[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż'’]{2,}")


def auchan_badge_offers(boxes: list[OBox], page_w: float, page_h: float) -> list[dict]:
    cands_all = []
    for a in boxes:
        m = AU_BADGE.match(a.text)
        if not m or a.h < 0.03 * page_h:
            continue
        paid, free = int(m.group(1)), int(m.group(2))
        if free > paid:
            continue
        k = paid + free
        win = [o for o in boxes if a.x0 - 0.04 * page_w <= o.x0 <= a.x1 + 0.40 * page_w
               and a.y1 - 0.01 * page_h <= o.y0 <= a.y1 + 0.26 * page_h and o.h < 0.02 * page_h]
        best = None
        for n in win:
            t = clean_text(n.text)
            if not AU_NAME_START.match(t) or AU_LABEL_LINE.search(t):
                continue
            col = sorted([o for o in win if abs(o.x0 - n.x0) <= 0.03 * page_w and n.y0 < o.y0 <= n.y0 + 0.14 * page_h],
                         key=lambda o: o.y0)
            labs = sorted([o for o in win if n.x0 - 0.03 * page_w <= o.x0 <= n.x0 + 0.25 * page_w
                           and n.y0 < o.y0 <= n.y0 + 0.14 * page_h and AU_PRZY.search(o.text)], key=lambda o: o.y0)
            lab = labs[0] if labs else None
            if lab is None:
                continue
            kk = int(AU_PRZY.search(lab.text).group(1))
            score = (kk != k, (n.y0 - a.y1) + 0.5 * abs(n.x0 - a.x0))
            if best is None or score < best[0]:
                best = (score, n, col, lab)
        if best is None:
            continue
        cands_all.append((best[0], a, paid, free, k, best[1], best[2], best[3]))
    out = []
    used_names = set()
    for score, a, paid, free, k, n, col, lab in sorted(cands_all, key=lambda c: c[0]):
        if id(n) in used_names:
            continue  # jeden opis = jeden znaczek (najbliższy)
        used_names.add(id(n))
        lines = [clean_text(n.text)] + [clean_text(o.text) for o in col if o.y0 < lab.y0]
        desc = " | ".join(lines + [clean_text(lab.text)])
        if re.search(r"z[a0o]\s*(1\s*)?grosz|z[a0o]\s*(1\s*)?gr?\b|z[a0o]\s*gro", desc + " " + " ".join(clean_text(o.text) for o in col), re.I):
            continue  # „trzeci najtańszy produkt za grosz” — to nie GRATIS
        name_parts, pack = [], None
        for j, ln in enumerate(lines):
            if j > 0 and re.match(r"(w\s?puszce|w\s?butelce|wybrane|wybrone|różne|rozne|róźne|alk|dział|oznaczone|lub\s*$)", ln, re.I):
                break
            md = re.search(r"\d", ln)
            if md:
                if md.start() > 2:
                    name_parts.append(ln[: md.start()])
                break
            name_parts.append(ln)
            if len(name_parts) >= 3:
                break
        packtxt = re.sub(r"\([^)]*\)?", " ", " ".join(ln for ln in lines if not AU_LABEL_LINE.search(ln)))
        mp = re.search(r"(?<![/\d,.])\d+(?:[,.]\d+)?(?:\s?[-–]\s?\d+(?:[,.]\d+)?)?\s?(?:g|kg|ml|l)(?![a-z])", packtxt, re.I)
        pack = mp.group(0) if mp else None
        name = re.sub(r"\s+", " ", " ".join(name_parts)).strip(" ,;")
        if sum(c.isalpha() for c in name) < 5:
            continue
        cheapest = bool(re.search(r"najta|tańsz|tansz", desc, re.I))
        reg = None
        below = [o for o in boxes if a.y1 <= o.y0 <= a.y1 + 0.07 * page_h and min(o.x1, a.x1) - max(o.x0, a.x0) > 0
                 and re.fullmatch(r"\d{3,5}", clean_text(o.text).replace(" ", "")) and o.h >= 0.015 * page_h]
        if below and not cheapest:
            digits = clean_text(min(below, key=lambda o: o.y0).text).replace(" ", "")
            reg = f"{int(digits[:-2])},{digits[-2:]}"
        out.append({"paid": paid, "free": free, "second_price": None, "discount_pct": None, "name": name,
                    "pack": pack, "regular": reg, "cheapest_free": cheapest, "method": "badge",
                    "evidence": f"{paid}+{free} GRATIS | {desc}"[:400],
                    "bbox": [int(max(0, min(a.x0, n.x0) - 0.02 * page_w)), int(max(0, a.y0 - 0.02 * page_h)),
                             int(min(page_w, max(a.x1 + 0.25 * page_w, n.x1) + 0.02 * page_w)), int(min(page_h, lab.y1 + 0.01 * page_h))],
                    "y": a.y0, "x": a.x0})
    return out
