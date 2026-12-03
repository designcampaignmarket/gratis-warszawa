# Gratis Warszawa

Strona z aktualnymi promocjami **1+1, 2+2, 3+3, 4+4 i 5+5 GRATIS** z gazetek sklepów
w Warszawie. Dane są zbierane automatycznie raz dziennie, bez rejestracji, bez płatnego
serwera, bez Make i bez płatnego AI.

**Adres strony:** https://designcampaignmarket.github.io/gratis-warszawa/

Jak to działa: GitHub Actions codziennie o 03:17 UTC (04:17 zimą / 05:17 latem w Warszawie; GitHub bywa spóźniony nawet o 1–2 h)
uruchamia program w Pythonie → program pobiera oferty z oficjalnych stron sieci →
wybiera tylko promocje z darmowym produktem → sprawdza dane → zapisuje
`site/data/offers.json` → GitHub Pages publikuje stronę.

---

## Instrukcja krok po kroku (bez programowania)

### 1. Utwórz repozytorium
1. Zaloguj się na https://github.com.
2. Kliknij **+** (prawy górny róg) → **New repository**.
3. Nazwa: `gratis-warszawa`. Zaznacz **Public** (darmowe GitHub Pages wymaga repozytorium publicznego — strona i tak jest publiczna).
4. Kliknij **Create repository**.

### 2. Prześlij pliki
- Najprościej: na stronie pustego repozytorium kliknij **uploading an existing file**, przeciągnij **całą zawartość** folderu projektu (razem z ukrytym folderem `.github`) i kliknij **Commit changes**.
- Jeśli przeglądarka nie przenosi folderu `.github`: utwórz plik ręcznie przez **Add file → Create new file**, wpisz nazwę `.github/workflows/update.yml` i wklej jego treść.

### 3. Włącz GitHub Pages
1. W repozytorium: **Settings → Pages**.
2. W **Build and deployment → Source** wybierz **GitHub Actions**.

### 4. (Tylko jeśli zapis danych się nie udaje) uprawnienia Actions
Workflow sam deklaruje potrzebne uprawnienia. Jeśli mimo to krok „Zapis danych w repozytorium”
kończy się błędem 403: **Settings → Actions → General → Workflow permissions** →
**Read and write permissions** → **Save**.

### 5. Pierwsze uruchomienie (ręczny start)
1. Zakładka **Actions** → po lewej **Aktualizacja promocji i publikacja**.
2. **Run workflow** → **Run workflow**.
3. Po 3–10 minutach oba kroki („update” i „deploy”) powinny mieć zielony znaczek ✓.

### 6. Sprawdź link
Otwórz `https://<twoja-nazwa>.github.io/gratis-warszawa/` na telefonie. Przycisk
**Udostępnij** wyśle link koleżance (albo skopiuje go do schowka).

Od tej chwili aktualizacja dzieje się sama codziennie. GitHub może uruchomić zadanie
z kilkunastominutowym opóźnieniem, a w repozytoriach nieaktywnych przez 60 dni
automatycznie wyłącza harmonogram — wtedy wystarczy kliknąć **Enable workflow** w zakładce Actions.

---

## Diagnostyka

| Objaw | Co zrobić |
|---|---|
| Na stronie „Dane mogą być nieaktualne” | Actions → ostatnie uruchomienie → sprawdź czerwony krok. Uruchom ponownie **Run workflow**. |
| Sklep ma status „błąd” | Strona sieci mogła się zmienić albo zablokować dostęp (403). Pozostałe sklepy działają dalej; ostatnie oferty tego sklepu są pokazane jako „Nieodświeżone”. Zgłoś problem / popraw adapter w `src/adapters/`. |
| Krok „Zapis danych” kończy się błędem 403 | Wykonaj krok 4 (uprawnienia zapisu). |
| Krok „deploy” kończy się błędem | Nie wykonano kroku 3 (Source: GitHub Actions). |
| Brak ofert | To uczciwy pusty stan: w danym tygodniu sieci mogą nie mieć promocji N+N. Zaznacz „Pokaż też 2+1, 3+1” lub „Wkrótce”. |
| Krok „Testy” na czerwono | Zmiana w kodzie coś zepsuła — strona nie zostaje zaktualizowana, poprzednia wersja dalej działa. |

## Dodanie nowej sieci
1. Sprawdź, czy sieć publikuje oferty jako HTML, JSON lub PDF (bez logowania i CAPTCHA) i czy regulamin na to pozwala.
2. Dodaj plik `src/adapters/<siec>.py` z klasą dziedziczącą po `Adapter` (metoda `fetch()` zwraca `AdapterResult` z listą `RawOffer`). Wzorce: `aldi.py` (HTML), `netto.py` (JSON), `kaufland.py` (JSON w HTML).
3. Zarejestruj ją w `src/adapters/__init__.py` i dodaj wpis w `config/sources.yaml`.
4. Dodaj fixture w `tests/fixtures/` (fragment prawdziwej strony) i test w `tests/test_parser.py`.
5. Nowe, niepewne źródła ustaw na `publish: false` — wyniki trafią do `site/data/review.json` do sprawdzenia.

