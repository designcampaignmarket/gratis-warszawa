"""Testy pipeline: awarie, pełna awaria, puste wyniki, duplikaty, wygasanie, niepoprawny JSON."""
import json
from datetime import date, datetime

import pytest

from src.adapters.base import AdapterResult, RawOffer
from src.normalize import TZ, parse_promo
from src.pipeline import build_document, load_previous, run, write_json_atomic
from src.validate import ValidationFailed, validate_document

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=TZ)
ALDI = {"id": "aldi", "name": "Aldi", "url": "https://www.aldi.pl/oferty.html"}
NETTO = {"id": "netto", "name": "Netto", "url": "https://www.netto.pl/gazetka-netto/"}
CARREFOUR = {"id": "carrefour", "name": "Carrefour", "url": "https://www.carrefour.pl/gazetka-handlowa",
             "restrictions": "brak źródła"}
LIDL = {"id": "lidl", "name": "Lidl", "publish": False, "url": "https://www.lidl.pl"}


def raw(store="Aldi", name="Mięso mielone", promo="1+1 GRATIS", vf=date(2026, 11, 30), vt=date(2026, 12, 6),
        price=1099, region="PL (oferta ogólnopolska)"):
    return RawOffer(store=store, product_name_pl=name, promo=parse_promo(promo), valid_from=vf, valid_to=vt,
                    source_url="https://www.aldi.pl/oferty.html", evidence_text=f"{name} {promo}",
                    source_type="official_structured", confidence=0.95, regular_unit_grosz=price,
                    pack_size="500 g", region=region)


def result(store, offers, status="ok"):
    r = AdapterResult(store=store, offers=offers)
    r.status = status
    return r


def test_basic_document_valid():
    doc, review = build_document([(ALDI, result("Aldi", [raw()]), None), (CARREFOUR, None, None)], None, NOW)
    assert len(doc["offers"]) == 1
    assert doc["offers"][0]["bundle_price_grosz"] == 1099
    src = {s["store"]: s for s in doc["sources"]}
    assert src["Aldi"]["status"] == "ok" and src["Carrefour"]["status"] == "unsupported"
    validate_document(doc)


def test_rerun_no_duplicates():
    runs = [(ALDI, result("Aldi", [raw(), raw()]), None)]
    doc1, _ = build_document(runs, None, NOW)
    doc2, _ = build_document(runs, doc1, NOW)
    assert len(doc1["offers"]) == len(doc2["offers"]) == 1
    assert doc1["offers"][0]["id"] == doc2["offers"][0]["id"]


def test_flavours_not_merged():
    doc, _ = build_document([(ALDI, result("Aldi", [raw(name="Jogurt truskawkowy"),
                                                    raw(name="Jogurt waniliowy")]), None)], None, NOW)
    assert len(doc["offers"]) == 2


def test_expired_and_future_and_unknown():
    offers = [raw(name="Stara", vf=date(2026, 11, 20), vt=date(2026, 11, 29)),
              raw(name="Przyszła", vf=date(2026, 12, 7), vt=date(2026, 12, 13)),
              raw(name="Bez terminu", vf=date(2026, 11, 30), vt=None)]
    doc, review = build_document([(ALDI, result("Aldi", offers), None)], None, NOW)
    names = [o["product_name_pl"] for o in doc["offers"]]
    assert names == ["Przyszła"]
    assert any(r["product_name_pl"] == "Bez terminu" for r in review)


def test_one_store_fails_keeps_previous_as_stale():
    doc1, _ = build_document([(ALDI, result("Aldi", [raw()]), None),
                              (NETTO, result("Netto", [raw(store="Netto", name="Nivea")]), None)], None, NOW)
    doc2, _ = build_document([(ALDI, None, "SourceError: timeout"),
                              (NETTO, result("Netto", [raw(store="Netto", name="Nivea")]), None)], doc1, NOW)
    aldi = [o for o in doc2["offers"] if o["store"] == "Aldi"]
    assert len(aldi) == 1 and aldi[0]["verification_status"] == "stale"
    src = {s["store"]: s for s in doc2["sources"]}
    assert src["Aldi"]["status"] == "error" and src["Aldi"]["last_success_at"] == doc1["generated_at"]
    assert src["Netto"]["status"] == "ok"


def test_stale_offers_still_expire():
    doc1, _ = build_document([(ALDI, result("Aldi", [raw()]), None)], None, NOW)
    later = datetime(2026, 12, 8, 6, 0, tzinfo=TZ)
    doc2, _ = build_document([(ALDI, None, "403"), (NETTO, result("Netto", []), None)], doc1, later)
    assert doc2["offers"] == []


