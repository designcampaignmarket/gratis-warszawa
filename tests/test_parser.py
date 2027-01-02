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


# ---------------- Lidl: bloki tekstu z PDF (układ jak w gazetce z 30.11.2026) ----------------

from src.extract import lidl_offers_from_blocks


def test_parse_range_with_weekdays():
    assert parse_pl_range("Od czw., 26.11 do śr., 9.12", 2026) == (date(2026, 11, 26), date(2026, 12, 9))
    assert parse_pl_range("Od pon., 30.11 do ndz., 6.12", 2026) == (date(2026, 11, 30), date(2026, 12, 6))


def test_lidl_blocks_nearest_description_and_rejections():
    bl = [Block(0, 0, 200, 20, "Od czw., 19.11 do śr., 2.12"),
          Block(0, 30, 200, 50, "Cena poza promocją 5 + 3 gratis"),
          Block(0, 60, 200, 120, "Żywiec Jasne Pełne 500 ml Cena poza promocją: 4,39/pusz., 1 L = 8,78 + kaucja 0,50 zł"),
          Block(300, 0, 500, 20, "Od pon., 30.11 do ndz., 6.12"),
          Block(300, 30, 500, 50, "To wychodzi za opakowanie 1 + 1 gratis"),
          Block(300, 60, 500, 120, "Polska cebula żółta 1 kg Cena poza promocją: 4,99/opak. Cena za 1 opak. przy zakupie 2 opak.: 2,49/opak."),
          Block(0, 600, 200, 660, "Kurczak filety z piersi 1 kg * cena przed obniżką/ cena poza promocją: 1 kg = 36,99"),
          Block(0, 670, 200, 690, "Aktywuj kupon i zeskanuj aplikację 1 + 1 gratis")]
    got = {(o["promo"].label, o["name"], o["regular"], o["dates_text"]) for o in lidl_offers_from_blocks(bl, radius=260)}
    assert ("5+3 GRATIS", "Żywiec Jasne Pełne 500 ml", "4,39", "Od czw., 19.11 do śr., 2.12") in got
    assert ("1+1 GRATIS", "Polska cebula żółta 1 kg", "4,99", "Od pon., 30.11 do ndz., 6.12") in got
    # opis zwykłej obniżki (kurczak -20%) NIE jest przypisany do kuponu 1+1
    assert ("1+1 GRATIS", None, None, None) in got


def test_lidl_inconsistent_quantity_rejected():
    bl = [Block(0, 0, 200, 20, "To wychodzi za sztukę 1 + 1 gratis"),
          Block(0, 30, 200, 80, "Gwiazda betlejemska Cena poza promocją: 5,99/szt. Cena za 1 szt. przy zakupie 4 szt.: 4,49/szt.")]
    assert lidl_offers_from_blocks(bl)[0]["name"] is None


def test_coupon_app_detected():
    c = detect_conditions("Aktywuj kupon i zeskanuj aplikację 1 + 1 gratis")
    assert c["coupon_required"] is True and c["loyalty_required"] is True


# ---------------- Biedronka: kafelki z OCR prawdziwej gazetki ----------------

from src.extract import OBox, biedronka_offers_from_boxes, page_dates


def _bied_page(name):
    d = json.load(open(os.path.join(FX, "biedronka_ocr_2026-11-30.json"), encoding="utf-8"))["pages"][name]
    return [OBox(b[0][0], b[0][1], b[0][2], b[0][3], b[1], b[2]) for b in d["boxes"]], d["w"], d["h"]


def test_biedronka_tiles_beer_page():
    boxes, w, h = _bied_page("4c6e08c1-image.png")
    tiles = {(t["paid"], t["free"]): t for t in biedronka_offers_from_boxes(boxes, w, h)}
    assert tiles[(4, 4)]["name"].startswith("PIWO") and tiles[(4, 4)]["regular"] == "4,59"
    assert tiles[(4, 4)]["limit"] == "8 szt. dziennie"
    assert tiles[(5, 5)]["name"] == "WSZYSTKIE PIWA DESPERADOS" and tiles[(5, 5)]["cheapest_free"]
    text = " ".join(b.text for b in sorted(boxes, key=lambda o: (o.y0, o.x0)))
    assert page_dates(text, 2026) == (date(2026, 11, 30), date(2026, 11, 30))   # „TYLKO W PONIEDZIAŁEK 30.11”


