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
