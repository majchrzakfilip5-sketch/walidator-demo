# Walidator danych produktowych: demo

Narzędzie porządkuje plik z produktami (Excel lub CSV) przed importem do sklepu internetowego.
**AI przypisuje każdemu produktowi kategorię z ustalonego drzewa sklepu (także tam, gdzie była pusta)
i proponuje czystszą nazwę, z wynikiem pewności.** Powyżej progu (0,8) zmiana wchodzi automatycznie,
poniżej progu niczego nie zmienia, a wiersz trafia do ręcznej weryfikacji z propozycją AI.
Twarde reguły (suma kontrolna EAN, ceny, wagi, duplikaty, formaty) sprawdza zwykły kod w Pythonie, bez AI.

**Wersja online:** https://walidator-demo.vercel.app

Dane są fikcyjne: przykładowy sklep z artykułami do domu i majsterkowania (narzędzia, elementy złączne,
oświetlenie, naczynia kuchenne, ogród, małe meble). Produkty, kody EAN i ceny wymyślono na potrzeby dema.

## Uczciwie o AI w tym demie

Strona i domyślny przebieg **nie wywołują żadnego modelu na żywo**. Odpowiedzi AI (kategoria, nazwa,
pewność i jednozdaniowe uzasadnienie dla każdego wiersza) zostały przygotowane wcześniej i zapisane
w pliku [`demo/ai_odpowiedzi.json`](demo/ai_odpowiedzi.json). Przygotował je model językowy w trakcie
budowy dema (w rozmowie z asystentem AI, nie przez klienta API z tego repozytorium), osobno dla każdego
produktu i wyłącznie na podstawie nazwy i opisu, czyli tych samych danych, które w trybie na żywo
trafiają do API. Pewność to ocena modelu.

Narzędzie odtwarza te odpowiedzi (tryb `replay`) i przepuszcza je przez **tę samą walidację co
odpowiedź z API**: kategoria musi być z drzewa, pewność z zakresu 0-1, nazwa nie może zmieniać liczb,
a progi decydują tak samo. Każda odpowiedź jest przypięta do numeru wiersza i nazwy z pliku: gdy plik
wejściowy się zmieni, zapisana odpowiedź nie zostanie użyta dla innego produktu (wiersz trafi do
weryfikacji). Kod do pracy z prawdziwym modelem jest w repo (`walidator/ai/llm.py`) i działa po
podaniu klucza API (`--ai live`), ale wyniki opisane niżej pochodzą z odpowiedzi zapisanych wcześniej.

## Wynik na pliku przykładowym

| Plik | Wiersze | Gotowe do importu | Do ręcznej weryfikacji | Pominięte duplikaty | Kategorie uzupełnione | Kategorie poprawione | Kategorie bez zmian | Kategorie do weryfikacji | Nazwy poprawione przez AI |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `produkty_sklep.xlsx` | 40 | 23 | 14 | 3 | 16 | 15 | 2 | 4 | 16 |

Jak to się sumuje:

- **wiersze:** 23 gotowe + 14 do weryfikacji + 3 pominięte duplikaty = 40;
- **kategorie** (37 wierszy bez duplikatów): 16 uzupełnionych (w pliku było pusto) + 15 poprawionych
  + 2 bez zmian (AI potwierdziło kategorię z pliku) + 4 do weryfikacji (AI poniżej progu) = 37.
  Z 15 poprawionych 13 zmieniło AI, a w 2 reguła poprawiła tylko zapis („Oswietlenie > Zarowki”
  na „Oświetlenie > Żarówki”), co AI potwierdziło;
- **do weryfikacji:** 10 wierszy z błędem w danych + 4 wiersze z niepewną propozycją AI = 14.
  Błędy w danych: 3 kody EAN (2 z literówką w cyfrze kontrolnej, 1 ucięty przez Excel do zapisu
  „2,00002E+12”), 2 ceny (0 zł i 8999 zł za stolik, powyżej limitu 5000 zł), 3 wagi (2 puste,
  1 podana jako „10 l”) i 2 wiersze z tym samym SKU, ale różną ceną (nie wiadomo, który jest prawdziwy).
  Niepewne propozycje AI: organizer „3w1” do szuflady, warsztatu i kuchni (48%), „ZEST. MONT. 120EL.”
  bez opisu (52%), rękawice robocze (58%) i taśma LED, dla której drzewo nie ma dobrej kategorii (68%).

Te liczby sprawdza test (`tests/test_demo.py`): przebieg na pliku przykładowym, dane strony i ta tabela
muszą pokazywać to samo, a sumy muszą się zgadzać przy każdym progu pewności.