def test_biedronka_tiles_corega():
    boxes, w, h = _bied_page("d6cebd0e-image.png")
    tiles = biedronka_offers_from_boxes(boxes, w, h)
    corega = next(t for t in tiles if t["name"] and "COREGA" in t["name"])
    assert (corega["paid"], corega["free"], corega["regular"]) == (1, 1, "28,99")
    assert all(not (t["paid"] == 10) for t in tiles)


def test_page_dates_range():
    assert page_dates("PONIEDZIAŁEK – ŚRODA 30.11-2.12", 2026) == (date(2026, 11, 30), date(2026, 12, 2))
    assert page_dates("brak dat", 2026) == (None, None)


@pytest.mark.parametrize("name,ok", [
    ("WSZYSTKIE PIWA DESPERADOS", True), ("KREM MOCUJĄCY DO PROTEZ COREGA, 70 G", True),
    ("DOWOINIE<", False), ("DRUGI ZA", False), ("TERAZ TANIEJ", False), ("ZKARTĄ LUB", False),
    ("'DOISZNE S", False), ("PONIEDZIAŁEK", False), ("46% TANIEJ", False), ("WSZYSTKIE", False),
    ("WSZYSTKIE RYŻE", True), ("WSZYSTKIE AB", False), ("PIWO ŻATECKY", True),
])
def test_plausible_name(name, ok):
    from src.extract import plausible_name
    assert plausible_name(name) is ok


# ---------------- Auchan: OCR prawdziwych stron gazetki ----------------

def _auchan(page):
    from src.extract import OBox
    d = json.load(open(os.path.join(FX, "auchan_ocr_2026-11-30.json"), encoding="utf-8"))["pages"][page]
    return [OBox(b[0][0], b[0][1], b[0][2], b[0][3], b[1], b[2]) for b in d["boxes"]], d["w"], d["h"]


def test_auchan_price_rule_and_text_rule():
    from src.extract import auchan_offers_from_boxes, auchan_section_dates
    boxes, w, h = _auchan("p3")
    tiles = {t["name"]: t for t in auchan_offers_from_boxes(boxes, w, h)}
    assert (tiles["Praliny Toffifee Storck"]["paid"], tiles["Praliny Toffifee Storck"]["free"]) == (2, 1)
    assert tiles["Praliny Toffifee Storck"]["method"] == "price"          # 6,65 × 3 = 9,98 × 2
    assert tiles["Ciastka Oreo"]["method"] == "text" and tiles["Ciastka Oreo"]["cheapest_free"]
    heinz = next(t for n, t in tiles.items() if "Heinz" in n)               # „1+1 za 1 zł” to NIE gratis…
    assert heinz["second_price"] == 100 and heinz["regular"] == "15,98"     # …tylko „drugi za 1 zł” (8,49×2 = 15,98+1)
    oreo = tiles["Ciastka Oreo"]
    assert auchan_section_dates(boxes, oreo["x"], oreo["y"], w, 2026) == (date(2026, 11, 30), date(2026, 12, 2))


def test_auchan_page6():
    from src.extract import auchan_offers_from_boxes
    boxes, w, h = _auchan("p6")
    names = {t["name"] for t in auchan_offers_from_boxes(boxes, w, h)}
    assert {"Woda Żywiec Zdrój", "Makarony", "Produkty kuchni azjatyckiej"} <= names



# ---------------- „drugi za 1 zł” ----------------

from src.normalize import parse_second_for


@pytest.mark.parametrize("text,ok", [
    ("DRUGI ZA 1zł", True), ("Drugi tańszy produkt za 1 zł", True), ("1+1 za 1 zł", True),
    ("drugi za 1,99 zł", False), ("drugi za 5 zł", False), ("DRUGI ZA 10 zł", False), ("1+1 GRATIS", False),
])
def test_second_for_detection(text, ok):
    assert (parse_second_for(text) is not None) is ok


