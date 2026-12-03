# Źródła danych — weryfikacja z 30.11.2026

Sprawdzone ręcznie w przeglądarce (Chrome, sieć z Polski). Żadne źródło nie wymagało
logowania ani CAPTCHA; nie omijamy blokad. Wszystkie oferty poniżej to gazetki
**ogólnopolskie**, więc obowiązują także w Warszawie.

| Sieć | Status | Źródło | Format | Co znaleziono 30.11.2026 |
|---|---|---|---|---|
| **Kaufland** | ✅ działa | `sklep.kaufland.pl/oferta/przeglad.html?kloffer-week=current` (oraz `=next`) | HTML z osadzonymi obiektami JSON (`offerId`, `dateFrom`, `dateTo`, `title`, `detailTitle`, `detailDescription`, `price`, `formattedOldPrice`, `loyaltyFormattedPrice`, `loyaltyDiscount`) | ~1300 ofert; m.in. „Kup 1+1 gratis” Danone Actimel (z kartą), „Kup 2+1 gratis” Desperados |
| **Aldi** | ✅ działa | `www.aldi.pl/oferty.html` | HTML (kafelki `.product-tile`, termin w `id` sekcji, np. `pon--niedz--30-11-6-12-…`) | 122 kafelki; m.in. „1+1 GRATIS” mięso mielone, lody Häagen-Dazs; „3+1 GRATIS” Skyr, Pepsi |
| **Netto** | ✅ działa | `www.netto.pl/gazetka-netto/` → API Tjek `squid-api.tjek.com/v2` (dealer `acc54D`) | JSON (katalogi i oferty: `heading`, `description`, `pricing`, `run_from`, `run_till`, `catalog_page`) | 6 gazetek; m.in. „1+1 GRATIS” Nivea, „3+1 GRATIS” BoboVita, „2+1 GRATIS” Łakomisie |
| **Lidl** | ⚠️ tylko do weryfikacji | `www.lidl.pl/c/nasze-gazetki/s10008614` → `endpoints.leaflets.schwarz/v4/flyer` | PDF (~40 MB) + opisy stron; brak danych strukturalnych promocji | Strony z dopiskiem „gratis” (np. Ryneczek Lidla, mięso z kuponem) — wymagają odczytu PDF/OCR |
| **Biedronka** | ⚠️ tylko do weryfikacji | `www.biedronka.pl/pl/gazetki` → `press,id,…` → `leaflet-api.prod.biedronka.cloud/api/leaflets/<uuid>` | tylko obrazy stron (OCR) | Brak tekstu i daty końca w danych — termin widoczny tylko na obrazie |
| **Carrefour** | ❌ nieobsługiwany | `www.carrefour.pl/gazetka-handlowa` | aplikacja JavaScript | Nie znaleziono publicznego źródła danych gazetki |
| **Auchan** | ✅ działa (OCR) | `www.auchan.pl/pl/gazetki` → przeglądarka bez interfejsu (Playwright) → obrazy stron `aristorsmi001.blob.core.windows.net` | obrazy stron → EasyOCR | Bramka 18+ potwierdzana za wyraźną zgodą właścicielki (30.11.2026). Typ promocji z tekstu albo z rachunku ceny; „1+1 za 1 zł” odrzucane |
| **Stokrotka** | ✅ działa (PDF) | `stokrotka.pl/oferta/gazetki-promocyjne/` → `download-file,<slug>-<id>.html` | PDF z warstwą tekstu (PyMuPDF, słowa ze współrzędnymi) | Zweryfikowano 2.12.2026: 6 aktualnych gazetek; m.in. „1+1 GRATIS” Domestos, Lenor, „3+1 GRATIS” HiPP, „drugi tańszy za 1 zł” lakier Taft. „-50% drugie tańsze” pomijane (rabat na drugą sztukę) |
| **Dino** | ✅ działa (OCR + API) | `api.marketdino.pl/api/v1/promo_news/promo-news/` → obrazy stron + hotspoty produktów | PDF bez tekstu → Tesseract (filtr) + EasyOCR znaczków; nazwa z hotspotu, gdy pasuje do opisu | Zweryfikowano 3.12.2026: 3 gazetki (49/2026, Mikołajki, Świąteczny czas), m.in. 3+3 Mleko Łaciate, 4+2 Figurka Mikołaj Deliss, 2+2 Alpro |

Agregatory (Blix.pl, Ding.pl, Gazetkowo.pl) nie są używane w wersji 1.0 — oficjalne źródła
trzech sieci wystarczają, a agregatory mają własne regulaminy i nie są źródłem pierwotnym.

## Zasady
- Limit: ok. 1 zapytanie/s na sieć, 3 próby z rosnącym odstępem przy 429/5xx, przy 403 adapter się zatrzymuje.
- Zdjęcia produktów są **wyłączone** (`allow_images: false`) — publiczna dostępność nie oznacza prawa do kopiowania. Karta pokazuje neutralny placeholder i link do oryginału.
- Lidl i Biedronka działają w trybie `publish: false`: odczyty trafiają do `site/data/review.json`, a nie na listę ofert, dopóki ktoś nie sprawdzi ich jakości.
- Struktury stron mogą się zmienić bez uprzedzenia. Wtedy dany sklep dostaje status „błąd”, a strona pokazuje ostatnie potwierdzone, niewygasłe oferty oznaczone jako „Nieodświeżone”.
