"""Rejestr adapterów. Każda sieć ma osobny adapter z wspólnym interfejsem (base.Adapter)."""
from .aldi import AldiAdapter
from .kaufland import KauflandAdapter
from .leaflet_ocr import BiedronkaAdapter, LidlAdapter
from .netto import NettoAdapter

REGISTRY = {
    "kaufland": KauflandAdapter,
    "aldi": AldiAdapter,
    "netto": NettoAdapter,
    "lidl": LidlAdapter,
    "biedronka": BiedronkaAdapter,
}