def test_second_for_pricing_and_record():
    p = parse_second_for("drugi za 1 zł")
    assert p.label == "DRUGI ZA 1 ZŁ" and not p.is_equal and p.type_code == "drugi-za-1zl"
    pr = compute_pricing(p, regular_unit_grosz=1095)
    assert (pr.bundle_price_grosz, pr.effective_unit_price_grosz, pr.savings_grosz) == (1195, 598, 995)
    assert parse_promo("drugi za 1 zł") is None          # to nie jest darmowy produkt


def test_biedronka_second_for_tile():
    boxes, w, h = _bied_page("4c6e08c1-image.png")
    t = next(t for t in biedronka_offers_from_boxes(boxes, w, h) if t.get("second_price"))
    assert "COCA-COLA" in t["name"] and t["regular"] == "10,95" and t["limit"] == "4 szt. dziennie"


# ---------------- Rossmann (Publitas) ----------------

def test_rossmann_dates_and_matching():
    from src.adapters.rossmann import leaflet_dates, match_promos_to_products
    # tekst w formacie warstwy tekstowej gazetki z 26.11.2026 (hasło promocji dopisane na potrzeby testu)
    text = ("Promocja trwa 26.11.2026-02.12.2026 lub do wyczerpania zapasów. MEGA! 2+2 GRATIS "
            "Winston, karma pełnoporcjowa dla kotów, z dziczyzną i kaczką, 100 g 100 g = 0,99 zł "
            "Najniższa cena z 30 dni przed obniżką: 1149 Frosch, płyn do mycia szyb, 500 ml")
    assert leaflet_dates(text) == (date(2026, 11, 26), date(2026, 12, 2))
    prods = [{"title": "WINSTON, Pyszny posiłek, karma pełnoporcjowa mokra dla dorosłych kotów, 100 g", "price": "1.59"},
             {"title": "Frosch, płyn do mycia szyb, 500 ml", "price": "11.49"}]
    m, amb = match_promos_to_products(text, prods)
    assert len(m) == 1 and m[0][0].label == "2+2 GRATIS" and m[0][1]["title"].startswith("WINSTON")
    m2, _ = match_promos_to_products("MEGA! Cena regularna 1,59 Winston, karma", prods)
    assert m2 == []


# ---------------- rabat ≥ 50% na produkt ----------------

from src.normalize import parse_discount


@pytest.mark.parametrize("args,label", [
    (("-50%",), "-50%"), (("-60% taniej",), "-60%"), (("55% taniej",), "-55%"), (("", 899, 1798), "-50%"),
    (("46% TANIEJ",), None), (("-50% na drugi produkt",), None), (("DRUGI 50% TANIEJ",), None),
    (("do -70%",), None), (("-25% PRZY ZAKUPIE 2 SZT.",), None), (("2+2 gratis -50%",), None),
    (("", 1000, 1500), None),
])
def test_discount_detection(args, label):
    p = parse_discount(*args)
    assert (p.label if p else None) == label


def test_discount_pricing():
    p = parse_discount("-50%")
    pr = compute_pricing(p, regular_unit_grosz=1099)
    assert (pr.bundle_price_grosz, pr.savings_grosz) == (550, 549)
    pr = compute_pricing(p, regular_unit_grosz=1798, bundle_grosz=899)
    assert (pr.bundle_price_grosz, pr.effective_unit_price_grosz, pr.savings_grosz) == (899, 899, 899)


def test_lidl_discount_blocks_skip_multibuy_neighbour():
    bl = [Block(0, 0, 80, 30, "-60%"),
          Block(0, 40, 220, 100, "Kurczak filety z piersi 1 kg * cena przed obniżką/ cena poza promocją: 1 kg = 36,99"),
          Block(300, 0, 380, 30, "-50%"),
          Block(300, 40, 520, 100, "Lody waniliowe 1 l Cena za 1 szt. przy zakupie 2 szt. * cena przed obniżką: 9,99")]
    got = [(o["promo"].label, o["name"], o["regular"]) for o in lidl_offers_from_blocks(bl)]
    assert got == [("-60%", "Kurczak filety z piersi 1 kg", "36,99")]