def test_full_failure_does_not_overwrite():
    doc1, _ = build_document([(ALDI, result("Aldi", [raw()]), None)], None, NOW)
    doc2, _ = build_document([(ALDI, None, "SourceBlocked"), (NETTO, None, "timeout")], doc1, NOW)
    assert doc2 is None


def test_empty_success_is_honest_empty():
    doc, _ = build_document([(ALDI, result("Aldi", []), None)], None, NOW)
    assert doc["offers"] == [] and doc["sources"][0]["status"] == "ok"
    assert doc["sources"][0]["offer_count"] == 0


def test_review_mode_source_not_published():
    doc, review = build_document([(LIDL, result("Lidl", [raw(store="Lidl")], status="partial"), None)], None, NOW)
    assert doc["offers"] == [] and len(review) == 1
    assert doc["sources"][0]["status"] == "partial"


def test_invalid_previous_json_ignored(tmp_path):
    p = tmp_path / "offers.json"
    p.write_text("{ to nie jest json", encoding="utf-8")
    assert load_previous(str(p)) is None
    p.write_text(json.dumps({"schema_version": "1.0"}), encoding="utf-8")
    assert load_previous(str(p)) is None


def test_validation_rejects_negative_price_and_http():
    doc, _ = build_document([(ALDI, result("Aldi", [raw()]), None)], None, NOW)
    bad = json.loads(json.dumps(doc))
    bad["offers"][0]["regular_unit_price_grosz"] = -5
    with pytest.raises(ValidationFailed):
        validate_document(bad)
    bad = json.loads(json.dumps(doc))
    bad["offers"][0]["source_url"] = "http://niebezpieczny.pl"
    with pytest.raises(ValidationFailed):
        validate_document(bad)


def test_region_must_be_warsaw():
    assert run(["--region", "Krakow", "--dry-run"]) == 2


