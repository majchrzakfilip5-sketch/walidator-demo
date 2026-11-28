"""Generator przykładowego pliku produktowego: fikcyjny sklep z artykułami do domu i majsterkowania.

Uruchomienie:  python demo/generate_sample.py

Tworzy demo/produkty_sklep.xlsx: 40 wierszy, celowo zabałaganionych. Najważniejsze są kategorie:
połowa wierszy ma pustą kategorię, reszta jest pomieszana (ta sama kategoria pod różnymi nazwami,
kategoria z innego działu, literówki, ogólniki typu "różne"). Do tego nieczytelne nazwy (skróty,
WIELKIE LITERY), kilka błędnych EAN, dziwne ceny, brakujące wagi i kilka duplikatów.

Plik jest w pełni deterministyczny: wartości są wpisane niżej, nic nie jest losowane.
Nie ma tu nazw firm ani marek. Kody EAN pochodzą z puli 20x (numery do użytku wewnętrznego),
więc nie kolidują z kodami prawdziwych produktów.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

OUT = Path(__file__).resolve().parent / "produkty_sklep.xlsx"
HEADERS = ["SKU", "EAN", "Nazwa", "Kategoria", "Waga", "Cena", "Opis"]


def ean_check_digit(first12: str) -> int:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return (10 - total % 10) % 10


def ean_for(n: int) -> str:
    first12 = "20" + f"{(4821 + n * 79193) % 10**10:010d}"
    return first12 + str(ean_check_digit(first12))


def ean_value(n: int, mode: str) -> object:
    """Jak EAN trafia do arkusza: tekst, liczba z Excela, ze spacjami, z literówką, w zapisie naukowym."""
    code = ean_for(n)
    if mode == "ok":
        return code
    if mode == "num":
        return int(code)                                    # Excel trzyma kod jako liczbę
    if mode == "spaces":
        return f"{code[0]} {code[1:7]} {code[7:]}"          # przepisany z etykiety
    if mode == "checksum":
        return code[:12] + str((int(code[12]) + 3) % 10)    # literówka w ostatniej cyfrze
    if mode == "sci":
        return f"{int(code[:6]) / 10**5:.5f}E+12".replace(".", ",")   # Excel ucina kod do 2,00483E+12
    raise ValueError(mode)


# (nr produktu, nazwa w pliku, kategoria w pliku, waga, cena, opis, zapis EAN)
# Pusta kategoria = "". Komentarz mówi, co jest w wierszu nie tak (i co powinno się z nim stać).
P = [
    (1, "Młotek ślusarski 500 g z trzonkiem z włókna szklanego", "", "0,5 kg", "34,99 zł",
     "Młotek z głowicą 500 g, trzonek z włókna szklanego tłumi drgania.", "ok"),          # pusta kategoria
    (2, "WKRETARKA AKUM. 18V 2X AKU + WALIZKA", "Elektronarzedzia", "1,6 kg", "349,00",
     "Wkrętarka akumulatorowa 18 V, dwa akumulatory 2 Ah, ładowarka i walizka.", "num"),   # nazwa w skrótach
    (3, "Poziomica aluminiowa 60 cm", "", "420 g", 39.9,
     "Poziomica z dwiema libellami, profil aluminiowy, długość 60 cm.", "ok"),
    (4, "Miara zwijana 5m", "narzedzia reczne", "180 g", "19.99",
     "Taśma miernicza 5 m z blokadą i magnesem na końcu.", "ok"),                          # zła kategoria
    (5, "Wkręty do drewna 4x40 ocynk. 200 szt", "Wkręty", "0,6 kg", "24,50",
     "Wkręty stożkowe do drewna, ocynkowane, 4 x 40 mm, opakowanie 200 sztuk.", "spaces"),
    (6, "KOLKI ROZPOROWE 8MM 50SZT", "", "150 g", "12,99 zł",
     "Kołki nylonowe 8 mm do betonu i cegły, 50 sztuk.", "ok"),
    (7, "Gwoździe budowlane 3,1x90 1kg", "Elementy złączne > Gwoździe i nity", "1 kg", "16,90",
     "Gwoździe stalowe gładkie 3,1 x 90 mm, opakowanie 1 kg.", "ok"),                      # kategoria dobra
    (8, "Śruby M8x60 z nakrętką, 10 szt.", "Złączne", "", "9,99",
     "Śruby z łbem sześciokątnym M8 x 60 mm, ocynk, z nakrętkami.", "ok"),                 # brak wagi
    (9, "Żarówka LED E27 10W ciepła biel", "Oswietlenie > Zarowki", "60 g", "14,99",
     "Żarówka LED 10 W (odpowiednik 75 W), barwa 2700 K, trzonek E27.", "num"),            # bez polskich znaków
    (10, "zarowka led gu10 5w x3", "", "90g", "29,90",
     "Zestaw 3 żarówek LED GU10, 5 W, barwa neutralna.", "ok"),
    (11, "Lampa wisząca loft czarna", "Oświetleniee", "1,2 kg", "189,00",
     "Metalowy klosz w stylu loft, średnica 30 cm, na żarówkę E27.", "ok"),                # literówka
    (12, "Lampa solarna ogrodowa wbijana", "", "250 g", "24,99",
     "Lampka z panelem solarnym, wbijana w ziemię, świeci do 8 godzin.", "ok"),
    (13, "Kinkiet zewnętrzny z czujnikiem ruchu", "Ogród", "650 g", "119,00",
     "Oprawa ścienna IP44 z czujnikiem ruchu, do montażu przy wejściu.", "ok"),           # inny dział
    (14, "Garnek stalowy 5 l z pokrywką", "", "1,9 kg", "89,99 zł",
     "Garnek ze stali nierdzewnej, pojemność 5 l, dno kapsułowe, do indukcji.", "ok"),
    (15, "PATELNIA 28CM NON-STICK", "Kuchnia > Garnki i patelnie", "1100g", "79,00",
     "Patelnia aluminiowa z powłoką nieprzywierającą, średnica 28 cm.", "ok"),
    (16, "Zestaw noży kuchennych 5 el. w bloku", "różne", "2,3 kg", "1.299,00",
     "Pięć noży ze stali nierdzewnej w drewnianym bloku.", "ok"),                          # ogólnik
    (17, "Pojemniki na żywność szklane 3 szt.", "", "1,4 kg", "54,99",
     "Trzy szklane pojemniki z hermetyczną pokrywką: 0,4 l, 0,8 l i 1,5 l.", "ok"),
    (18, "Deska do krojenia bambusowa", "Kuchnia", "800 g", "0",
     "Deska z bambusa 40 x 30 cm z rowkiem na sok.", "ok"),                                # cena 0
    (19, "Sekator nożycowy", "Narzędzia > Ręczne", "230 g", "45,00",
     "Sekator do gałęzi do 20 mm, ostrza ze stali hartowanej, do prac w ogrodzie.", "ok"), # kategoria z innego działu
    (20, "Wąż ogrodowy 1/2 cala 20 m", "", "2,1 kg", "69,99",
     "Wąż czterowarstwowy, średnica 1/2 cala, długość 20 m.", "ok"),
    (21, "Konewka 10 l", "", "10 l", "29,99",
     "Plastikowa konewka z sitkiem, pojemność 10 litrów.", "ok"),                          # objętość zamiast wagi
    (22, "Doniczka ceramiczna 20cm", "doniczki", "1,1 kg", "34,90",
     "Doniczka z glazurowanej ceramiki, średnica 20 cm, z otworem odpływowym.", "ok"),
    (23, "Osłonka na doniczkę wisząca makrama", "", "150 g", "27,99",
     "Ręcznie pleciona osłonka z bawełnianego sznurka, do zawieszenia na haku.", "ok"),
    (24, "Regał metalowy 5 półek 180x90x40", "", "14 kg", "249,00",
     "Regał magazynowy, nośność półki 150 kg, do garażu i piwnicy.", "ok"),
    (25, "Półka ścienna dębowa 80 cm", "Meble > Polki i regaly", "2,4 kg", "59,00",
     "Półka z litego drewna dębowego, długość 80 cm, z ukrytym mocowaniem.", "ok"),
    (26, "Taboret drewniany", "", "", "69,00",
     "Taboret z drewna sosnowego, wysokość 45 cm.", "ok"),                                 # brak wagi
    (27, "Krzesło ogrodowe składane", "Ogród", "3,5 kg", "89,00",
     "Składane krzesło z metalu i drewna akacjowego, do ogrodu i na balkon.", "ok"),
    (28, "Stolik kawowy okrągły", "Meble", "6 kg", "8999,00",
     "Stolik z blatem z MDF, średnica 60 cm, metalowe nogi.", "ok"),                       # cena poza zakresem
    (29, "Uniwersalny organizer 3w1", "Pozostałe", "350 g", "39,99",
     "Organizer z przegródkami, pasuje do szuflady, warsztatu i kuchni.", "ok"),           # niejednoznaczny
    (30, "ZEST. MONT. 120EL.", "", "1,8 kg", "79,99", "", "ok"),                           # nieczytelny, bez opisu
    (31, "Taśma LED 5 m z pilotem", "Elektronarzędzia", "300 g", "59,99",
     "Taśma RGB 5 m z zasilaczem i pilotem, do podświetlenia mebli i sufitu.", "ok"),
    (32, "Rękawice robocze powlekane rozm. 10", "Ogród > Narzędzia ogrodowe", "80 g", "7,99",
     "Rękawice z powłoką nitrylową, do prac w ogrodzie, na budowie i w warsztacie.", "ok"),
    (33, "Wiertła do betonu zestaw 5szt 4-10mm", "akcesoria", "250 g", "29,99",
     "Wiertła z węglikiem, średnice 4, 5, 6, 8 i 10 mm.", "ok"),
    (34, "Szczypce uniwersalne 180mm", "", "320 g", "32,00",
     "Szczypce kombinerki z izolowanymi rękojeściami, długość 180 mm.", "checksum"),       # literówka w EAN
    (35, "Kotwa stalowa M10 z hakiem 4 szt.", "", "400 g", "18,49",
     "Kotwy rozporowe M10 z hakiem, do betonu, opakowanie 4 sztuki.", "sci"),              # EAN ucięty przez Excel
    (36, "Nożyce do żywopłotu", "", "1,1 kg", "64,99",
     "Ręczne nożyce do żywopłotu, ostrza 25 cm, aluminiowe rękojeści.", "checksum"),       # literówka w EAN
]

BY_ID = {p[0]: p for p in P}

# Kolejność wierszy w pliku. Liczba to produkt z listy P; krotka to wiersz zmieniony:
#   ("dup", nr, zmiany)       ten sam produkt drugi raz, zapisany trochę inaczej (spacje, format ceny)
#   ("konflikt", nr, zmiany)  ten sam SKU, ale inna cena: nie wiadomo, który wiersz jest prawdziwy
ORDER: list = [*range(1, 37),
               ("dup", 1, {"name": "  Młotek ślusarski 500 g  z trzonkiem z włókna szklanego", "price": "34.99"}),
               ("konflikt", 14, {"price": "99,99"}),
               ("dup", 6, {}),
               ("dup", 20, {"sku": " PR-1020 ", "ean": "spaces", "weight": "2100 g"})]


def sku_for(n: int) -> str:
    return f"PR-{1000 + n}"


def row_for(entry) -> list[object]:
    kind, n, changes = ("prod", entry, {}) if isinstance(entry, int) else entry
    _, name, category, weight, price, description, ean_mode = BY_ID[n]
    ean_mode = changes.get("ean", ean_mode)
    return [changes.get("sku", sku_for(n)), ean_value(n, ean_mode), changes.get("name", name), category,
            changes.get("weight", weight), changes.get("price", price), description]


def main() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Produkty"
    ws.append(HEADERS)
    for entry in ORDER:
        ws.append(row_for(entry))
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E8EEF0")
        cell.alignment = Alignment(vertical="center")
    for col, width in zip("ABCDEFG", (11, 17, 46, 30, 10, 11, 60)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    wb.save(OUT)
    print(f"zapisano {OUT.name}: {len(ORDER)} wierszy")


if __name__ == "__main__":
    main()
