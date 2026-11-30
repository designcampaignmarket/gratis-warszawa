"""Testy rozpoznawania promocji, obliczeń cen, warunków i adapterów (fixtures z prawdziwych stron)."""
import json
import os
from datetime import date

import pytest

from src.adapters.aldi import parse_offers_html
from src.adapters.base import RawOffer, to_record
from src.adapters.kaufland import extract_offer_objects, offer_to_raw as kaufland_raw
from src.adapters.netto import offer_to_raw as netto_raw
from src.extract import Block, promo_clusters
from src.normalize import (Promo, compute_pricing, detect_conditions, fmt_pln, offer_status,
                           parse_pl_range, parse_promo, to_grosz, iso_to_warsaw_date)

FX = os.path.join(os.path.dirname(__file__), "fixtures")


# ---------------- typy N+N i synonimy ----------------

@pytest.mark.parametrize("text,paid,free", [
    ("1+1 GRATIS", 1, 1),
    ("2+2 gratis", 2, 2),
    ("3 + 3 GRATIS", 3, 3),
    ("Kup 4+4 gratis", 4, 4),
    ("5+5 GRATIS!", 5, 5),
    ("1+1 za darmo", 1, 1),
    ("drugi produkt gratis", 1, 1),
    ("co drugi produkt gratis", 1, 1),
    ("trzeci gratis", 2, 1),
    ("kup 2, kolejne 2 gratis", 2, 2),
    ("Kup 2 a kolejne 2 otrzymasz gratis", 2, 2),
    ("kup dwa, kolejne dwa gratis", 2, 2),
    ("przy zakupie 3 szt. 3 gratis", 3, 3),
    ("1+1 GRAT1S", 1, 1),               # błąd OCR
    ("1 + 1 GRATIS", 1, 1),  # twarde spacje
    ("Kup 2+1 gratis", 2, 1),
    ("3+1 GRATIS MIKSUJ DOWOLNIE", 3, 1),
])
def test_promo_detected(text, paid, free):
    p = parse_promo(text)
    assert p is not None, text
    assert (p.paid_qty, p.free_qty) == (paid, free)


@pytest.mark.parametrize("text", [
    "1+1",                                  # brak słowa gratis
    "3+1 AKCJA",                            # prawdziwy kafelek Aldi
    "8+4 x AA",                             # baterie Kaufland
    "250+50/250 ml opakowanie",             # pianka Gillette
    "600 ml + 25% gratis",                  # większa pojemność, nie darmowy produkt
    "wiek 3+ 6 śrub z nakrętkami",          # Netto — zabawka
    "-50% na drugi produkt",
    "drugi produkt 50% taniej",
    "drugi za 1 zł",
    "-25% PRZY ZAKUPIE 2 SZT.",
    "zwrot w bonach 1+1",
    "Gratis punkty w aplikacji",
    "",
    None,
])
def test_false_matches_rejected(text):
    assert parse_promo(text) is None


def test_equal_types_flag():
    assert parse_promo("2+2 gratis").is_equal
    assert not parse_promo("2+1 gratis").is_equal
    assert not Promo(6, 6, "").is_equal


# ---------------- obliczenia ----------------

def test_spec_example_2plus2():
    pr = compute_pricing(Promo(2, 2, ""), regular_unit_grosz=699)
    assert pr.bundle_price_grosz == 1398
    assert pr.effective_unit_price_grosz == 350        # 3,495 -> 3,50 (ROUND_HALF_UP)
    assert pr.savings_grosz == 1398
    assert fmt_pln(pr.bundle_price_grosz) == "13,98 zł"
    assert fmt_pln(pr.effective_unit_price_grosz) == "3,50 zł"


def test_pricing_1plus1_and_3plus1():
    p = compute_pricing(Promo(1, 1, ""), regular_unit_grosz=1099)
    assert (p.bundle_price_grosz, p.effective_unit_price_grosz, p.savings_grosz) == (1099, 550, 1099)
    p = compute_pricing(Promo(3, 1, ""), regular_unit_grosz=549)
    assert (p.bundle_price_grosz, p.effective_unit_price_grosz, p.savings_grosz) == (1647, 412, 549)