def test_auchan_discount_single_item():
    from src.extract import auchan_offers_from_boxes
    boxes, w, h = _auchan("p3")
    bat = next(t for t in auchan_offers_from_boxes(boxes, w, h) if t["name"].startswith("Baterie"))
    assert bat["discount_pct"] == 55 and bat["free"] == 0


# --- Stokrotka (prawdziwe dane: PDF „Supermarket” 26.11–2.12.2026, lista gazetek 2.12.2026) ---

def _stok_page(n):
    from src.extract import stokrotka_offers_from_page
    fx = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "stokrotka_pdf_2026-12-02.json"),
                        encoding="utf-8"))[str(n)]
    return stokrotka_offers_from_page([Block(*w) for w in fx["words"]], [Block(*b) for b in fx["blocks"]])


def test_stokrotka_gratis_and_section_dates():
    got = {(o["name"], o["promo"].label, o["dates_text"]) for o in _stok_page(6)}
    assert ("AWOKADO", "1+1 GRATIS", "26-28.11") in got
    assert ("OLIWA Z OLIWEK EXTRA VIRGIN SPARTA GROVES", "1+1 GRATIS", "30.11-2.12") in got
    assert len(got) == 5


def test_stokrotka_second_for_1zl_and_unequal():
    got = {(o["name"], o["promo"].label) for o in _stok_page(10)}
    assert ("ŻEL POD PRYSZNIC, DEZODORANT FA", "DRUGI ZA 1 ZŁ") in got
    assert ("PIWO TYSKIE GRONIE, 0%", "5+5 GRATIS") in got
    assert ("PIWO GUBERNIJA", "3+2 GRATIS") in got


def test_stokrotka_discount_on_second_item_excluded():
    # „-50% drugie tańsze”, „-50% trzecia”, „-70% druga tańsza” — rabaty na kolejną sztukę, nie na produkt
    for n in (42, 60):
        assert not any(o["promo"].discount_pct for o in _stok_page(n))
    labels = {(o["name"], o["promo"].label) for o in _stok_page(60)}
    assert ("PŁYN DO WC DOMESTOS", "1+1 GRATIS") in labels


def test_stokrotka_dates_and_leaflet_list():
    from src.adapters.stokrotka import parse_leaflet_list
    from src.extract import stokrotka_dates, stokrotka_name
    assert stokrotka_dates("30.11-2.12", 2026) == (date(2026, 11, 30), date(2026, 12, 2))
    assert stokrotka_dates("26-28.11", 2026) == (date(2026, 11, 26), date(2026, 11, 28))
    assert stokrotka_name("1/2 LITRA PIWA ZAWIERA 25 GRAMÓW") == (None, None)
    assert stokrotka_name("KAWA MIELONA EDUSCHO FAMILY 250 g Gratis nalicza się przy kasie.") == \
        ("KAWA MIELONA EDUSCHO FAMILY", "250 g")
    html = open(os.path.join(os.path.dirname(__file__), "fixtures", "stokrotka_lista_2026-12-02.html"),
                encoding="utf-8").read()
    ls = {l["slug"]: l for l in parse_leaflet_list(html)}
    assert ls["supermarket-1479"]["valid_from"] == date(2026, 11, 26)
    assert ls["supermarket-1479"]["valid_to"] == date(2026, 12, 2)
    assert "market-1478" in ls and len(ls) == 9


