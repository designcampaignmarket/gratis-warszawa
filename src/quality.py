"""Kontrola jakości ofert przed publikacją (wspólna dla wszystkich sklepów).

1. `clean_product_name` — porządkuje nazwy z odczytu automatycznego (OCR/PDF):
   gwiazdki przypisów, „LUB …” na początku, cena przyklejona na końcu, „kraj pochodzenia…”,
   sklejone „PIWOHEINEKEN”, końcowe „Proszek:”. Zwraca None dla fragmentów, które nie są
   nazwą produktu („KUP MIN”, „OPAKOWANIE”, „PRZ KO”) — takie oferty idą do review.
2. `merge_near_duplicates` — scala tę samą promocję z kilku stron / gazetek tej samej sieci
   (np. Lidl str. 24 i 80, Auchan hipermarket i supermarket), łącząc terminy.
"""
from __future__ import annotations

import re

from .normalize import clean_text, norm_name

JUNK_NAMES = re.compile(
    r"^(kup\s+min\.?|opakowanie|przy\s+zakupie\b.*|magnetic|nasz[ae]?\s+spi[zż]ar\w*|spi[zż]arnia|w[eę]dlin|"
    r"zarbpie|plony\s+natur\W*|ser(?:ek)?|produkty?|wszystkie(?:\s+produkty)?|gratis|cena\b.*|najni[zż]sza\b.*|"
    r"limit\b.*|oferta\b.*|promocja\b.*)$", re.I)
GLUED = re.compile(r"^(PIWO|NAPÓJ|SOK|SER|MLEKO|KAWA|HERBATA|WODA|CZEKOLADA)(?=[A-ZĄĆĘŁŃÓŚŹŻ]{4})")


def clean_product_name(name: str | None) -> str | None:
    t = clean_text(name or "")
    t = t.replace("*", "").replace("_", " ")
    t = re.sub(r"[;,]?\s*kraj\s+pochodzenia.*$", "", t, flags=re.I)
    t = re.sub(r"^(lub|oraz|albo|i)\s+", "", t, flags=re.I)
    t = GLUED.sub(r"\1 ", t)
    t = re.sub(r"\s+\d{1,3}[,.]\d{2}\s*(zł)?$", "", t)          # „MLEKO UHT WYPASIONE 3,29”
    t = re.sub(r"\s+\d\s\d{2}$", "", t)                          # „PIWO HEINEKEN 3 99”
    t = re.sub(r"\s+[A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ]+:$", "", t)      # „… PERSIL Proszek:”
    t = re.sub(r"\s*;\s*", ", ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" ,;:.-–")
    if not t:
        return None
    words = re.findall(r"[A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻÄÖÜäöüÉé']+", t)
    if not words or max(len(w) for w in words) < 4:
        return None                                              # „PRZ KO”
    if JUNK_NAMES.match(t):
        return None
    if t[0].islower():
        return None                                              # urwany opis („cynamonem suszone…”)
    return t


_UNIT = r"(?:g|kg|ml|l|szt|rolek|rolki|pran|tabl|kaps)"


def _core(name: str) -> tuple[str, ...]:
    t = norm_name(name)
    t = re.sub(rf"(\d+(?:[.,]\d+)?)\s+({_UNIT})\b", r"\1\2", t)
    return tuple(w for w in re.findall(r"[a-z0-9.,%]+", t) if w not in ("lub", "i", "w", "z", "na", "do"))


def _overlap(a: dict, b: dict) -> bool:
    return a["valid_from"] <= b["valid_to"] and b["valid_from"] <= a["valid_to"]


def _quality(o: dict) -> tuple:
    return (o.get("regular_unit_price_grosz") is not None, bool(o.get("image_url")), o.get("confidence", 0),
            len(o.get("product_name_pl") or ""))


def merge_near_duplicates(offers: list[dict]) -> list[dict]:
    """Ta sama sieć + ta sama etykieta promocji + ta sama nazwa (lub nazwa zawarta w drugiej,
    min. 2 słowa) + nakładające się terminy -> jeden rekord z połączonym terminem."""
    out: list[dict] = []
    for o in sorted(offers, key=_quality, reverse=True):
        co = set(_core(o["product_name_pl"]))
        hit = None
        for k in out:
            if k["store"] != o["store"] or k["promo_label"] != o["promo_label"] or not _overlap(k, o):
                continue
            ck = set(_core(k["product_name_pl"]))
            if co == ck or (min(len(co), len(ck)) >= 2 and (co <= ck or ck <= co)):
                hit = k
                break
        if hit is None:
            out.append(dict(o))
            continue
        hit["valid_from"] = min(hit["valid_from"], o["valid_from"])
        hit["valid_to"] = max(hit["valid_to"], o["valid_to"])
        if len(o["product_name_pl"]) > len(hit["product_name_pl"]) and set(_core(hit["product_name_pl"])) <= co:
            hit["product_name_pl"] = o["product_name_pl"]
        if not hit.get("image_url") and o.get("image_url"):
            hit["image_url"] = o["image_url"]
    return out
