# LENEX Entry Generator

> **Narzędzie automatyzujące generowanie plików zgłoszeniowych LENEX (`.lxf` / `.lef`) na zawody pływackie na podstawie pliku CSV z formularza oraz konfiguracji klubu w JSON — dostępne zarówno w prostych okienkach wyboru plików (`start.bat`), jak i z wiersza poleceń (`lenex_gen.py`).**
>
> *English summary: Tool for generating LENEX (`.lxf` / `.lef`) swimming meet entry files from CSV spreadsheets and JSON club presets via a simple file-picker launcher (`start.bat`) or CLI (`lenex_gen.py`), with roster/entry validation and local-only `defusedxml` processing.*

---

## Spis treści

1. [Dla kogo jest to narzędzie?](#dla-kogo-jest-to-narzędzie)
2. [Jak wygląda pełny proces zgłoszeń?](#jak-wygląda-pełny-proces-zgłoszeń)
3. [Instalacja (jednorazowa)](#instalacja-jednorazowa)
4. [Krok 1: Przygotowanie formularza i pliku CSV](#krok-1-przygotowanie-formularza-i-pliku-csv)
5. [Krok 2: Konfiguracja klubu (plik JSON)](#krok-2-konfiguracja-klubu-plik-json)
6. [Krok 3: Uruchomienie generatora](#krok-3-uruchomienie-generatora)
7. [Opis opcji konfiguracyjnych](#opis-opcji-konfiguracyjnych)
8. [Bezpieczeństwo i RODO](#bezpieczeństwo-i-rodo)

---

## Dla kogo jest to narzędzie?

Dla trenerów, kierowników sekcji pływackich (w szczególności klubów AZS) oraz koordynatorów zawodów, którzy zbierają zgłoszenia zawodników przez formularz (Microsoft Forms / Google Forms) i chcą **w kilka sekund wygenerować gotowy plik `.lxf`** zgodny z programem Splash Entry Editor — bez ręcznego przepisywania każdego nazwiska, rocznika i czasu.

### Główne możliwości
- **Inteligentne parsowanie czasów:** automatycznie zamienia różne zapisy z ankiet (`26.5`, `26,50`, `1:05.2`, `NT`, a nawet ułamki czasu z Excela/Google Sheets) na wymagany format LENEX `00:MM:SS.ss`.
- **Obsługa Excela i Google Sheets:** automatycznie rozpoznaje kodowanie (`UTF-8` i `Windows-1250`) oraz separator (`;` lub `,`).
- **Presety JSON:** raz wpisujesz dane klubu i sztafety, a potem używasz pliku na każdych zawodach.
- **Edycja istniejącego klubu w zaproszeniu:** obsługuje zaproszenia z predefiniowaną listą klubów (bez tworzenia duplikatów).
- **Walidacja regulaminowa:** sprawdza limity liczby mężczyzn i kobiet, liczbę startów na osobę oraz limity zawodników startujących wielokrotnie (osobno dla M i K).

---

## Jak wygląda pełny proces zgłoszeń?

```text
Formularz (MS / Google Forms)
       │
       ▼  (eksport do CSV UTF-8)
  zgloszenia.csv  +  zaproszenie.lxf  +  preset_klubu.json
       │
       ▼  (uruchomienie lenex_gen.py)
  gotowe_zgloszenie.lxf
       │
       ▼  (opcjonalnie: otwarcie w Splash Entry Editor)
  Dopisanie składów osobowych sztafet i wysyłka do organizatora
```

> **Wskazówka dotycząca polskich znaków w Splash Entry Editor (2008):** Starszy interfejs programu Splash potrafi wyświetlać polskie znaki jako „krzaki” (np. `^3`), mimo że zapisuje poprawne bajty UTF-8 w pliku XML. Jeśli system organizatora poprawnie czyta UTF-8, zostaw `"strip_polish_chars": false`. Jeśli organizator wymaga usunięcia polskich znaków, ustaw `true` lub użyj flagi `--strip-polish`.

---

## Instalacja (jednorazowa)

Wymagany jest **Python 3.10+** (do pobrania z [python.org](https://www.python.org/downloads/) — podczas instalacji na Windowsie zaznacz opcję **Add Python to PATH**).

1. Pobierz repozytorium (przycisk **Code -> Download ZIP** lub przez Git):
   ```powershell
   git clone https://github.com/marzaw81122/lenex-entry-generator.git
   cd lenex-entry-generator
   ```

2. Utwórz środowisko wirtualne i zainstaluj wymaganą bibliotekę (`defusedxml`):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

---

## Krok 1: Przygotowanie formularza i pliku CSV

Utwórz ankietę w **Microsoft Forms** lub **Google Forms** z następującymi pytaniami (dokładne nazwy kolumn, wielkość liter i polskie znaki nie mają znaczenia, ale zachowaj te nazwy):

| Nazwa pytania (kolumny) | Typ pytania | Przykładowe wartości |
| :--- | :--- | :--- |
| `Imię` | Tekst | `Jan` |
| `Nazwisko` | Tekst | `Kowalski` |
| `Płeć` | Wybór | `Mężczyzna`, `Kobieta` |
| `Rok urodzenia` | Liczba / Tekst | `2005` |
| `Konkurencja 1` | Lista rozwijana | `50m dowolnym`, `100m klasycznym`, `50m grzbietowym`, `50m motylkowym`, `100m zmiennym` |
| `Czas przewidywany w konkurencji 1` | Tekst | `25.40`, `1:04.20`, `NT` |
| `Konkurencja 2` | Lista rozwijana | *(opcjonalne; można dodać `Konkurencja 3`, `4` itd.)* |
| `Czas przewidywany w konkurencji 2` | Tekst | *(opcjonalne)* |
| `Czy to Twój pierwszy rok na studiach?` | Wybór (`Tak`/`Nie`) | *(tylko dla zawodów dwukategorialnych)* |

### Jak pobrać plik CSV?
- **Microsoft Forms/Excel:** Otwórz wyniki w Excelu -> *Plik* -> *Eksportuj* -> *Pobierz jako **CSV UTF-8*** *(Nie wybieraj zwykłego „CSV”, bo psuje polskie znaki).*
- **Google Forms / Google Sheets:** *Plik* -> *Pobierz* -> **Wartości rozdzielone przecinkami (.csv)**.

Przykładowy plik gotowy do testów znajdziesz w `examples/sample_entries.csv`.

### Format pliku CSV (Microsoft Forms, Google Forms i własne arkusze)

Skrypt automatycznie wykrywa kodowanie (`UTF-8` oraz `Windows-1250`), separator kolumn (`,` lub `;`) oraz dopasowuje nagłówki niezależnie od ich kolejności.

* **Nadmiarowe kolumny są bezpiecznie ignorowane:** Twój formularz może zawierać dowolne dodatkowe pytania (np. `Id`, `Start time`, `Email`, czasy do sztafet, zgody RODO czy pytania o integrację) — generator pobiera wyłącznie kolumny wymagane do zgłoszenia.
* **Wymagane i rozpoznawane nagłówki:**
  * `Imię`, `Nazwisko`
  * `Płeć` (np. `Mężczyzna` / `Kobieta` lub `M` / `K`)
  * `Rok urodzenia` (opcjonalnie przy trybie `birthdate_policy: "omit"`)
  * `Konkurencja 1`, `Konkurencja 2` (skrypt wykrywa też kolejne numery: `Konkurencja 3`, itd.)
  * `Czas przewidywany w konkurencji 1` lub skrócone `Czas 1` (analogicznie dla `2`, `3`...)
  * Opcjonalnie kolumna zdefiniowana w `settings.category_mapping.column` (np. `Czy to Twój pierwszy rok na studiach?`).
* **Przecinki i cudzysłowy przy eksporcie:**
  * **Google Sheets / Google Forms** przy eksporcie do `.csv` używa przecinka (`,`) jako separatora i sam automatycznie otacza cudzysłowem wartości zawierające przecinek (np. `"1:11,5"`, `"35,49"`), więc taki plik działa od razu bez poprawek.
  * **Microsoft Excel** przy zapisie jako **CSV UTF-8** używa średnika (`;`), dzięki czemu przecinki w ułamkach sekund również są bezpieczne.
  * Uważaj jedynie przy ręcznej edycji pliku CSV w Notatniku: jeśli separatorem pliku jest przecinek, każda wartość z przecinkiem w środku musi być ujęta w cudzysłów (`"31,5"`).

**Przykład 1: Eksport z Microsoft Forms (separator `;`, dodatkowe kolumny formularza)**
```csv
Id;Start time;Email;Imię;Nazwisko;Płeć;Rok urodzenia;Konkurencja 1;Czas przewidywany w konkurencji 1;Konkurencja 2;Czas przewidywany w konkurencji 2;Czas na 50m dowolnym, do sztafety:;Integracja po zawodach?
1;2026-11-10 12:00;jan@example.com;Jan;Kowalski;Mężczyzna;2006;100m dowolny;56,10;50m motylkowy;28.40;25.10;Tak
```
**Przykład 2: Arkusz przygotowany ręcznie przez trenera (Google Sheets, separator `,`, skrócone nagłówki)**

```csv
Nazwisko,Imię,Płeć,Konkurencja 1,Czas 1,Konkurencja 2,Czas 2,Rok urodzenia
Kowalska,Aleksandra,K,100m dowolny,"1:11,5",50m motylkowy,"35,49",2005
```
---

## Krok 2: Konfiguracja klubu (plik JSON)

W katalogu `configs/` znajdują się 3 gotowe szablony (z fikcyjnymi danymi):

1. `configs/club_config.example.json` — standardowe zawody Open / AMWiM.
2. `configs/liga_akademicka.example.json` — zawody z predefiniowaną listą klubów (`update_existing`) oraz z limitami kadrowymi 6–8 M/K i max 2 osoby z podwójnym startem na płeć.
3. `configs/custom_categories.example.json` — zawody z podziałem na dwie kategorie na podstawie kolumny z formularza (np. pierwszoroczniaki + Open 20+).

Skopiuj wybrany szablon **poza folder repozytorium** (np. jako `moj_klub.json`) i wpisz swoje dane klubu, kontakt oraz czasy sztafet.

---

## Krok 3: Uruchomienie generatora

Możesz uruchomić generator na dwa sposoby — przez okna wyboru plików (`start.bat`) albo bezpośrednio z wiersza poleceń (`lenex_gen.py`).

### Sposób 1: Okna wyboru plików (`start.bat`)

Najwygodniejsza opcja, jeśli nie chcesz ręcznie wpisywać ścieżek do plików w terminalu:

* Po wykonaniu jednorazowej instalacji uruchom dwuklikiem plik **`start.bat`**.
* Kolejne okna dialogowe poprowadzą Cię przez wybór: konfiguracji klubu (`.json`), zaproszenia (`.lxf` / `.lef`), pliku zgłoszeń (`.csv`) oraz miejsca zapisu pliku wynikowego (`.lxf`).
* Ostatnio użyte ścieżki zapisują się lokalnie w pliku `.last_paths.json` (ignorowanym przez Git), więc kolejne uruchomienia otwierają się od razu w poprzednich folderach.
* Po zakończeniu okno konsoli pozostaje otwarte (`pause`), aby można było spokojnie przeczytać podsumowanie i komunikaty walidacji.

### Sposób 2: Wiersz poleceń (CLI)

Podstawowe polecenie (Windows PowerShell):

```powershell
.\.venv\Scripts\python.exe lenex_gen.py `
  -c "sciezka\do\moj_klub.json" `
  -i "sciezka\do\zaproszenie.lxf" `
  -s "sciezka\do\zgloszenia.csv" `
  -o "sciezka\do\gotowe_zgloszenie.lxf"
```

### Dodatkowe flagi wiersza poleceń (nadpisują ustawienia z JSON)
- `--club-mode {create,update_existing,update_or_create}` — sposób obsługi węzła `<CLUB>`.
- `--age-matching {open,auto,csv_column}` — sposób dopasowania kategorii wiekowej.
- `--birthdate-policy {real_year,omit,clamp_to_event}` — polityka dat urodzenia.
- `--strip-polish` — usuwa polskie znaki diakrytyczne z wygenerowanego pliku.
- `--strict` — blokuje zapis pliku `.lxf`, jeśli wykryto naruszenie limitów z sekcji `validation`.

---

## Opis opcji konfiguracyjnych

### Sekcja `settings`
- `club_mode`:
  - `"update_or_create"` *(domyślne)* — aktualizuje istniejący klub w zaproszeniu (szuka po `code` lub `name`), a jeśli go nie ma, dodaje nowy.
  - `"update_existing"` — wymaga, aby klub już istniał w zaproszeniu (idealne na rundy Ligi Akademickiej). W razie literówki wypisuje listę dostępnych nazw z pliku i przerywa zapis.
  - `"create"` — zawsze tworzy nowy węzeł klubu.
- `age_matching`:
  - `"open"` — przypisuje wszystkich zawodników do konkurencji bez podziału na roczniki.
  - `"auto"` — dopasowuje wiek zawodnika (wyliczony z `AGEDATE` w zaproszeniu) do `agemin`/`agemax`.
  - `"csv_column"` — rozdziela zawodników według reguł z `category_mapping`.
- `birthdate_policy`:
  - `"real_year"` — wpisuje `RRRR-01-01` na podstawie kolumny `Rok urodzenia`.
  - `"omit"` — pomija atrybut `birthdate`.
  - `"clamp_to_event"` — przycina rocznik do widełek wiekowych wybranej konkurencji (z opcjonalnym `omit_if_too_young`).

### Sekcja `relays`
Każda sztafeta ma pole `"enabled": true/false` oraz tablicę `"times"`. Liczba czasów w tablicy określa liczbę zgłaszanych drużyn (np. `["00:01:40.00", "00:01:48.50"]` zgłosi sztafetę nr 1 i nr 2). Pola `agemin` i `agemax` ustawione na `null` dopasowują sztafetę do każdej kategorii, a konkretne liczby (np. `"agemin": 20`) kierują ją tylko do wybranej grupy wiekowej.

### Sekcja `validation`
Wszystkie pola są opcjonalne (`null` wyłącza sprawdzenie):
- `min_male`, `max_male`, `min_female`, `max_female` — limity liczebności kadry.
- `min_entries_per_athlete`, `max_entries_per_athlete` — limity startów indywidualnych na zawodnika.
- `max_athletes_with_multiple_entries` — łączny limit osób z 2+ startami.
- `max_athletes_with_multiple_entries_male`, `max_athletes_with_multiple_entries_female` — limity osób z 2+ startami osobno dla mężczyzn i kobiet.
- `strict` — `false` wypisuje ostrzeżenie i zapisuje plik; `true` blokuje zapis.

---

## Bezpieczeństwo i RODO

- **Przetwarzanie w 100% lokalne:** dane zawodników nigdy nie opuszczają Twojego komputera ani nie są wysyłane do żadnych zewnętrznych usług.
- **Ochrona przed złośliwymi plikami zaproszeń:** parser korzysta z biblioteki `defusedxml` (ochrona przed atakami XXE / Billion Laughs) oraz twardego limitu rozmiaru 20 MB w pamięci (ochrona przed Zip Bomb i Zip Slip — archiwum nie jest rozpakowywane na dysk).
- **Higiena repozytorium:** plik `.gitignore` blokuje przypadkowe dodanie prywatnych plików `*.csv`, `*.lxf`, `*.lef` i `*config.json` do Gita.

---

## Licencja

Projekt udostępniany na licencji [MIT](LICENSE).