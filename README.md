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
- Jaki jest limit kaptanu w truskawkach?
- Jakie były ostatnie alerty RASFF dotyczące drobiu z Polski?

## Najprościej: poproś model

Jeśli używasz agenta z dostępem do terminala (Claude Code, Codex, Gemini CLI, Copilot, Cursor), wklej mu:

> Zainstaluj i podłącz serwer MCP z https://github.com/patthub/zywnosc-radar. Postępuj według pliku AGENTS.md z tego repozytorium.

Instrukcja dla modeli jest w [AGENTS.md](AGENTS.md): instalacja, podłączenie, sprawdzenie i zasady odpowiadania na pytania prawne.
Poniżej to samo krok po kroku dla ludzi.

## Instalacja

Potrzebujesz [uv](https://docs.astral.sh/uv/getting-started/installation/) (sam pobierze Pythona) i ok. 2 GB miejsca.

```bash
git clone https://github.com/patthub/zywnosc-radar.git
cd zywnosc-radar
curl -fL https://github.com/patthub/zywnosc-radar/releases/latest/download/prawo.db.gz | gunzip > prawo.db
uv run prawo.py
```

Trzecie polecenie pobiera gotową bazę, a czwarte dociąga zmiany od dnia jej przygotowania i to, czego w pliku nie ma
(poradniki organizacji branżowych bez otwartej licencji). Na Windows pobierz plik z
[Releases](https://github.com/patthub/zywnosc-radar/releases/latest) i rozpakuj go do folderu projektu jako `prawo.db`.

Możesz też pominąć trzecie polecenie i zbudować bazę od zera.

`uv run prawo.py` pobiera źródła i model językowy (ok. 0,5 GB). Budowa od zera trwa ok. 2 godzin:
ok. pół godziny pobierania i ok. 1,5 godziny indeksowania prawie 100 tys. fragmentów. Możesz je przerwać i wznowić tym samym
poleceniem. Akty bazowe są indeksowane najpierw, więc pytać można wcześniej. Kolejne aktualizacje trwają ok. 10 minut.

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

Zadziała na macOS i Windows. Serwer działa lokalnie, więc nie połączysz go z claude.ai w przeglądarce ani z telefonem.

1. Zainstaluj projekt i pobierz bazę według sekcji [Instalacja](#instalacja).
2. Zamknij Claude Desktop całkowicie: na macOS `Cmd+Q`, na Windows ikona Claude przy zegarze → **Quit**. Samo zamknięcie okna nie wystarczy.
3. W terminalu, w folderze projektu, uruchom:

   ```bash
   uv run podlacz.py claude-desktop
   ```

   Skrypt dopisze serwer do konfiguracji, zachowa inne ustawienia i zrobi kopię pliku.
4. Uruchom Claude Desktop. Pod polem rozmowy kliknij **+** → **Connectors**. Na liście powinien być `zywnosc-radar`.
5. Zapytaj, np.: „Użyj zywnosc-radar: co musi być na etykiecie suplementu diety w Polsce, a co wynika z prawa UE?”.
   Przy pierwszym użyciu Claude poprosi o zgodę na narzędzie.

Nie przenoś potem folderu projektu, bo konfiguracja zapisuje jego ścieżkę. Po przeniesieniu powtórz kroki 2–4.

**Jeśli chcesz, żeby model zawsze sięgał do bazy,** utwórz w Claude projekt (Projects) i wpisz w jego instrukcjach:

> Na pytania o prawo żywnościowe odpowiadaj na podstawie serwera zywnosc-radar. Znajdź przepis, przeczytaj go w całości
> i podaj link. Sprawdź prawo UE i polskie. Jeśli baza nie ma odpowiedzi, napisz to.

**Gdy serwera nie widać:**

- Otwórz **Settings → Developer**. Przy serwerze jest jego stan i błąd, a **Edit Config** pokazuje plik konfiguracji.
- Jeśli w pliku nie ma `zywnosc-radar`, dodaj go ręcznie, zapisz plik i uruchom aplikację ponownie:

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

  Na Windows w ścieżkach używaj `\\` zamiast `\`.
- Logi: na macOS `~/Library/Logs/Claude/mcp-server-zywnosc-radar.log`, na Windows `%APPDATA%\Claude\logs`.

**Odłączenie:** usuń wpis `zywnosc-radar` z tego samego pliku i uruchom aplikację ponownie.

### Własny serwer (Docker), bez instalacji na komputerach użytkowników

Serwer stoi w jednym miejscu, np. na domowym mini PC albo VPS, a w Claude wkleja się tylko adres. Działa wtedy także
w claude.ai w przeglądarce i w telefonie. Potrzeba 4 GB RAM, 10 GB dysku i [Dockera](https://docs.docker.com/engine/install/).

1. Na serwerze:

   ```bash
   git clone https://github.com/patthub/zywnosc-radar.git
   cd zywnosc-radar
   docker compose up -d
   docker compose logs -f
   ```

   Serwer sam pobierze model i gotową bazę (ok. 0,8 GB). Gdy w logach pojawi się „Baza gotowa”, wyjdź przez `Ctrl+C`.
   Potem raz dziennie aktualizuje bazę i sam wstaje po restarcie komputera.
2. Wystaw go w internecie przez tunel, bez otwierania portów w routerze. Claude łączy się ze swojej chmury, więc sama sieć
   domowa nie wystarczy. Najprościej przez [Tailscale Funnel](https://tailscale.com/kb/1223/funnel), po instalacji Tailscale:

   ```bash
   sudo tailscale funnel --bg 8000
   ```

   Polecenie wypisze adres w rodzaju `https://serwer.nazwa.ts.net`. Jeśli masz własną domenę, użyj
   [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/) do `http://localhost:8000`.
3. W Claude: **Settings → Connectors → Add custom connector** i wklej adres **z końcówką `/mcp`**, np.
   `https://serwer.nazwa.ts.net/mcp`. Logowania nie ma, więc pola OAuth zostaw puste.

Nowa wersja: `git pull && docker compose up -d --build`. Baza zostaje w wolumenie `dane`.

**Serwer jest publiczny i bez logowania:** każdy, kto zna adres, może zadawać pytania. Baza zawiera tylko publiczne teksty,
a wspólny limit to 120 żądań na minutę (`LIMIT_NA_MINUTE` w `compose.yaml`). Treść pytań przechodzi przez Twój serwer
i dostawcę tunelu, więc nie wpisuj w nich poufnych danych.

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
| `szukaj_w_rejestrze` | Alerty RASFF, oświadczenia zdrowotne, katalog nowej żywności; pytania po angielsku |
| `pestycydy` | Obowiązujące limity pozostałości pestycydów dla produktu, na żywo z bazy Komisji |

## Aktualizacja

`./codziennie.sh` włącza na macOS codzienną aktualizację o 7:30, a `./codziennie.sh stop` ją wyłącza.
Na Linuksie dodaj `uv run --directory /ścieżka/do/zywnosc-radar prawo.py` do crona.
Serwer dodatkowo odświeża bazę w tle przy starcie i raz dziennie. Jeśli bazy nie ma, sam pobierze gotową. O awarii źródła ostrzega każda odpowiedź
narzędzi. Wybrane źródła odświeżysz przez np. `uv run prawo.py Sejm GIS`.

## Co jest w bazie

Stan na 31 grudnia 2026 r. Bazę budujesz u siebie, więc Twoje liczby będą się trochę różnić.

**4549 dokumentów**, 73 mln znaków, 97,5 tys. przeszukiwanych fragmentów, plik 760 MB:

| Rodzaj | Dokumenty | Znaki (mln) | Skąd |
|---|---:|---:|---|
| Prawo UE | 818 | 19,6 | Cellar / EUR-Lex; w tym 38 aktów bazowych |
| Prawo polskie | 247 | 4,0 | API Sejmu; w tym 16 aktów bazowych |
| Orzecznictwo UE | 185 | 9,1 | Cellar / EUR-Lex |
| Orzecznictwo polskie | 150 | 7,6 | SAOS |
| Projekty UE | 27 | 4,1 | Cellar / EUR-Lex |
| Projekty polskie | 70 | 4,1 | wykaz prac rządu (57), druki sejmowe (13) |
| Wytyczne UE | 132 | 11,7 | DG SANTE (83), EUR-Lex (49) |
| Wytyczne polskie | 97 | 2,3 | GIS (54), IJHARS (21), GIW (20), Ministerstwo Rolnictwa (2) |
| Dokumenty UE | 130 | 2,1 | strony DG SANTE (99), EUR-Lex (31) |
| Komunikaty | 510 | 1,6 | IJHARS (328), GIS (89), GIW (77), Komisja (8), Ministerstwo Rolnictwa (6), EFSA (2) |
| Nauka | 2183 | 7,3 | opinie EFSA (2043) i Europe PMC (53) jako streszczenia, Przegląd Prawa Rolnego (87) z pełnym tekstem |

161 z 818 aktów UE ma tylko tytuł i link. To głównie akty zmieniające, których treść jest w tekstach skonsolidowanych.

**Rejestry** (osobno, 37,2 tys. pozycji):

| Rejestr | Pozycje | Zakres |
|---|---:|---|
| RASFF | 33 899 | alerty od 2 stycznia 2020 r., w tym 2419 o produktach pochodzących z Polski |
| Oświadczenia zdrowotne | 2337 | 269 dozwolonych, 2067 odrzuconych, 1 cofnięte |
| Katalog nowej żywności | 1005 | status składników według Komisji |

Limity pestycydów nie są zapisywane: baza ma nazwy 381 pozycji (produktów i ich grup), a `pestycydy` odczytuje limity na żywo.

## Źródła

**Unia Europejska**

- **Cellar (Urząd Publikacji UE):** 38 aktów bazowych w wersji skonsolidowanej (lista `EU_ACTS` w `prawo.py`), a także
  obowiązujące akty, wyroki TSUE i opinie rzeczników, wytyczne i projekty, które je cytują lub mają za podstawę prawną
- **Komisja Europejska (DG SANTE):** strony i wytyczne w PDF, aktualności; **EFSA:** aktualności i streszczenia opinii od 2018 r.
- **Rejestry DG SANTE** (narzędzie `szukaj_w_rejestrze`): alerty RASFF od 2020 r., oświadczenia zdrowotne, katalog nowej żywności
- **Baza pestycydów UE** (narzędzie `pestycydy`): obowiązujące limity pozostałości, pobierane na żywo przy każdym pytaniu

**Polska**

- **API Sejmu:** 10 ustaw i 6 rozporządzeń bazowych (lista `PL_ACTS`), pozostałe obowiązujące rozporządzenia wykonawcze i inne akty o żywności,
  druki sejmowe z uzasadnieniami i przebieg prac
- **Wykaz prac legislacyjnych rządu:** projekty przed skierowaniem do Sejmu
- **GIS** (ostrzeżenia, aktualności, wyjaśnienia) i **IJHARS** (aktualności, wyjaśnienia), aktualności najdalej od 2024 r.;
  **Ministerstwo Rolnictwa:** najnowsze aktualności, bo starszych strona nie udostępnia
- **GIW:** instrukcje i wytyczne Głównego Lekarza Weterynarii, wyjaśnienia i aktualności o żywności od 2024 r.
- **SAOS:** orzeczenia sądów powszechnych

**Nauka** (status „nauka”, nigdy nie jest prawem)

- **Przegląd Prawa Rolnego (UAM):** artykuły o żywności z pełnym tekstem, na licencjach Creative Commons
- **Europe PMC:** streszczenia otwartych artykułów o unijnym prawie żywnościowym, po angielsku

Własne PDF-y (np. wytyczne branżowe) zapisz w folderze `wytyczne` i uruchom `uv run prawo.py Pliki`.

## Ograniczenia

- Tekst może nie obejmować najnowszych zmian. Mówią o tym uwagi przy każdym akcie („UWAGA: tekst w bazie nie uwzględnia…”).
- **Pozostałości pestycydów (rozp. 396/2005):** tekst rozporządzenia w bazie jest ze starszej konsolidacji, bo nowszej nie ma w HTML.
  Limity podaje `pestycydy`; to narzędzie wymaga internetu i nie pokazuje limitów, które dopiero zaczną obowiązywać.
- Rejestry są po angielsku. Katalog nowej żywności ma charakter informacyjny.
- Tabele z limitami są zapisane wierszami, komórki rozdziela „|”. Przy ważnych liczbach sprawdź oryginał pod linkiem.
- Polskie akty pochodzą z PDF: tabele w załącznikach rozporządzeń mogą mieć pomieszane kolumny.
- Brakuje orzeczeń NSA i WSA (ich serwis zabrania automatom wyszukiwania), a to one oceniają decyzje sanepidu i IJHARS.
- Brakuje UOKiK (`robots.txt` wyklucza boty AI), RCL (blokuje automaty).
- Akty czysto zmieniające mają tylko tytuł i link, bo ich treść jest w tekstach skonsolidowanych.
- Temat rozpoznają słowa kluczowe, więc wśród nowości trafiają się wpisy poboczne.
- To narzędzie do wyszukiwania źródeł, nie porada prawna.

## Rozwój

`uv run test_prawo.py` sprawdza parsery, wykrywanie zmian i trafność na 28 pytaniach kontrolnych.

Kod: licencja [MIT](LICENSE). Teksty prawne i dokumenty pochodzą z serwisów wymienionych wyżej i licencja MIT ich nie
obejmuje. Gotowa baza w Releases jest udostępniona niekomercyjnie, z linkiem do źródła przy każdym dokumencie:

- treści Komisji Europejskiej i rejestry DG SANTE: © Unia Europejska, CC BY 4.0,
- Przegląd Prawa Rolnego: CC BY 4.0 lub CC BY-SA 4.0 (autor i licencja są w uwagach do artykułu),
- streszczenia EFSA Journal: CC BY-ND lub CC BY, streszczenia z Europe PMC: CC BY, CC BY-NC lub CC BY-NC-ND.

Baza zawiera wyodrębniony tekst, nie oryginalne pliki. Jeśli masz prawa do któregoś tekstu i nie chcesz go tutaj, zgłoś to w Issues.
