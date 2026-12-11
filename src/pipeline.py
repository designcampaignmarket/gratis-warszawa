"""Gratis Warszawa — zbieranie promocji N+M GRATIS i budowa site/data/offers.json.

Użycie:
    python -m src.pipeline --region Warsaw --output site/data/offers.json
    python -m src.pipeline --store aldi --store netto --dry-run
    python -m src.pipeline --force          # ignoruje cache przetworzonych gazetek
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
from datetime import date, datetime

from .adapters.base import AdapterResult, to_record
from .discover import build_adapters, load_sources
from .http_client import SourceBlocked
from .normalize import TZ, dedupe, offer_status, today_warsaw
from .quality import clean_product_name, complete_name, merge_near_duplicates
from .validate import ValidationFailed, validate_document

log = logging.getLogger("gratis")
SCHEMA_VERSION = "1.0"


def load_previous(path: str) -> dict | None:
    """Poprzedni, poprawny offers.json albo None (brak / niepoprawny JSON / błąd schematu)."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        validate_document(doc)
        return doc
    except (OSError, json.JSONDecodeError, ValidationFailed) as e:
        log.warning("Poprzedni plik %s jest niepoprawny — pomijam (%s)", path, e)
        return None


def _not_expired(o: dict, today: date) -> bool:
    return date.fromisoformat(o["valid_to"]) >= today


def build_document(store_runs: list[tuple[dict, AdapterResult | None, str | None]],
                   previous: dict | None, now: datetime, allow_images: bool = False,
                   skipped_stores: set[str] | None = None) -> tuple[dict | None, list[dict]]:
    """Łączy wyniki adapterów z poprzednim stanem.

    store_runs: (konfiguracja_sieci, wynik|None, błąd|None); wynik None + błąd None = nieobsługiwana.
    Zwraca (dokument | None przy pełnej awarii z istniejącym poprzednim plikiem, lista do weryfikacji).
    """
    today = today_warsaw(now)
    now_iso = now.astimezone(TZ).isoformat(timespec="seconds")
    prev_offers = previous["offers"] if previous else []
    prev_sources = {s["store"]: s for s in (previous["sources"] if previous else [])}
    skipped_stores = skipped_stores or set()

    offers: list[dict] = []
    sources: list[dict] = []
    review: list[dict] = []
    attempted = succeeded = 0

    for cfg, result, error in store_runs:
        name = cfg["name"]
        prev_src = prev_sources.get(name, {})
        if name in skipped_stores:  # sieć nie uruchomiona w tym przebiegu (--store)
            offers += [o for o in prev_offers if o["store"] == name and _not_expired(o, today)]
            if prev_src:
                sources.append(prev_src)
            continue
        if result is None and error is None:
            sources.append({"store": name, "status": "unsupported", "last_success_at": None,
                            "checked_at": str(cfg.get("last_checked") or "") or None,
                            "error_summary": cfg.get("restrictions"), "offer_count": 0, "review_count": 0,
                            "source_url": cfg.get("url"), "note": cfg.get("source_type")})
            continue
        attempted += 1
        if error is not None or (result is not None and result.status == "error"):
            # częściowa awaria: zachowaj potwierdzone, niewygasłe oferty tej sieci jako nieodświeżone
            kept = []
            for o in prev_offers:
                if o["store"] == name and _not_expired(o, today):
                    o = dict(o)
                    o["verification_status"] = "stale"
                    kept.append(o)
            offers += kept
            sources.append({"store": name, "status": "error",
                            "last_success_at": prev_src.get("last_success_at"),
                            "checked_at": now_iso,
                            "error_summary": (error or (result.error_summary if result else None) or "Błąd")[:300],
                            "offer_count": len(kept), "review_count": 0, "source_url": cfg.get("url"),
                            "note": "Pokazano ostatnie potwierdzone oferty (nieodświeżone)" if kept else None})
            continue

        succeeded += 1
        publish = cfg.get("publish", True)
        store_offers = []
        for raw in result.offers:
            cleaned = clean_product_name(raw.product_name_pl)
            if cleaned and raw.promo.discount_pct is not None and raw.source_type == "official_ocr" \
                    and len(cleaned.split()) < 2:
                cleaned = None  # rabat z OCR z jednowyrazową nazwą to zwykle napis z opakowania
            if cleaned is None:
                review.append({"store": name, "status": "needs_review", "reason": "nieczytelna nazwa produktu",
                               "product_name_pl": raw.product_name_pl, "promo_label": raw.promo.label,
                               "valid_from": str(raw.valid_from), "valid_to": str(raw.valid_to),
                               "source_url": raw.source_url, "evidence_text": raw.evidence_text[:400]})
                continue
            if raw.source_type == "official_ocr":
                cleaned = complete_name(cleaned, raw.evidence_text)
            raw.product_name_pl = cleaned
            rec = to_record(raw, now_iso, allow_images=allow_images)
            st = offer_status(raw.valid_from, raw.valid_to, today)
            if st == "expired":
                continue
            if st == "unknown" or not publish:
                review.append({"store": name, "status": "needs_review", "reason":
                               "nieznany termin" if st == "unknown" else "źródło w trybie weryfikacji",
                               **{k: rec[k] for k in ("product_name_pl", "promo_label", "valid_from",
                                                      "valid_to", "source_url", "evidence_text")}})
                continue
            store_offers.append(rec)
        store_offers = merge_near_duplicates(dedupe(store_offers))
        review += result.review
        offers += store_offers
        status = result.status if result.status in ("ok", "partial") else "ok"
        sources.append({"store": name, "status": status, "last_success_at": now_iso,
                        "checked_at": result.checked_at, "error_summary": result.error_summary,
                        "offer_count": len(store_offers),
                        "review_count": sum(1 for r in review if r.get("store") == name),
                        "source_url": cfg.get("url"),
                        "note": cfg.get("note") if publish else "Odczyt automatyczny — wyniki czekają na weryfikację"})

    if attempted and not succeeded and previous is not None:
        return None, review  # pełna awaria: nie nadpisujemy działającego pliku

    offers = dedupe(offers)
    offers.sort(key=lambda o: (o["valid_to"], o["store"], o["product_name_pl"]))
    doc = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso,
        "last_success_at": now_iso if succeeded else (previous or {}).get("last_success_at"),
        "offers": offers,
        "sources": sources,
    }
    validate_document(doc)
    return doc, review