def test_unknown_price():
    p = compute_pricing(Promo(1, 1, ""))
    assert p == type(p)(None, None, None, None)


def test_price_already_discounted_not_divided_again():
    # źródło podaje cenę zestawu 11,98 za 3 szt. (2+1) — dzielimy tylko przez liczbę sztuk
    p = compute_pricing(Promo(2, 1, ""), regular_unit_grosz=599, bundle_grosz=1198)
    assert p.bundle_price_grosz == 1198
    assert p.effective_unit_price_grosz == 399


def test_to_grosz():
    assert to_grosz("10,99") == 1099
    assert to_grosz("13,98 zł") == 1398
    assert to_grosz(21.99) == 2199
    assert to_grosz("brak") is None
    assert to_grosz(None) is None


# ---------------- warunki ----------------

def test_conditions_card_coupon_limit():
    c = detect_conditions("Cena z kartą | Kup 1+1 gratis | Aktywuj kupon | Limit 2 opak.")
    assert c["loyalty_required"] is True
    assert c["coupon_required"] is True
    assert c["purchase_limit"] == "2 opak"
    c = detect_conditions("1+1 GRATIS MIKSUJ DOWOLNIE (różne rodzaje)")
    assert c["mix_allowed"] and c["loyalty_required"] is None


def test_cheapest_free_no_fixed_price():
    raw = RawOffer(store="X", product_name_pl="Kosmetyki różne", promo=parse_promo("1+1 gratis"),
                   valid_from=date(2026, 11, 30), valid_to=date(2026, 12, 6), source_url="https://x.pl",
                   evidence_text="1+1 gratis, tańszy produkt gratis", source_type="official_structured",
                   confidence=0.9, regular_unit_grosz=1000)
    rec = to_record(raw, "2026-11-30T12:00:00+01:00")
    assert rec["bundle_price_grosz"] is None and rec["effective_unit_price_grosz"] is None
    assert "najtańszy" in rec["conditions_pl"].lower()


# ---------------- daty (Europe/Warsaw) ----------------

def test_dates_warsaw_boundaries():
    # 2026-12-06T22:59:59Z = 23:59:59 w Warszawie 6.12
    assert iso_to_warsaw_date("2026-12-06T22:59:59+0000") == date(2026, 12, 6)
    # 2026-11-29T23:00:00Z = 00:00 w Warszawie 30.11
    assert iso_to_warsaw_date("2026-11-29T23:00:00+0000") == date(2026, 11, 30)


def test_offer_status_last_day_inclusive():
    vf, vt = date(2026, 11, 30), date(2026, 12, 6)
    assert offer_status(vf, vt, date(2026, 12, 6)) == "current"
    assert offer_status(vf, vt, date(2026, 12, 7)) == "expired"
    assert offer_status(vf, vt, date(2026, 11, 29)) == "future"
    assert offer_status(None, vt, date(2026, 12, 1)) == "unknown"
    assert offer_status(vf, None, date(2026, 12, 1)) == "unknown"


def test_parse_pl_range():
    assert parse_pl_range("od 30.11 do 5.12.2026 r.", 2026) == (date(2026, 11, 30), date(2026, 12, 5))
    assert parse_pl_range("30.12 - 03.01.2027", 2027) == (date(2026, 12, 30), date(2027, 1, 3))
    assert parse_pl_range("bez dat", 2026) == (None, None)


# ---------------- adaptery na fixtures z prawdziwych stron ----------------