def _bied_names_0312():
    from src.adapters.leaflet_ocr import _badge_lookup
    d = json.load(open(os.path.join(FX, "biedronka_ocr_2026-12-03.json"), encoding="utf-8"))["pages"]
    out = {}
    for c in d.values():
        boxes = [OBox(*b) for b in c["boxes"]]
        bm, dg = c.get("badges", {}), c.get("digits", {})
        for t in biedronka_offers_from_boxes(
                boxes, c["w"], c["h"],
                read_badge=lambda x0, y0, x1, y1, _b=boxes, _m=bm: _badge_lookup(_b, _m, x0, y0, x1, y1),
                read_digits=lambda x0, y0, x1, y1, _d=dg: _d.get(f"{x0},{y0},{x1},{y1}")):
            out[t["name"]] = (t["paid"], t["free"])
    return out


def test_biedronka_names_above_badge_and_small_print():
    # prawdziwe strony z 3.12.2026: nazwa nad znaczkiem albo tylko w opisie drobnym drukiem
    names = _bied_names_0312()
    assert names.get("SOK JABŁKOWY RIVIVA 1L") == (4, 2)
    assert names.get("WSZYSTKIE PRODUKTY LAY'S") == (2, 1)
    assert names.get("Śledzik na raz Lisner; 100g") == (2, 1)


# --- Dino (prawdziwe dane 3.12.2026: OCR stron + hotspoty z API sklepu) ---

def _dino_tiles(key):
    from src.extract import dino_offers_from_page
    fx = json.load(open(os.path.join(FX, "dino_ocr_2026-12-03.json"), encoding="utf-8"))[key]
    return dino_offers_from_page([OBox(*b) for b in fx["boxes"]], fx["w"], fx["h"], fx["hotspots"])


def test_dino_name_from_hotspot_with_regular_price():
    t = {(x["paid"], x["free"]): x for x in _dino_tiles("374_1")}
    assert t[(3, 3)]["name"] == "Mleko UHT 3,2% Łaciate 1l" and t[(3, 3)]["regular"] == "4,49"
    t = {(x["paid"], x["free"]): x for x in _dino_tiles("375_2")}
    assert t[(4, 2)]["name"] == "Figurka Mikołaj Deliss 60g"   # kod „BN26” usunięty


def test_dino_multi_variant_keeps_ocr_name():
    t = _dino_tiles("374_7")[0]
    assert (t["paid"], t["free"]) == (2, 1)
    assert t["name"] == "Baton Mars, Snickers, Twix Xtra" and t["pack"] == "3 rodzaje, 75 g"


def test_dino_no_guessing_on_truncated_description():
    names = [x["name"] for x in _dino_tiles("374_46")]
    assert "Daktyle z pestką na tacce Dr. Ensa 200g" in names
    assert not any(n and "makadamia" in n for n in names)   # inny produkt tej samej marki — nie zgadujemy


def test_auchan_new_badge_layout_2026_12():
    # prawdziwy OCR gazetki Auchan 17–23.12.2026: znaczek „2+1 GRATIS”, opis pod ceną regularną
    from src.extract import auchan_badge_offers
    d = json.load(open(os.path.join(FX, "auchan_ocr_2026-12-23.json"), encoding="utf-8"))
    got = {}
    for c in d.values():
        for t in auchan_badge_offers([OBox(*b) for b in c["boxes"]], c["w"], c["h"]):
            got[t["name"]] = (t["paid"], t["free"], t["regular"])
    assert got["Czekolada Wedel"] == (2, 1, "7,98")
    assert got["Masło Polskie ekstra, Mlekovita"] == (2, 1, "5,98")
    assert got["Piwo Beck's"][:2] == (5, 1)
    assert not any("Torebki" in n or "Chrzan" in n for n in got)   # „trzeci najtańszy za grosz” to nie GRATIS


def test_page_dates_across_new_year():
    # gazetka Biedronki od 29.12.2026: „30.12-2.01” to 30.12.2026–2.01.2027 (błąd z 1–2.01.2027)
    assert page_dates("PONIEDZIAŁEK – PIĄTEK 30.12-2.01", date(2026, 12, 29)) == (date(2026, 12, 30), date(2027, 1, 2))
    assert page_dates("TYLKO W PIĄTEK 2.01", date(2026, 12, 29)) == (date(2027, 1, 2), date(2027, 1, 2))