## Opcjonalne AI
Domyślnie wyłączone i nieużywane. Jeśli w przyszłości chcesz odczytywać gazetki Lidla
lub Biedronki modelem „vision”: klucz dodaj tylko jako **Settings → Secrets and variables
→ Actions → New repository secret**, ustal miesięczny limit kosztów, przekazuj modelowi
wyłącznie materiały, które wolno przetwarzać, i waliduj wynik schematem
`schemas/offers.schema.json`. Klucz nigdy nie trafia do przeglądarki ani do repozytorium.

## Uruchomienie lokalne (dla osób technicznych)
```bash
pip install -r requirements.txt          # Python 3.12, Tesseract z pakietem języka polskiego
python -m pytest -q
python -m src.pipeline --region Warsaw --output site/data/offers.json
python -m src.pipeline --store aldi --store netto --dry-run   # tylko wybrane sieci, bez zapisu
python -m src.pipeline --force                                # bez cache gazetek
python -m http.server 8000 --directory site                    # podgląd na http://localhost:8000
```
Albo `scripts/run_local.sh`. Fixtures testowe (`tests/fixtures/`) nigdy nie trafiają do `site/data/`.

## Struktura
```
src/adapters/   adapter każdej sieci + wspólny interfejs (base.py)
src/discover.py konfiguracja źródeł → adaptery
src/extract.py  tekst z PDF (PyMuPDF) i OCR (Tesseract pol+eng) z zachowaniem współrzędnych
src/normalize.py rozpoznawanie N+M GRATIS, ceny (Decimal), warunki, daty Europe/Warsaw, deduplikacja
src/validate.py walidacja JSON Schema + reguły logiczne
src/pipeline.py CLI, łączenie wyników, obsługa awarii
config/sources.yaml, schemas/offers.schema.json
site/           strona statyczna (index.html, styles.css, app.js, data/offers.json)
tests/          testy i fixtures z prawdziwych stron
```

## Zasady obliczeń
N płatnych + M darmowych sztuk o cenie regularnej P: liczba sztuk = N+M, do zapłaty = N×P,
cena efektywna = (N×P)/(N+M), oszczędność = M×P. Kwoty w groszach, Decimal, zaokrąglenie
do 0,01 zł. Jeśli sklep podaje już cenę zestawu (Kaufland), nie jest ona ponownie
rabatowana. Przy „gratis najtańszy produkt” strona nie podaje stałej ceny.
„1+1” bez słowa „gratis” (np. „3+1 AKCJA”), „-50% na drugi”, zwroty w bonach/punktach
i „+25% gratis” (większa pojemność) **nie** są traktowane jako darmowy produkt.

---

## Stan wdrożenia (30.11.2026)

**Adaptery wdrożone i sprawdzone na prawdziwych danych:** Kaufland, Aldi, Netto (dane
strukturalne), Lidl (tekst z PDF gazetki), Biedronka (OCR obrazów gazetki — EasyOCR, pol+eng).
Oferty Lidla i Biedronki są oznaczone na stronie jako „Odczyt automatyczny — sprawdź w gazetce”
i prowadzą do konkretnej strony gazetki. Pozycje bez pewnej nazwy lub terminu trafiają do
`site/data/review.json`, a nie na stronę. Pierwszy odczyt Biedronki trwa do ~45 min (limit czasu);
każda strona jest czytana tylko raz (cache), więc kolejne przebiegi są szybkie.
**Auchan:** przeglądarka bez interfejsu + OCR (bramka 18+ za zgodą właścicielki).
**Rossmann:** gazetka Publitas (tekst stron + produkty).
**Stokrotka:** tekst z PDF gazetek (Supermarket, Market, Express i tematyczne); terminy sekcji „TYLKO W DNIACH” mają pierwszeństwo, ceny — w gazetce.
**Nieobsługiwane:** Carrefour (brak źródła danych).
**Dino:** API gazetek sklepu (nazwy produktów z „hotspotów”) + OCR znaczków N+M GRATIS z obrazów stron.
Kolejny etap: Żabka, Hebe.

**Wykonane testy:** `pytest` — 66 testów (w tym odczyt kafelków Biedronki z OCR prawdziwych stron i bloków PDF Lidla) (wszystkie typy N+N, synonimy, brak „gratis”,
fałszywe dopasowania z prawdziwych stron, rabat na drugi produkt, obliczenia i przykład
2+2 × 6,99 zł, nieznana cena, cena już po rabacie, karta/kupon/limit, granice dat
w Europe/Warsaw, oferty przyszłe/wygasłe, duplikaty, różne smaki, awaria jednej sieci,
pełna awaria, pusty wynik, niepoprawny JSON, walidacja schematu, region).

**Ograniczenia:** strony sieci mogą zmienić strukturę bez uprzedzenia; zakres to
promocje ogólnopolskie (bez lokalnych ofert konkretnych sklepów); Lidl i Biedronka wymagają
OCR Biedronki może pominąć część kafelków lub przekłamać nazwę/cenę; zdjęcia produktów wyłączone; GitHub może opóźniać harmonogram.

**Koszty:** 0 zł — publiczne repozytorium, GitHub Actions (darmowy limit minut dla
repozytoriów publicznych), GitHub Pages. Brak płatnych API.

**Czynności właścicielki:** raz — krok 3 powyżej (i ewentualnie 4); okazjonalnie — zajrzeć do Actions,
gdy strona pokazuje „Dane mogą być nieaktualne”; po 60 dniach bez zmian w repozytorium —
włączyć ponownie harmonogram, jeśli GitHub go wyłączy.
