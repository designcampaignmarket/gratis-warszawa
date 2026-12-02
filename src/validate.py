"""Walidacja offers.json: JSON Schema + reguły logiczne (daty, ceny, spójność)."""
from __future__ import annotations

import json
import os
from datetime import date

from jsonschema import Draft202012Validator, FormatChecker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_PATH = os.path.join(ROOT, "schemas", "offers.schema.json")


class ValidationFailed(Exception):
    pass


def _schema():
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        return json.load(f)


def validate_document(doc: dict) -> None:
    v = Draft202012Validator(_schema(), format_checker=FormatChecker())
    errors = sorted(v.iter_errors(doc), key=lambda e: list(e.path))
    if errors:
        e = errors[0]
        raise ValidationFailed(f"{'/'.join(map(str, e.path))}: {e.message} (łącznie błędów: {len(errors)})")
    ids = set()
    for o in doc["offers"]:
        if o["id"] in ids:
            raise ValidationFailed(f"Duplikat id {o['id']}")
        ids.add(o["id"])
        if o["valid_from"] and date.fromisoformat(o["valid_from"]) > date.fromisoformat(o["valid_to"]):
            raise ValidationFailed(f"{o['id']}: valid_from > valid_to")
        b, r, n = o["bundle_price_grosz"], o["regular_unit_price_grosz"], o["paid_qty"]
        kind = o.get("promo_kind", "gratis")
        second = kind == "second_for"
        if b is not None and r is not None and b > (r * 2 if second else r * n) + 2:
            raise ValidationFailed(f"{o['id']}: cena zestawu wyższa niż cena regularna zestawu")
        if kind == "discount":
            expected = f"-{o.get('discount_pct')}%"
        else:
            expected = "DRUGI ZA 1 ZŁ" if second else f"{o['paid_qty']}+{o['free_qty']} GRATIS"
        if o["promo_label"] != expected:
            raise ValidationFailed(f"{o['id']}: niespójna etykieta promocji")


def validate_file(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)   # json.JSONDecodeError przy niepoprawnym JSON
    validate_document(doc)
    return doc