def test_atomic_write(tmp_path):
    p = tmp_path / "a" / "x.json"
    write_json_atomic(str(p), {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}


def test_prune_images(tmp_path):
    from src.pipeline import prune_images
    d = tmp_path / "img" / "biedronka"
    d.mkdir(parents=True)
    (d / "aaaaaaaaaaaaaaaa.jpg").write_bytes(b"x")
    (d / "bbbbbbbbbbbbbbbb.jpg").write_bytes(b"x")
    doc = {"offers": [{"image_url": "img/biedronka/aaaaaaaaaaaaaaaa.jpg"}, {"image_url": None}]}
    assert prune_images(doc, str(tmp_path / "img")) == 1
    assert (d / "aaaaaaaaaaaaaaaa.jpg").exists() and not (d / "bbbbbbbbbbbbbbbb.jpg").exists()


def test_image_paths_in_schema():
    doc, _ = build_document([(ALDI, result("Aldi", [raw()]), None)], None, NOW, allow_images=True)
    ok = json.loads(json.dumps(doc))
    ok["offers"][0]["image_url"] = "img/biedronka/0123456789abcdef.jpg"
    validate_document(ok)
    bad = json.loads(json.dumps(doc))
    bad["offers"][0]["image_url"] = "img/../../etc.jpg"
    with pytest.raises(ValidationFailed):
        validate_document(bad)


# --- kontrola jakości (przegląd 10.12.2026: błędy znalezione w opublikowanych danych) ---

def test_clean_product_name_fixes_and_rejects():
    from src.quality import clean_product_name as c
    assert c("LUB MASŁO EKSTRA ŁACIATE 200 G") == "MASŁO EKSTRA ŁACIATE 200 G"
    assert c("MLEKO UHT WYPASIONE 3,29") == "MLEKO UHT WYPASIONE"
    assert c("PIWOHEINEKEN 3 99") == "PIWO HEINEKEN"
    assert c("ŚRODKI DO PRANIA PERSIL Proszek:") == "ŚRODKI DO PRANIA PERSIL"
    assert c("Banany luzem; kraj pochodzenia zalezności od danej part") == "Banany luzem"
    assert c("WODA MINERALNA CISOWIANKA**") == "WODA MINERALNA CISOWIANKA"
    for junk in ("PRZ KO", "KUP MIN", "OPAKOWANIE", "PRZY ZAKUPIE 6-PAKU", "Serek", "cynamonem 2 suszone"):
        assert c(junk) is None, junk
    assert c("Kokarda wym. 13 cm") == "Kokarda wym. 13 cm"


def test_merge_near_duplicates_joins_pages_and_leaflets():
    from src.quality import merge_near_duplicates
    def o(name, vf, vt, label="8+8 GRATIS", store="Lidl", **kw):
        return {"store": store, "product_name_pl": name, "promo_label": label, "valid_from": vf, "valid_to": vt,
                "regular_unit_price_grosz": kw.get("reg"), "image_url": kw.get("img"), "confidence": 0.8}
    got = merge_near_duplicates([
        o("Harnaś Jasne Pełne 500 ml", "2026-12-10", "2026-12-13"),
        o("Harnaś Jasne Pełne 500 ml", "2026-12-07", "2026-12-13", reg=399),
        o("PIWO KSIĄŻĘCE W PUSZCE", "2026-12-07", "2026-12-13", label="3+1 GRATIS", store="Biedronka"),
        o("PIWO KSIĄŻĘCE W PUSZCE 500 ML", "2026-12-07", "2026-12-13", label="3+1 GRATIS", store="Biedronka"),
        o("Kokarda wym. 13 cm", "2026-12-03", "2026-12-16", label="-50%", store="Kaufland"),
        o("Kokarda wym. 17 cm", "2026-12-03", "2026-12-16", label="-50%", store="Kaufland"),
    ])
    assert len(got) == 4
    harnas = next(x for x in got if x["product_name_pl"].startswith("Harnaś"))
    assert (harnas["valid_from"], harnas["regular_unit_price_grosz"]) == ("2026-12-07", 399)
    assert any(x["product_name_pl"] == "PIWO KSIĄŻĘCE W PUSZCE 500 ML" for x in got)


def test_aldi_section_dates_all_formats():
    from src.adapters.aldi import section_dates
    assert section_dates("pon--niedz--7-13-12-Tanio-i-swiezo", 2026) == (date(2026, 12, 7), date(2026, 12, 13))
    assert section_dates("pon--niedz--30-11-6-12-x", 2026) == (date(2026, 11, 30), date(2026, 12, 6))
    assert section_dates("Od-sr--9-12-Zabawki-dla-kazdego-", 2026) == (date(2026, 12, 9), date(2026, 12, 13))
    assert section_dates("sob--niedz--12-13-12-Super-okazje", 2026) == (date(2026, 12, 12), date(2026, 12, 13))


def test_rossmann_brand_wide_promo():
    from src.adapters.rossmann import match_promos_to_products
    text = ("NIVEA, dwufazowy płyn do demakijażu oczu, 125 ml 100 ml = 7,99 zł 2+1 GRATIS 999 3299 "
            "na produkty NIVEA Cena regularna: 1599")
    m, amb = match_promos_to_products(text, [{"title": "NIVEA, dwufazowy płyn do demakijażu oczu, 125 ml",
                                              "photoSharingUrl": "https://x/y.jpg"}])
    assert not amb and m[0][1]["title"] == "Produkty NIVEA" and m[0][0].label == "2+1 GRATIS"


def test_complete_name_adds_noun_from_tile_text():
    from src.quality import complete_name
    assert complete_name("BIAŁY, 1 KG: DIAMANT, KRÓLEWSKI", "6+4 | BIAŁY; 1 KG: | POLSKI CUKIER; | 6+4") == \
        "CUKIER BIAŁY, 1 KG: DIAMANT, KRÓLEWSKI"
    assert complete_name("DELIKATESOWY MADERO, 400 ML", "1+1 | MADERO, 400 ML | MAJONEZ") == "MAJONEZ DELIKATESOWY MADERO, 400 ML"
    assert complete_name("HALIBUT", "x | MASŁO") == "HALIBUT"
    assert complete_name("MASŁO EKSTRA ŁACIATE", "MLEKO") == "MASŁO EKSTRA ŁACIATE"


def test_merge_keeps_different_pack_sizes_apart():
    from src.quality import merge_near_duplicates
    base = {"store": "Stokrotka", "product_name_pl": "NAPÓJ PEPSI, MIRINDA", "promo_label": "2+1 GRATIS",
            "valid_from": "2026-12-10", "valid_to": "2026-12-16", "regular_unit_price_grosz": None, "confidence": 0.75}
    got = merge_near_duplicates([{**base, "pack_size": "330 ml"}, {**base, "pack_size": "500 ml"}])
    assert len(got) == 2


def test_dino_regular_from_promo_unit_price():
    from src.adapters.dino import regular_from_promo_unit
    assert regular_from_promo_unit("2.66", 4, 2) == 399   # Figurka Mikołaj Deliss: 3,99 zł / 2,66 zł przy 6 szt.
    assert regular_from_promo_unit("1.79", 2, 2) == 359   # Millano: 3,59 zł