W pliku wejściowym połowa wierszy (20 z 40) ma pustą kategorię, a reszta jest pomieszana: ta sama
kategoria pod różnymi nazwami („Elektronarzedzia”, „Złączne”, „Wkręty”), kategoria z innego działu
(sekator w „Narzędzia > Ręczne”, kinkiet zewnętrzny w „Ogród”), literówki („Oświetleniee”) i ogólniki
(„różne”, „akcesoria”, „Pozostałe”). Do tego nieczytelne nazwy („WKRETARKA AKUM. 18V 2X AKU + WALIZKA”,
„KOLKI ROZPOROWE 8MM 50SZT”), wagi i ceny w różnych formatach oraz duplikaty zapisane trochę inaczej.

## Jak to działa

```
  plik z produktami (.xlsx / .csv)               drzewo kategorii sklepu (19 kategorii)
              |                                              |
              v                                              v
  +-------------------------------------------------------------------+
  | [1/3] Reguły w kodzie (Python, bez AI)                            |
  |   mapowanie kolumn wg demo/mapping.yaml                           |
  |   EAN-13: suma kontrolna, zapis naukowy z Excela, spacje          |
  |   ceny: formaty ("1.299,00", "12,99 zł"), 0 zł, zakres 1-5000 zł  |
  |   wagi: "0,5 kg" -> 500 g, brak wagi, objętość zamiast wagi       |
  |   duplikaty: identyczny wiersz pominięty, ten sam SKU z inną ceną |
  |   do człowieka; zapis kategorii ("Meble > Polki i regaly")        |
  +---------------------------------+---------------------------------+
                                    |  nazwa i opis produktu (nic więcej)
                                    v
  +-------------------------------------------------------------------+
  | [2/3] AI: kategoria z drzewa + czystsza nazwa + pewność           |
  |   odpowiedź sprawdza kod: kategoria z drzewa, liczby w nazwie     |
  |   bez zmian, pewność 0-1                                          |
  |   pewność >= 0,8: zmiana wchodzi automatycznie (wpis w raporcie)  |
  |   pewność <  0,8: nic się nie zmienia, propozycja do człowieka    |
  +---------------------------------+---------------------------------+
                                    v
  +-------------------------------------------------------------------+
  | [3/3] Wyniki                                                      |
  |   clean_import.csv     wiersze gotowe do importu                  |
  |   manual_review.xlsx   wiersze do weryfikacji z propozycją AI     |
  |   error_report.xlsx    każda zmiana i każdy problem, wiersz po    |
  |                        wierszu, z podsumowaniem                   |
  +-------------------------------------------------------------------+
```

Drzewo kategorii, próg pewności, zakres cen, nagłówki kolumn i format pliku importu ustawia się
w `demo/mapping.yaml`, bez zmian w kodzie.

## Uruchomienie

Wymagany Python 3.11+.

```
python -m venv .venv
.venv\Scripts\activate            # Windows; na Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

python -m walidator run demo/produkty_sklep.xlsx              # odpowiedzi AI zapisane wcześniej
python -m walidator run demo/produkty_sklep.xlsx --ai mock    # bez AI: proste reguły słownikowe
python -m walidator run demo/produkty_sklep.xlsx --ai live    # model na żywo (klucz w .env)
python -m pytest
```

Tryb `live` wymaga pliku `.env` (wzór w `.env.example`) z adresem dowolnego API zgodnego z formatem
chat completions, nazwą modelu i kluczem. Klucz nie trafia do logów ani do plików wynikowych.

Strona demo:

```
python demo/generate_sample.py     # (opcjonalnie) odtwarza plik wejściowy
python scripts/export_web.py       # przebieg + dane strony + złożona strona w site/
cd site && python -m http.server 8000
```

Strona jest statyczna: czyta tylko zapisane wyniki z `site/data/`, bez backendu, kluczy i wywołań API.

## Układ repozytorium

```
walidator/       silnik: reguły, parsery, warstwa AI (live, replay, mock), wyjścia
  ai/replay.py   odtwarzanie odpowiedzi AI zapisanych wcześniej
demo/            profil dema
  mapping.yaml         kolumny, reguły, drzewo kategorii, próg pewności
  produkty_sklep.xlsx  plik wejściowy (40 wierszy)
  generate_sample.py   generator pliku wejściowego (bez losowania)
  ai_odpowiedzi.json   odpowiedzi AI zapisane wcześniej
  tresc.json           teksty strony
  data/, downloads/    wyniki przebiegu dla strony (scripts/export_web.py)
scripts/
  export_web.py  przebieg -> dane strony -> złożona strona (site/)
  build_site.py  powłoka web/ + profil demo/ -> site/
web/             powłoka strony (szablony .tpl i wspólne assets)
tests/           testy parserów, reguł i liczb dema
```