def test_aldi_fixture():
    html = open(os.path.join(FX, "aldi_oferty_2026-11-30.html"), encoding="utf-8").read()
    offers, review = parse_offers_html(html, "https://www.aldi.pl/oferty.html", today=date(2026, 11, 30))
    names = [(o.product_name_pl, o.promo.label) for o in offers]
    assert ("Mięsne Specjały Mięso mielone z łopatki wieprzowej", "1+1 GRATIS") in names
    assert all("Pepsi" not in n for n, _ in names)          # „3+1 AKCJA” odrzucone
    assert all("Schab" not in n for n, _ in names)          # rabat -25% odrzucony
    mielone = next(o for o in offers if "Mięso mielone" in o.product_name_pl)
    assert mielone.valid_from == date(2026, 11, 30) and mielone.valid_to == date(2026, 12, 6)
    assert mielone.regular_unit_grosz == 1099
    assert mielone.source_url.startswith("https://www.aldi.pl/produkt-szczegoly/")
    rec = to_record(mielone, "2026-11-30T12:00:00+01:00")
    assert rec["bundle_price_grosz"] == 1099 and rec["effective_unit_price_grosz"] == 550


def test_kaufland_fixture():
    html = open(os.path.join(FX, "kaufland_przeglad_2026-11-30.html"), encoding="utf-8").read()
    objs = extract_offer_objects(html)
    assert len(objs) == 5                      # duplikat obiektu pominięty
    raws = [r for r in (kaufland_raw(o, "https://sklep.kaufland.pl/oferta/przeglad.html") for o in objs) if r]
    labels = {r.product_name_pl: r.promo.label for r in raws}
    assert labels == {"Desperados Piwo 0-7% alk.": "2+1 GRATIS", "Danone Actimel Jogurt": "1+1 GRATIS"}
    act = next(r for r in raws if "Actimel" in r.product_name_pl)
    assert act.loyalty_required is True
    rec = to_record(act, "2026-11-30T12:00:00+01:00")
    assert rec["regular_unit_price_grosz"] == 899        # 17,98 / 2
    assert rec["bundle_price_grosz"] == 898              # cena zestawu ze źródła
    assert rec["effective_unit_price_grosz"] == 449
    assert rec["loyalty_required"] is True
    des = to_record(next(r for r in raws if "Desperados" in r.product_name_pl), "2026-11-30T12:00:00+01:00")
    assert (des["regular_unit_price_grosz"], des["bundle_price_grosz"], des["effective_unit_price_grosz"]) == (599, 1198, 399)


def test_netto_fixture():
    data = json.load(open(os.path.join(FX, "netto_tjek_2026-11-30.json"), encoding="utf-8"))
    raws = [r for r in (netto_raw(o, data["catalog"]) for o in data["offers"]) if r]
    got = {r.product_name_pl: r.promo.label for r in raws}
    assert got == {"Jogurt Łakomisie": "2+1 GRATIS", "Mus BoboVita Peppa Pig": "3+1 GRATIS",
                   "Antyperspirant w sprayu Nivea": "1+1 GRATIS"}
    lak = next(r for r in raws if "Łakomisie" in r.product_name_pl)
    assert lak.valid_to == date(2026, 12, 5)       # krótszy termin z opisu ma pierwszeństwo
    assert lak.regular_unit_grosz == 309
    niv = next(r for r in raws if "Nivea" in r.product_name_pl)
    assert niv.valid_to == date(2026, 12, 6) and niv.regular_unit_grosz == 2199
    assert niv.page_number == 39


def test_ocr_cluster_combines_only_nearby_blocks():
    blocks = [Block(0, 0, 100, 20, "Jogurt naturalny 400 g"), Block(0, 25, 100, 45, "2+2 GRATIS"),
              Block(0, 50, 100, 70, "3,49"), Block(900, 900, 1000, 920, "Kawa 1+1 gratis"),
              Block(905, 930, 1000, 950, "19,99")]
    cl = promo_clusters(blocks, radius=150)
    assert len(cl) == 2
    first = next(c for c in cl if c["promo"].label == "2+2 GRATIS")
    assert "Jogurt" in first["context"] and "Kawa" not in first["context"]
    assert first["prices"] == ["3,49"]
