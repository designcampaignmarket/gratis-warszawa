"""Rejestr adapterów. Każda sieć ma osobny adapter z wspólnym interfejsem (base.Adapter)."""
from .aldi import AldiAdapter
from .auchan import AuchanAdapter
from .kaufland import KauflandAdapter
from .leaflet_ocr import BiedronkaAdapter, LidlAdapter
from .netto import NettoAdapter
from .rossmann import RossmannAdapter
from .stokrotka import StokrotkaAdapter
from .dino import DinoAdapter

REGISTRY = {
    "kaufland": KauflandAdapter,
    "aldi": AldiAdapter,
    "netto": NettoAdapter,
    "lidl": LidlAdapter,
    "biedronka": BiedronkaAdapter,
    "auchan": AuchanAdapter,
    "rossmann": RossmannAdapter,
    "stokrotka": StokrotkaAdapter,
    "dino": DinoAdapter,
}
