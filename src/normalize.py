"""Rozpoznawanie promocji „N+M gratis”, obliczenia cen i normalizacja rekordów.

Wszystkie kwoty w groszach (int) liczone przez Decimal. Żadnych danych
przykładowych — moduł tylko przetwarza to, co dostarczą adaptery.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Warsaw")

# --------------------------------------------------------------------------
# Tekst
# --------------------------------------------------------------------------

def clean_text(text: str | None) -> str:
    """Normalizuje odstępy i typowe błędy OCR, zachowując polskie znaki."""
    if not text:
        return ""
    t = unicodedata.normalize("NFC", str(text))
    t = t.replace(" ", " ").replace(" ", " ")
    t = t.replace("＋", "+").replace("﹢", "+")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def _fold(text: str) -> str:
    """Małe litery + typowe pomyłki OCR w słowie „gratis”."""
    t = clean_text(text).lower()
    t = re.sub(r"\bgrat[i1l!|]s\b", "gratis", t)
    t = re.sub(r"\bgra7is\b", "gratis", t)
    t = re.sub(r"\bgr[o0]tis\b", "gratis", t)
    t = re.sub(r"najtari?szy|najtarisz", "najtańszy", t)
    return t


def norm_name(name: str) -> str:
    t = clean_text(name).lower()
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("ł", "l")
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


# --------------------------------------------------------------------------
# Rozpoznawanie promocji
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Promo:
    paid_qty: int
    free_qty: int
    matched_text: str
    second_price_grosz: int | None = None   # „drugi za 1 zł”: druga sztuka za tę kwotę (nie gratis)
    discount_pct: int | None = None         # rabat na JEDNĄ sztukę (≥ 50%), nie na drugi produkt

    @property
    def kind(self) -> str:
        if self.discount_pct is not None:
            return "discount"
        return "second_for" if self.second_price_grosz is not None else "gratis"

    @property
    def label(self) -> str:
        if self.discount_pct is not None:
            return f"-{self.discount_pct}%"
        if self.second_price_grosz is not None:
            return "DRUGI ZA 1 ZŁ"
        return f"{self.paid_qty}+{self.free_qty} GRATIS"

    @property
    def type_code(self) -> str:
        if self.discount_pct is not None:
            return "rabat-50"
        return "drugi-za-1zl" if self.second_price_grosz is not None else f"{self.paid_qty}+{self.free_qty}"

    @property
    def is_equal(self) -> bool:
        """Typy główne: 1+1, 2+2, 3+3, 4+4, 5+5 (tylko darmowe sztuki)."""
        return (self.second_price_grosz is None and self.discount_pct is None
                and self.paid_qty == self.free_qty and 1 <= self.paid_qty <= 5)


DISCOUNT_MIN_PCT = 50
# rabat dotyczący drugiej / kolejnej sztuki albo zakupu wielu sztuk — NIE jest rabatem na produkt
MULTI_EXCLUDE = re.compile(r"(drug[ia]|trzeci|kolejn|na\s+2\.|2\.\s*produkt|przy\s+zakupie\s+[2-9]|za\s+[2-9]\s*(szt|opak)|"
                           r"[2-9]\s*(szt|opak)\.?\s*(taniej|za)|w\s+bonach|zwrot|punkt|\d\s*\+\s*\d)", re.I)
PCT_RE = re.compile(r"(?<![\d,.])(?<!do\s)(?<!do\s-)[-–]?\s?(\d{2})\s?%")


def parse_discount(text: str | None, price_grosz: int | None = None, old_grosz: int | None = None,
                   pct_hint: float | None = None) -> Promo | None:
    """Rabat ≥ 50% na pojedynczy produkt. Zwraca None dla rabatów na drugi produkt / zakup wielu sztuk,
    „do -50%” (rabat maksymalny) i gdy procent nie zgadza się z cenami."""
    t = clean_text(text or "").lower()
    if MULTI_EXCLUDE.search(t) or re.search(r"\bdo\s*[-–]?\s?\d{2}\s?%", t):
        return None
    pct = None
    if price_grosz and old_grosz and old_grosz > price_grosz > 0:
        pct = int((Decimal(1) - Decimal(price_grosz) / Decimal(old_grosz)) * 100)  # w dół: bez zawyżania
    if pct is None and pct_hint is not None:
        pct = int(pct_hint)
    if pct is None:
        m = PCT_RE.search(t)
        if m and ("taniej" in t or "-" in m.group(0) or "–" in m.group(0) or "rabat" in t):
            pct = int(m.group(1))
    if pct is None or pct < DISCOUNT_MIN_PCT or pct > 95:
        return None
    return Promo(1, 0, f"-{pct}%", discount_pct=pct)


SECOND_FOR_1 = re.compile(r"(drug[il1]\s*(?:tanszy\s*|tańszy\s*)?(?:produkt\s*)?za\s*1(?![,.\d])\s*z[łl1]"
                          r"|1\s*\+\s*1\s*za\s*1(?![,.\d])\s*z[łl1])", re.I)


def parse_second_for(text: str | None) -> Promo | None:
    """„drugi za 1 zł”, „drugi tańszy produkt za 1 zł”, „1+1 za 1 zł” -> Promo(1, 1, druga sztuka 1,00 zł)."""
    t = clean_text(text or "").lower()
    m = SECOND_FOR_1.search(t)
    return Promo(1, 1, m.group(0), second_price_grosz=100) if m else None


ORDINALS = {
    "drugi": 2, "druga": 2, "drugie": 2,
    "trzeci": 3, "trzecia": 3, "trzecie": 3,
    "czwarty": 4, "czwarta": 4, "czwarte": 4,
    "piąty": 5, "piąta": 5, "piąte": 5,
    "szósty": 6, "szósta": 6, "szóste": 6,
}
WORDNUM = {"jeden": 1, "jedna": 1, "jedno": 1, "dwa": 2, "dwie": 2, "trzy": 3,
           "cztery": 4, "pięć": 5}

# Zwroty, które oznaczają rabat, a NIE darmowy produkt.
EXCLUDE = [
    r"\d+\s*%\s*(taniej\s*)?na\s*(drugi|trzeci|kolejny)",
    r"(drugi|trzeci|kolejny)\s+(produkt\s+)?(tańszy\s+)?(za\s+\d|-?\s*\d+\s*%|\d+\s*%|taniej|za\s+pół)",
    r"zwrot\w*\s+(w\s+)?(bon|punkt|kupon)",
    r"\bw\s+bonach\b",
    r"\bpunkt(y|ów)\b.*\bgratis\b",
]

_N = r"([1-9])"
PATTERNS = [
    # „2+2 GRATIS”, „1 + 1 gratis”, „kup 2+1 gratis”, „2+2 za darmo”
    re.compile(_N + r"\s*\+\s*" + _N + r"\s*(?:szt\.?\s*)?(?:gratis|za\s+darmo)\b"),
    # „kup 2, kolejne 2 gratis”, „kup 2 a kolejne 2 otrzymasz gratis”
    re.compile(r"kup\s+" + _N + r"\s*(?:szt\.?|opak\.?)?\s*,?\s*(?:a\s+)?(?:kolejne|następne|dodatkowe)\s+" + _N
               + r"\s*(?:szt\.?|opak\.?)?\s*(?:otrzymasz\s+|dostaniesz\s+)?(?:gratis|za\s+darmo)"),
    # „przy zakupie 2 szt. 2 gratis”
    re.compile(r"przy\s+zakupie\s+" + _N + r"\s*(?:szt\.?|opak\.?)?\s*,?\s*(?:kolejne\s+|następne\s+)?" + _N
               + r"\s*(?:szt\.?|opak\.?)?\s*(?:gratis|za\s+darmo)"),
]
ORDINAL_RE = re.compile(
    r"(?:(co)\s+)?(" + "|".join(ORDINALS) + r")\s+(?:naj)?(?:tańszy\s+|tanszy\s+)?(?:produkt\s+|sztuka\s+|opakowanie\s+|[a-ząćęłńóśźż]{2,6}\s+[a-ząćęłńóśźż]{2,6}\s+)?(?:gratis|za\s+darmo)\b"
)
WORD_RE = re.compile(
    r"kup\s+(" + "|".join(WORDNUM) + r")\s*,?\s*(?:a\s+)?(?:kolejne|następne)\s+(" + "|".join(WORDNUM)
    + r")\s+(?:gratis|za\s+darmo)"
)


def parse_promo(text: str | None) -> Promo | None:
    """Zwraca Promo albo None. Sam zapis „1+1” bez „gratis” nie wystarcza."""
    t = _fold(text or "")
    if "gratis" not in t and "za darmo" not in t:
        return None
    for ex in EXCLUDE:
        if re.search(ex, t):
            # rabat na kolejny produkt — chyba że osobno jest jawne „N+N gratis”
            if not PATTERNS[0].search(t):
                return None
    for rx in PATTERNS:
        m = rx.search(t)
        if m:
            paid, free = int(m.group(1)), int(m.group(2))
            # „250+50 ml” itp. nie przejdzie, bo wymagamy cyfry 1–9 i słowa gratis tuż po
            return Promo(paid, free, m.group(0))
    m = WORD_RE.search(t)
    if m:
        return Promo(WORDNUM[m.group(1)], WORDNUM[m.group(2)], m.group(0))
    m = ORDINAL_RE.search(t)
    if m:
        n = ORDINALS[m.group(2)]
        return Promo(n - 1, 1, m.group(0))
    return None


# --------------------------------------------------------------------------
# Ceny
# --------------------------------------------------------------------------

def to_grosz(value) -> int | None:
    """'10,99' / 10.99 / '10,99 zł' -> 1099. None dla braku/niepoprawnej wartości."""
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        d = Decimal(str(value))
    else:
        s = clean_text(str(value)).lower().replace("zł", "").replace("pln", "").strip()
        s = s.replace(" ", "")
        m = re.search(r"\d+(?:[.,]\d{1,2})?", s)
        if not m:
            return None
        s = m.group(0).replace(",", ".")
        try:
            d = Decimal(s)
        except InvalidOperation:
            return None
    if d < 0:
        return None
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Pricing:
    regular_unit_price_grosz: int | None
    bundle_price_grosz: int | None
    effective_unit_price_grosz: int | None
    savings_grosz: int | None


def compute_pricing(promo: Promo, regular_unit_grosz: int | None = None,
                    bundle_grosz: int | None = None) -> Pricing:
    """N płatnych, M darmowych, cena regularna P:
    kwota = N×P, cena efektywna = kwota/(N+M), oszczędność = M×P.

    Jeśli źródło podaje już cenę zestawu (po promocji), NIE dzielimy jej
    ponownie przez rabat — tylko przez liczbę sztuk.
    """
    if promo.discount_pct is not None:
        p = regular_unit_grosz
        d = bundle_grosz
        if d is None and p is not None:
            d = int((Decimal(p) * (100 - promo.discount_pct) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return Pricing(p, d, d, (p - d) if (p is not None and d is not None) else None)
    if promo.second_price_grosz is not None:
        if regular_unit_grosz is None or regular_unit_grosz <= promo.second_price_grosz:
            return Pricing(regular_unit_grosz, None, None, None)
        p, sp = Decimal(regular_unit_grosz), Decimal(promo.second_price_grosz)
        bundle = p + sp
        eff = (bundle / 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return Pricing(regular_unit_grosz, int(bundle), int(eff), int(p - sp))
    n, m = promo.paid_qty, promo.free_qty
    total_units = Decimal(n + m)
    if regular_unit_grosz is not None:
        p = Decimal(regular_unit_grosz)
        # cena zestawu podana przez źródło ma pierwszeństwo (nie przeliczamy jej ponownie)
        bundle = Decimal(bundle_grosz) if bundle_grosz is not None else p * n
        eff = (bundle / total_units).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return Pricing(regular_unit_grosz, int(bundle), int(eff), int(p * m))
    if bundle_grosz is not None:
        b = Decimal(bundle_grosz)
        eff = (b / total_units).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return Pricing(None, bundle_grosz, int(eff), None)
    return Pricing(None, None, None, None)


def fmt_pln(grosz: int | None) -> str | None:
    if grosz is None:
        return None
    d = (Decimal(grosz) / 100).quantize(Decimal("0.01"))
    return f"{d}".replace(".", ",") + " zł"


# --------------------------------------------------------------------------
# Warunki
# --------------------------------------------------------------------------

def detect_conditions(text: str) -> dict:
    t = _fold(text)
    loyalty = None
    if re.search(r"z\s+kart[ąa]|kart[ąa]\s+(moja\s+biedronka|kaufland|lidl)|lidl\s*plus|z\s+aplikacj[ąa]|w\s+aplikacji|zeskanuj\s+aplikacj|kaufland\s+card|moja\s+biedronka|kart[ęe]\s*mb|z\s+kart[ąa]\s+lub\s+apk", t):
        loyalty = True
    coupon = None
    if re.search(r"\bkupon\w*", t):
        coupon = True
    limit = None
    m = re.search(r"limit\s*:?\s*(\d+)\s*(szt|opak|op\.|zestaw)?", t)
    if m:
        limit = f"{m.group(1)} {m.group(2) or ''}".strip()
    mix = bool(re.search(r"miksuj|łącz\s+dowolnie|różne\s+rodzaje|dowolne\s+(smaki|rodzaje)", t))
    cheapest_free = bool(re.search(r"tańszy\s+(produkt\s+)?gratis|najtańszy", t))
    return {"loyalty_required": loyalty, "coupon_required": coupon,
            "purchase_limit": limit, "mix_allowed": mix, "cheapest_free": cheapest_free}


# --------------------------------------------------------------------------
# Daty
# --------------------------------------------------------------------------

def today_warsaw(now: datetime | None = None) -> date:
    now = now or datetime.now(TZ)
    return now.astimezone(TZ).date()


def iso_to_warsaw_date(value: str | None) -> date | None:
    """'2026-12-06T22:59:59+0000' -> 2026-12-06 (czas Warszawy). '2026-12-02' -> data."""
    if not value:
        return None
    v = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return date.fromisoformat(v)
    v = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", v).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(v).astimezone(TZ).date()
    except ValueError:
        return None


def parse_pl_range(text: str, year_hint: int) -> tuple[date | None, date | None]:
    """'od 30.11 do 5.12.2026', '30-11-6-12', '30.11 - 06.12.2026'."""
    t = clean_text(text)
    t = re.sub(r"\b(pon|wt|śr|czw|pt|sob|ndz|niedz)\.?,?\s*", "", t, flags=re.I)
    m = re.search(r"(\d{1,2})[.\-](\d{1,2})(?:[.\-](\d{4}))?\s*(?:r\.)?\s*(?:-+|–|do)\s*(\d{1,2})[.\-](\d{1,2})(?:[.\-](\d{4}))?", t)
    if not m:
        return None, None
    d1, m1, y1, d2, m2, y2 = m.groups()
    y2 = int(y2) if y2 else year_hint
    y1 = int(y1) if y1 else (y2 - 1 if int(m1) > int(m2) else y2)
    try:
        return date(y1, int(m1), int(d1)), date(y2, int(m2), int(d2))
    except ValueError:
        return None, None


def offer_status(valid_from: date | None, valid_to: date | None, today: date) -> str:
    """current / future / expired / unknown. Ostatni dzień promocji liczy się w całości."""
    if valid_to is None:
        return "unknown"
    if valid_to < today:
        return "expired"
    if valid_from is not None and valid_from > today:
        return "future"
    if valid_from is None:
        return "unknown"
    return "current"


# --------------------------------------------------------------------------
# Identyfikatory i deduplikacja
# --------------------------------------------------------------------------

def stable_id(store: str, name: str, pack: str | None, promo_label: str,
              valid_from: str | None, valid_to: str | None, conditions: str | None) -> str:
    key = "|".join([store, norm_name(name), norm_name(pack or ""), promo_label,
                    valid_from or "", valid_to or "", norm_name(conditions or "")])
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


SOURCE_RANK = {"official_structured": 3, "official_pdf": 2, "official_ocr": 1, "aggregator": 0}


def dedupe(offers: list[dict]) -> list[dict]:
    """Ten sam id = ta sama sieć, nazwa, opakowanie, promocja, termin i warunki.
    Przy konflikcie wygrywa źródło oficjalne/strukturalne i wyższa pewność."""
    best: dict[str, dict] = {}
    for o in offers:
        cur = best.get(o["id"])
        if cur is None:
            best[o["id"]] = o
            continue
        key_new = (SOURCE_RANK.get(o.get("source_type", ""), 0), o.get("confidence", 0))
        key_cur = (SOURCE_RANK.get(cur.get("source_type", ""), 0), cur.get("confidence", 0))
        if key_new > key_cur:
            best[o["id"]] = o
    return list(best.values())


# --------------------------------------------------------------------------
# Kategorie (proste słowa kluczowe; brak dopasowania -> „Inne”)
# --------------------------------------------------------------------------

CATEGORY_RULES = [
    ("Alkohol", r"piwo|wino|wódka|whisky|likier|cydr|prosecco|szampan|\balk\b"),
    ("Napoje", r"napój|napoj|woda|sok|cola|pepsi|oranżada|nektar|kawa|herbata|energetyk|tonik|lemoniada"),
    ("Nabiał", r"jogurt|ser\b|serek|mleko|masło|śmietan|kefir|twaróg|skyr|maślanka|actimel|danone|jaja"),
    ("Mięso i ryby", r"mięso|kiełbas|szynk|kurczak|filet|schab|boczek|parówk|wędlin|ryba|łosoś|śledź|tuńczyk|salami|kabanos|mielone"),
    ("Owoce i warzywa", r"owoc|warzyw|jabł|banan|pomidor|ogór|cebul|ziemniak|pomarańcz|mandaryn|winogron|sałat|marchew|daktyl|śliwk|pomelo|grzyb|podgrzyb"),
    ("Słodycze i przekąski", r"czekolad|baton|cukierk|ciastk|wafel|lody|chips|paluszk|żelk|pierni|herbatnik|orzech|przekąsk|mus\b"),
    ("Chemia", r"proszek|płyn|kapsułk|żel do prania|papier toalet|ręcznik|zmywark|odplamiacz|domestos|ludwik|worki|czyszcz"),
    ("Kosmetyki", r"szampon|dezodorant|antyperspirant|żel pod prysznic|pasta do zębów|krem|balsam|mydło|pianka do golenia|nivea|pielęgn"),
    ("Dziecko", r"pieluch|bobovita|chusteczki nawilż|kaszka|dla dzieci"),
    ("Zwierzęta", r"karma|dla kota|dla psa|whiskas|pedigree|felix"),
    ("Pieczywo", r"chleb|bułk|bagietk|rogal|croissant"),
    ("Mrożonki", r"mrożon|pizza|frytki"),
]


def guess_category(*texts: str | None) -> str:
    t = " ".join(clean_text(x).lower() for x in texts if x)
    for cat, rx in CATEGORY_RULES:
        if re.search(rx, t):
            return cat
    return "Inne"