def prune_images(doc: dict, img_dir: str) -> int:
    """Usuwa wycinki gazetek, do których nie odwołuje się żadna oferta (ograniczenie rozrostu repozytorium)."""
    used = {o["image_url"] for o in doc["offers"] if (o.get("image_url") or "").startswith("img/")}
    removed = 0
    if not os.path.isdir(img_dir):
        return 0
    for root, _, files in os.walk(img_dir):
        for f in files:
            rel = "img/" + os.path.relpath(os.path.join(root, f), img_dir).replace(os.sep, "/")
            if f.endswith(".jpg") and rel not in used:
                os.remove(os.path.join(root, f))
                removed += 1
    return removed


def write_json_atomic(path: str, data) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    shutil.move(tmp, path)


def run(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Gratis Warszawa — pipeline promocji")
    ap.add_argument("--region", default="Warsaw")
    ap.add_argument("--output", default="site/data/offers.json")
    ap.add_argument("--review-output", default=None, help="domyślnie review.json obok --output")
    ap.add_argument("--sources", default=None)
    ap.add_argument("--store", action="append", help="uruchom tylko wybraną sieć (można powtórzyć)")
    ap.add_argument("--dry-run", action="store_true", help="nie zapisuje plików, tylko raport")
    ap.add_argument("--force", action="store_true", help="ignoruj cache przetworzonych gazetek")
    ap.add_argument("--cache-dir", default=".cache")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.region.lower() not in ("warsaw", "warszawa"):
        log.error("Obsługiwany jest tylko region Warszawa (Warsaw).")
        return 2

    sources = load_sources(args.sources) if args.sources else load_sources()
    if args.force and os.path.isdir(args.cache_dir):
        shutil.rmtree(args.cache_dir)
    pairs = build_adapters(sources, cache_dir=args.cache_dir)
    skipped = {cfg["name"] for cfg, _ in pairs if args.store and cfg["id"] not in args.store}

    runs = []
    for cfg, adapter in pairs:
        if cfg["name"] in skipped:
            runs.append((cfg, None, None))
            continue
        if adapter is None:
            runs.append((cfg, None, None))
            continue
        log.info("▶ %s", cfg["name"])
        try:
            res = adapter.fetch()
            log.info("  %s: status=%s, ofert=%d, do weryfikacji=%d", cfg["name"], res.status,
                     len(res.offers), len(res.review))
            runs.append((cfg, res, None))
        except SourceBlocked as e:
            log.error("  %s: zablokowano (403) — adapter zatrzymany: %s", cfg["name"], e)
            runs.append((cfg, None, f"Dostęp zablokowany (403) — adapter zatrzymany"))
        except Exception as e:  # awaria jednej sieci nie blokuje pozostałych
            log.exception("  %s: błąd", cfg["name"])
            runs.append((cfg, None, f"{type(e).__name__}: {e}"[:300]))

    previous = load_previous(args.output)
    now = datetime.now(TZ)
    doc, review = build_document(runs, previous, now, allow_images=bool(sources.get("allow_images")),
                                 skipped_stores=skipped)
    if doc is None:
        log.error("Pełna awaria wszystkich źródeł — pozostawiam poprzedni %s bez zmian.", args.output)
        return 0
    cur = sum(1 for o in doc["offers"] if offer_status(
        date.fromisoformat(o["valid_from"]) if o["valid_from"] else None,
        date.fromisoformat(o["valid_to"]), today_warsaw(now)) == "current")
    log.info("Razem ofert: %d (aktualne: %d), do weryfikacji: %d", len(doc["offers"]), cur, len(review))
    if args.dry_run:
        for o in doc["offers"][:50]:
            log.info("  [%s] %s — %s (%s–%s)", o["store"], o["product_name_pl"], o["promo_label"],
                     o["valid_from"], o["valid_to"])
        return 0
    write_json_atomic(args.output, doc)
    img_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(args.output))), "img")
    log.info("Usunięto nieużywanych wycinków: %d", prune_images(doc, img_dir))
    review_path = args.review_output or os.path.join(os.path.dirname(args.output), "review.json")
    write_json_atomic(review_path, {"generated_at": doc["generated_at"], "items": review})
    return 0


if __name__ == "__main__":
    sys.exit(run())
