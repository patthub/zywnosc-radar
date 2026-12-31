# zywnosc-radar

Lokalna baza **prawa żywnościowego Unii Europejskiej i Polski** dla modeli AI: rozporządzenia i dyrektywy UE, polskie ustawy
i rozporządzenia, projekty, wytyczne, orzeczenia, ostrzeżenia i komunikaty. Codziennie sprawdza oficjalne źródła
i zapamiętuje, co się zmieniło. Siostrzany projekt [prawo-radar](https://github.com/patthub/prawo-radar) robi to samo dla prawa nowych technologii.

Działa na Twoim komputerze jako serwer [MCP](https://modelcontextprotocol.io). Nie wymaga kluczy API, a model
odpowiada na podstawie tekstu przepisu i podaje link do źródła.

Przykładowe pytania:

- Co musi być na etykiecie suplementu diety w Polsce, a co wynika z prawa UE?
- Czy mogę napisać na opakowaniu „wspiera odporność”?
- Jaka kara grozi za wprowadzenie do obrotu zafałszowanego artykułu rolno-spożywczego?
- Co nowego w prawie żywnościowym w ostatnim miesiącu?

## Instalacja

Potrzebujesz [uv](https://docs.astral.sh/uv/getting-started/installation/) (sam pobierze Pythona) i ok. 2 GB miejsca.
W folderze projektu:

```bash
uv run prawo.py
```

Polecenie pobiera źródła, buduje bazę i pobiera model językowy (ok. 0,5 GB). Pierwsze uruchomienie trwa ok. 1,5 godziny:
ok. 20 minut pobierania i ponad godzinę indeksowania ok. 80 tys. fragmentów. Możesz je przerwać i wznowić tym samym
poleceniem. Akty bazowe są indeksowane najpierw, więc pytać można wcześniej. Kolejne aktualizacje trwają ok. 15 minut.

## Podłączenie do modeli

W przykładach zamień:

- `/ścieżka/do/zywnosc-radar` na pełną ścieżkę folderu (wypisze ją `pwd`),
- `/ścieżka/do/uv` na wynik `which uv` (Windows: `where uv`). Aplikacje okienkowe często nie widzą samego `uv`.

### Claude Code

W folderze projektu:

```bash
claude mcp add --scope user zywnosc-radar -- uv run --directory "$PWD" server.py
```

### Claude Desktop

Zamknij aplikację i uruchom w folderze projektu `uv run podlacz.py claude-desktop`. Skrypt zachowa inne ustawienia
i zrobi kopię pliku. Możesz też zrobić to ręcznie: Settings → Developer → Edit Config otwiera plik `claude_desktop_config.json`. Dodaj:

```json
{
  "mcpServers": {
    "zywnosc-radar": {
      "command": "/ścieżka/do/uv",
      "args": ["run", "--directory", "/ścieżka/do/zywnosc-radar", "server.py"]
    }
  }
}
```

Zamknij aplikację całkowicie i uruchom ją ponownie. Na Windows w ścieżkach używaj `\\` zamiast `\`.

### OpenAI Codex

```bash
codex mcp add zywnosc-radar -- uv run --directory "$PWD" server.py
```

Z tej samej konfiguracji (`~/.codex/config.toml`) korzysta też aplikacja ChatGPT na komputer.

### ChatGPT w przeglądarce

Nie łączy się z serwerami lokalnymi bezpośrednio. Potrzebny jest
[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) od OpenAI, konto na ich platformie
i uprawnienia administratora przestrzeni roboczej. Prościej użyć aplikacji na komputer.

### Gemini CLI

```bash
gemini mcp add -s user zywnosc-radar uv run --directory "$PWD" server.py
```

Jeśli polecenie źle odczyta argumenty, dodaj blok `mcpServers` z sekcji Claude Desktop do `~/.gemini/settings.json`.

### VS Code i GitHub Copilot

Paleta poleceń → **MCP: Add Server** → **Command (stdio)** i wklej:

```
/ścieżka/do/uv run --directory /ścieżka/do/zywnosc-radar server.py
```

### Modele lokalne (LM Studio)

Zakładka **Program** → **Install** → **Edit mcp.json**. Dodaj sam wpis `"zywnosc-radar": {…}` z sekcji Claude Desktop,
bez zewnętrznego `mcpServers`. Wybierz model, który obsługuje narzędzia.

### Inne programy

Każdy klient MCP obsługujący serwery lokalne (stdio), np. Cursor, potrzebuje tych samych danych: polecenia `uv`
i argumentów `run --directory /ścieżka/do/zywnosc-radar server.py`.

### Sprawdzenie

Zapytaj: „Użyj zywnosc-radar i pokaż art. 9 rozporządzenia 1169/2011”. Odpowiedź powinna zawierać tekst przepisu i link do EUR-Lex.

## Narzędzia

| Narzędzie | Co robi |
|---|---|
| `szukaj` | Szuka po słowach i po znaczeniu, najpierw przepisy (UE i polskie), potem inne źródła |
| `pobierz_artykul` | Zwraca pełny tekst artykułu, motywu lub załącznika; długie załączniki częściami |
| `co_nowego` | Pokazuje nowości i zmiany z wybranej liczby dni, osobno dla prawa UE i polskiego |

## Aktualizacja

`./codziennie.sh` włącza na macOS codzienną aktualizację o 7:30, a `./codziennie.sh stop` ją wyłącza.
Na Linuksie dodaj `uv run --directory /ścieżka/do/zywnosc-radar prawo.py` do crona.
Serwer dodatkowo odświeża bazę w tle przy starcie, jeśli minęło 20 godzin. O awarii źródła ostrzega każda odpowiedź
narzędzi. Wybrane źródła odświeżysz przez np. `uv run prawo.py Sejm GIS`.

## Źródła

**Unia Europejska**

- **Cellar (Urząd Publikacji UE):** 38 aktów bazowych w wersji skonsolidowanej (lista `EU_ACTS` w `prawo.py`), a także
  obowiązujące akty, wyroki TSUE i opinie rzeczników, wytyczne i projekty, które je cytują lub mają za podstawę prawną
- **Komisja Europejska (DG SANTE):** strony i wytyczne w PDF, aktualności; **EFSA:** aktualności i streszczenia opinii

**Polska**

- **API Sejmu:** 10 ustaw i 6 rozporządzeń bazowych (lista `PL_ACTS`), pozostałe obowiązujące rozporządzenia wykonawcze i inne akty o żywności,
  druki sejmowe z uzasadnieniami i przebieg prac
- **Wykaz prac legislacyjnych rządu:** projekty przed skierowaniem do Sejmu
- **GIS** (ostrzeżenia, aktualności, wyjaśnienia) i **IJHARS** (aktualności, wyjaśnienia) od 2024 r.;
  **Ministerstwo Rolnictwa:** najnowsze aktualności, bo starszych strona nie udostępnia
- **SAOS:** orzeczenia sądów powszechnych

Własne PDF-y (np. wytyczne branżowe) zapisz w folderze `wytyczne` i uruchom `uv run prawo.py Pliki`.

## Ograniczenia

- Tekst może nie obejmować najnowszych zmian. Mówią o tym uwagi przy każdym akcie („UWAGA: tekst w bazie nie uwzględnia…”).
- **Pozostałości pestycydów (rozp. 396/2005):** Cellar ma tekst HTML tylko starszej konsolidacji. Aktualne limity sprawdzaj
  w [bazie pestycydów UE](https://food.ec.europa.eu/plants/pesticides/eu-pesticides-database_en).
- Tabele z limitami są zapisane wierszami, komórki rozdziela „|”. Przy ważnych liczbach sprawdź oryginał pod linkiem.
- Polskie akty pochodzą z PDF: tabele w załącznikach rozporządzeń mogą mieć pomieszane kolumny.
- Brakuje orzeczeń NSA i WSA (ich serwis zabrania automatom wyszukiwania), a to one oceniają decyzje sanepidu i IJHARS.
- Brakuje UOKiK (`robots.txt` wyklucza boty AI), RCL (blokuje automaty), zgłoszeń RASFF i weterynarii (GIW).
- Akty czysto zmieniające mają tylko tytuł i link, bo ich treść jest w tekstach skonsolidowanych.
- Temat rozpoznają słowa kluczowe, więc wśród nowości trafiają się wpisy poboczne.
- To narzędzie do wyszukiwania źródeł, nie porada prawna.

## Rozwój

`uv run test_prawo.py` sprawdza parsery, wykrywanie zmian i trafność na 28 pytaniach kontrolnych.

Kod: licencja [MIT](LICENSE). Teksty prawne i dokumenty pochodzą z serwisów wymienionych wyżej. Repozytorium ich nie
zawiera, każdy pobiera je bezpośrednio ze źródeł.
