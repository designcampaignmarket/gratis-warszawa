"""Wczytanie config/sources.yaml i utworzenie adapterów dla włączonych sieci."""
from __future__ import annotations

import os

import yaml

from .adapters import REGISTRY

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SOURCES = os.path.join(ROOT, "config", "sources.yaml")


def load_sources(path: str = DEFAULT_SOURCES) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_adapters(sources: dict, only: list[str] | None = None, cache_dir: str | None = None):
    """Zwraca listę (konfiguracja_sieci, adapter|None). None = sieć nieobsługiwana."""
    out = []
    for s in sources["stores"]:
        if only and s["id"] not in only:
            continue
        cls = REGISTRY.get(s.get("adapter") or "")
        if s.get("enabled") and cls:
            out.append((s, cls(s.get("options") or {}, cache_dir=cache_dir)))
        else:
            out.append((s, None))
    return out
