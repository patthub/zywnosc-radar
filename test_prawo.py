"""Testy: `uv run test_prawo.py`. Część offline działa zawsze, test trafności wymaga pobranej bazy."""
import asyncio
import gzip
import json
import tempfile
from pathlib import Path

import podlacz
import prawo
import server

EU = """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<div id="rct_1"><p>(1)</p><p>Motyw.</p></div>
<div id="art_6"><p>Artykuł 6</p><div id="art_6.tit_1"><p>Tytuł</p></div>
<table><tr><td><p>a)</p></td><td><p>▼M1 pierwszy <span>punkt</span>;</p></td></tr></table></div>
</body></html>"""

PL = """Art. 1. Ustawa określa kary pienięż-
ne.
Dziennik Ustaw – 2 – Poz. 1003
Art. 2. W ustawie zmienianej:
Art. 77. Cytowany przepis innej ustawy.
Art. 2a. Dodany.
Art. 3. Koniec."""


OLD_EU = """<html xmlns="http://www.w3.org/1999/xhtml"><body><p>(1)</p><p>Pierwszy motyw.</p><p>(2)</p><p>Drugi motyw.</p>
<p>PRZYJMUJE ROZPORZĄDZENIE:</p><p>Artykuł 1</p><p>Zakres</p><p>1. Treść.</p><p>Artykuł 2</p><p>Przepis bez tytułu.</p>
<p>ZAŁACZNIK I</p><p>LIMITY</p><p>Artykuł 1</p><p>Cytat z innego aktu.</p>
<table><tr><td><p>E 200</p></td><td><p>Kwas sorbowy</p></td><td><p>1 000</p></td></tr></table></body></html>"""

UNIFIED = """©Kancelaria Sejmu s. 1/2
2026-11-02
Art. 1. Artykuły rolno-
-spożywcze.
Art. 2–4. (pominięte)
Art. 5. Dalej.
©Kancelaria Sejmu s. 2/2
2026-11-02
Art. 5a.) Dodany.
Art. 41. Po uchylonym rozdziale."""


def test_parsers():
    assert prawo.parse_eu([EU]) == [("motyw 1", "", "(1) Motyw."), ("art. 6", "Tytuł", "a) pierwszy punkt;")]
    wrong_id = EU.replace("</body>", '<div id="anx_V"><p>ZAŁĄCZNIK VII</p><p>T</p><p>x</p></div></body>')
    assert prawo.parse_eu([wrong_id])[-1] == ("załącznik VII", "T", "x")
    no_title = EU.replace('<div id="art_6.tit_1"><p>Tytuł</p></div>', "<p>1. Ustęp.</p>")
    assert prawo.parse_eu([no_title])[1] == ("art. 6", "", "1. Ustęp.\na) pierwszy punkt;")
    # starszy format bez identyfikatorów; wiersz tabeli zostaje w jednej linii
    assert prawo.parse_eu([OLD_EU]) == [
        ("motyw 1", "", "(1) Pierwszy motyw."), ("motyw 2", "", "(2) Drugi motyw."), ("art. 1", "Zakres", "1. Treść."),
        ("art. 2", "", "Przepis bez tytułu."),
        ("załącznik I", "LIMITY", "Artykuł 1\nCytat z innego aktu.\nE 200 | Kwas sorbowy | 1 000")]
    units = prawo.parse_pl(PL)
    assert [u[0] for u in units] == ["art. 1", "art. 2", "art. 2a", "art. 3"]
    assert units[0][2] == "Ustawa określa kary pieniężne."
    assert "Cytowany" in units[1][2]
    assert prawo.parse_pl(UNIFIED, True) == [
        ("art. 1", "", "Artykuły rolno-spożywcze."), ("art. 2", "", "(pominięte)"), ("art. 5", "", "Dalej."),
        ("art. 5a", "", "Dodany."), ("art. 41", "", "Po uchylonym rozdziale.")]
    restated = "§ 1. Z obwieszczenia.\nZałącznik do obwieszczenia Ministra\n§ 1. Właściwy.\n§ 2. Koniec."
    assert prawo.parse_pl(restated) == [("§ 1", "", "Właściwy."), ("§ 2", "", "Koniec.")]
    assert prawo.celex_status("32011R1169") == "prawo UE"
    assert prawo.celex_status("52018XC0608(01)", "Zawiadomienie Komisji w sprawie pytań") == "wytyczne UE"


def test_full_texts():
    """Treść spoza artykułów nie ginie."""
    table = "<p>" + "Tabela poza artykułami. " * 80 + "</p>"
    doc = EU.replace("pierwszy", "pierwszy " + "treść " * 600).replace("</body>", table + "</body>").encode()
    units = prawo.eu_units([doc])
    assert [u[0] for u in units] == ["motyw 1", "art. 6", "część 1"] and "Tabela" in units[2][2]
    assert "Tabela" in prawo.eu_units([EU.encode(), doc])[-1][2]  # kilka plików: całość w częściach
    regulation = "§ 1. Limity określa załącznik.\n§ 2. Wchodzi w życie.\nZałącznik\n" + "Substancja 10 mg.\n" * 100
    assert [u[0] for u in prawo.parse_pl(regulation)] == ["§ 1", "§ 2", "część 1"]
    with tempfile.TemporaryDirectory() as tmp, prawo.closing(prawo.connect(Path(tmp) / "t.db")) as db:
        parts = [("część 1", "", "Wstęp."), ("część 2", "", "Rybołówstwo."), ("część 3", "", "Etykiety żywności.")]
        for status, found in (("dokument UE", ["część 1", "część 3"]), ("prawo UE", ["część 1", "część 2", "część 3"])):
            prawo.save_doc(db, False, status, "EUR-Lex", status, "Sprawozdanie", "u", "2020-01-01")
            prawo.save_units(db, status, "v", parts)
            assert db.execute("SELECT count(*) FROM units WHERE doc=?", (status,)).fetchone()[0] == 3
            refs = db.execute("SELECT u.ref FROM chunks c JOIN units u ON u.id=c.unit WHERE u.doc=? ORDER BY c.id", (status,))
            assert [r[0] for r in refs] == found
        # stary dokument znaleziony dzisiaj nie jest nowością z dzisiaj
        assert {r[0] for r in db.execute("SELECT day FROM events")} == {"2020-01-01"}
    assert list(prawo.fetch_all(lambda x: 1 / x, [0, 1])) == [(1, 1.0)]
    assert server.collapse([("art. 1", "T"), ("część 1", ""), ("część 2", "")]) == ["art. 1 T", "część 1–2"]


def test_topic():
    for t in ("w sprawie znakowania środków spożywczych", "Novel food guidance", "o jakości handlowej", "składu suplementów diety"):
        assert prawo.on_topic(t), t
    for t in ("ustawa o refundacji leków, środków spożywczych specjalnego przeznaczenia żywieniowego oraz wyrobów medycznych",
              "o zawodzie lekarza weterynarii", "Animal transport"):
        assert not prawo.on_topic(t), t
    food = "Rozporządzenie Komisji (UE) 2024/1 z dnia 3 marca 2024 r. "
    assert prawo.wanted("32024R0001", food + "w sprawie żywności", "2024-03-03", "1") == "tekst"
    assert prawo.wanted("32024R0001", food + "w sprawie żywności", "2024-03-03", "0") is None  # uchylone
    assert prawo.wanted("62012CJ0299", "Wyrok. Green Swan. Oświadczenia zdrowotne o żywności, znak towarowy", "2013-07-18", None) == "tekst"
    assert prawo.wanted("32024R0001", food + "zatwierdzające zmianę w specyfikacji nazwy napoju", "2024-03-03", "1") is None
    assert prawo.wanted("32024R0001", food + "zmieniające rozporządzenie w sprawie żywności", "2024-03-03", "1") == "tytuł"


def test_refs():
    for given, expected in {"6": "art. 6", "Artykuł 4A": "art. 4a", "zał. iii": "załącznik III", "art. 9 ust. 1 lit. c": "art. 9",
                            "III": "załącznik III", "motyw 12": "motyw 12", "§ 4 ust. 2": "§ 4", "załącznik": "załącznik 1",
                            "Załącznik VII część A": "załącznik VII", "część 2": "część 2"}.items():
        assert server.normalize_ref(given) == expected, given


def test_versions():
    """Niepełna odpowiedź Cellar (starsza wersja albo żadna) nie cofa tekstu w bazie."""
    celex, saved = "32011R1169", (prawo.sparql, prawo.eu_files, prawo.get)
    files = lambda ids: {i: ("pol", [i]) for i in ids}
    prawo.sparql = lambda q: [{"t": "T", "d": "2011-10-25"}] if "expression_title" in q else []
    prawo.eu_files, prawo.get = files, lambda url, **_: EU.replace("Tytuł", url).encode()
    try:
        with tempfile.TemporaryDirectory() as tmp, prawo.closing(prawo.connect(Path(tmp) / "t.db")) as db:
            for dates, expected in ((["20180101"], "2018-01-01"), (["20250401", "20180101"], "2025-04-01"),
                                    (["20180101"], "2025-04-01"), ([], "2025-04-01")):
                prawo.sync_eu_act(db, celex, "FIC", dates, False)
                assert prawo.current_version(db, celex) == expected
                assert expected.replace("-", "") in db.execute("SELECT url FROM docs").fetchone()[0]
    finally:
        prawo.sparql, prawo.eu_files, prawo.get = saved


def test_long_units():
    """Długi załącznik jest czytany częściami, a wyszukiwarka wskazuje właściwą."""
    db_path = prawo.DB
    with tempfile.TemporaryDirectory() as tmp:
        prawo.DB = Path(tmp) / "t.db"
        try:
            with prawo.closing(prawo.connect()) as db, db:
                prawo.save_doc(db, False, "X", "s", "prawo UE", "T", "u", "2020-01-01", name="wykaz")
                text = "\n".join(f"substancja{i} | limit | {i} mg" for i in range(3000))
                prawo.save_units(db, "X", "v", [("załącznik II", "", text)])
            first, second = server.pobierz_artykul("wykaz", "zał. II"), server.pobierz_artykul("X", "II", 2)
            assert "czesc=2" in first and len(first) < 32_000 and "substancja2999 " not in first
            unit = {"text": text, "passage": "substancja1500 | limit | 1500 mg"}
            assert "z części 2 " in server.where(unit) and "substancja1500 " in second
        finally:
            prawo.DB = db_path


def test_title_match():
    terms = prawo.stems("definicja żywności")
    assert prawo.title_match(terms, "Definicja „żywności”") and not prawo.title_match(terms, "Definicje")
    assert prawo.title_match(prawo.stems("możliwość śledzenia dostawców"), "Możliwość śledzenia")
    assert not prawo.title_match(terms, "")


def test_balance():
    """Prawo polskie nie znika pod liczniejszym unijnym i odwrotnie."""
    statuses = ["prawo UE"] * 9 + ["prawo PL"] * 3
    assert prawo.balanced(list(range(12)), statuses, 6) == [0, 1, 2, 3, 9, 10]
    assert prawo.balanced([1, 2], ["prawo UE"] * 2, 6) == [1, 2]


def test_registers():
    """Rejestry: łączenie wierszy, szukanie wszystkich słów, zły wybór produktu i puste MRL_DISPLAY."""
    with tempfile.TemporaryDirectory() as tmp, prawo.closing(prawo.connect(Path(tmp) / "t.db")) as db:
        products = {"PL": ["OWOCE", "b) truskawki", "Napary", "Truskawka"], "EN": ["FRUITS", "(b) strawberries", "Infusions", "Strawberry"]}
        parents, codes = [None, 1, None, 3], ["01", "0152000", "06", "0632010"]
        limits = [{"PESTICIDE_RESIDUE_NAME": "Captan", "MRL_VALUE": "1.50", "MRL_LOD": None, "MRL_DISPLAY": None, "MRL_FOOTNOTE": None},
                  {"PESTICIDE_RESIDUE_NAME": "Glyphosate", "MRL_VALUE": "0.10", "MRL_LOD": "*", "MRL_DISPLAY": "0.1*", "MRL_FOOTNOTE": None}]
        sante = prawo.sante
        prawo.sante = lambda path, language=None, **_: limits if not language else [
            {"product_id": i + 1, "product_parent_id": parents[i], "product_code": codes[i], "product_name": n} for i, n in enumerate(products[language])]
        try:
            prawo.sync_products(db, True)
            assert prawo.pesticide_limits(2) == [("Captan", "1.5", ""), ("Glyphosate", "0.1*", "")]
        finally:
            prawo.sante = sante
        for query in ("truskawki", "strawberry"):
            best, _ = prawo.find_products(db, query)
            assert [(p["code"], p["group"]) for p in best] == [("0152000", "OWOCE / FRUITS"), ("0632010", "Napary / Infusions")], query
        assert prawo.find_products(db, "rower") == ([], [])

        rows = [("1", "", "u", "Vitamin B12 contributes to immunity", "Copper"), ("2", "", "u", "Vitamin C contributes to immunity", "")]
        prawo.save_register(db, "oświadczenia zdrowotne", rows)
        exact, found = prawo.search_register(db, "oświadczenia zdrowotne", "vitamin C immunity")
        assert exact and [r["id"] for r in found] == ["2"]
        exact, found = prawo.search_register(db, "oświadczenia zdrowotne", "vitamin C unicorn")
        assert not exact and found
        try:
            prawo.save_register(db, "oświadczenia zdrowotne", rows[:1])
            raise RuntimeError("ucięty rejestr nie może zastąpić pełnego")
        except ValueError:
            pass
        novel = dict.fromkeys(("description", "synonyms", "common_name", "novel_food_status_desc"))
        novel |= {"policy_item_code": "N", "novel_food_name": "Withania"}
        text = prawo.novel_rows([novel | {"part_of_novel_food": "Root", "novel_food_status": "Not novel in food"},
                                 novel | {"part_of_novel_food": "Leaf", "novel_food_status": "Novel food"}])[0][4]
        assert "(Root): Not novel in food" in text and "(Leaf): Novel food" in text


def test_giw_news():
    markup = """<li><span class="aktualnosc-data">2026-10-21</span> <h3> <a href="main/aktualnosci/Mleko/idn:7" title="x"> Mleko </a> </h3>
        <p>Zajawka.</p> </li>"""
    assert prawo.giw_news(markup) == {"https://www.wetgiw.gov.pl/main/aktualnosci/Mleko/idn:7": ("2026-10-21", "Mleko", "Zajawka.")}


def test_giw_resume():
    """Przerwane pierwsze pobieranie dobiera starsze wpisy, mimo że pierwsza strona listy jest już znana."""
    item = lambda n, day: (f'<li><span class="aktualnosc-data">{day}</span> <h3><a href="main/aktualnosci/a/idn:{n}">Mleko {n}</a></h3></li>')
    pages = {1: item(1, "2026-02-01"), 2: item(2, "2026-01-01"), 3: item(3, "2020-01-01")}
    get, sleep, news, seen = prawo.get, prawo.time.sleep, prawo.GIW_NEWS, []

    def fake(url, **_):
        seen.append(url)
        if "/st:" in url:
            return pages[int(url.split(":")[-1])].encode()
        return b"" if "idn:" not in url else b"<h1>Mleko</h1> Tresc komunikatu"  # pusta strona: uszkodzona odpowiedź

    with tempfile.TemporaryDirectory() as tmp, prawo.closing(prawo.connect(Path(tmp) / "t.db")) as db:
        prawo.get, prawo.time.sleep, prawo.GIW_NEWS = fake, lambda s: None, ["main/aktualnosci"]
        prawo_pages, prawo.GIW_PAGES = prawo.GIW_PAGES, ["strona"]
        try:
            first = prawo.GIW + "main/aktualnosci/a/idn:1"
            prawo.save_doc(db, True, first, "GIW", "komunikat", "Mleko 1", first, "2026-02-01")
            prawo.save_units(db, first, "v", prawo.chunks("Tresc"))
            prawo.sync_giw(db, True)
            assert [r[0][-1] for r in db.execute("SELECT id FROM docs ORDER BY id")] == ["1", "2"]
            seen.clear()
            prawo.sync_giw(db, False)
            assert not any(u.endswith("st:2") for u in seen)
        finally:
            prawo.get, prawo.time.sleep, prawo.GIW_NEWS, prawo.GIW_PAGES = get, sleep, news, prawo_pages


def test_changes():
    """Zmiana przepisu daje zdarzenie i zostawia archiwum; ucięty tekst nie nadpisuje bazy."""
    with tempfile.TemporaryDirectory() as tmp, prawo.closing(prawo.connect(Path(tmp) / "t.db")) as db:
        doc = lambda baseline, state: prawo.save_doc(db, baseline, "X", "s", "prawo UE", "T", "u", "2020-01-01", state)
        doc(True, "v1")
        v1 = [(f"art. {i}", "", f"treść {i}") for i in range(1, 11)]
        prawo.save_units(db, "X", "v1", v1)
        prawo.save_units(db, "X", "v1b", v1)  # bez zmian: nowa wersja, ale bez zdarzenia
        assert {r[0] for r in db.execute("SELECT version FROM units")} == {"v1b"}
        doc(False, "v2")
        prawo.save_units(db, "X", "v2", v1[:9] + [("art. 10", "", "nowelizacja")])
        events = [tuple(r) for r in db.execute("SELECT day, what FROM events")]
        assert events == [("2020-01-01", "nowy dokument"), (prawo.today(), "zmiana: v1 → v2"),
                          (prawo.today(), "zmiana treści: art. 10")]
        assert db.execute("SELECT count(*) FROM units WHERE current=0").fetchone()[0] == 10
        assert [r["ref"] for r in prawo.search(db, "nowelizacja")] == ["art. 10"]
        try:
            prawo.save_units(db, "X", "v3", v1[:3])
            raise SystemExit("ucięty tekst nadpisał bazę")
        except ValueError:
            pass


def test_connect():
    """Dopisanie serwera zachowuje resztę konfiguracji i nie rusza błędnego pliku."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "nowy" / "c.json"
        assert podlacz.add_server(path, {"command": "uv"}) is None  # nowy plik: nie ma czego kopiować
        old = {"mcpServers": {"inny": {"command": "x"}}, "motyw": "ciemny"}
        path.write_text(json.dumps(old), encoding="utf-8")
        backup = podlacz.add_server(path, {"command": "uv"})
        assert json.loads(backup.read_text(encoding="utf-8")) == old
        new = json.loads(path.read_text(encoding="utf-8"))
        assert new["mcpServers"].pop("zywnosc-radar") == {"command": "uv"} and new == old
        path.write_text("{błąd", encoding="utf-8")
        try:
            podlacz.add_server(path, {"command": "uv"})
            raise SystemExit("nadpisano błędny plik")
        except json.JSONDecodeError:
            assert path.read_text(encoding="utf-8") == "{błąd"


def test_refresh():
    """Serwer odświeża bazę pustą lub starą, a świeżej nie rusza."""
    db_path, sync, calls = prawo.DB, prawo.sync, []
    with tempfile.TemporaryDirectory() as tmp:
        prawo.DB, prawo.sync = Path(tmp) / "t.db", lambda: calls.append(1)
        try:
            for last_ok, expected in ((None, 1), ("2020-01-01T00:00:00+00:00", 2), ("2999-01-01T00:00:00+00:00", 2)):
                with prawo.closing(prawo.connect()) as db, db:
                    if last_ok:
                        db.execute("INSERT OR REPLACE INTO runs VALUES('x', ?, NULL)", (last_ok,))
                server.refresh_if_stale()
                assert len(calls) == expected, last_ok
        finally:
            prawo.DB, prawo.sync = db_path, sync


def test_ready_database():
    """Brak bazy: narzędzia mówią, że się przygotowuje. Pobrana baza pojawia się w całości, a istniejąca zostaje."""
    db_path, url = prawo.DB, prawo.READY_DB
    with tempfile.TemporaryDirectory() as tmp:
        prawo.DB, prawo.READY_DB = Path(tmp) / "dane" / "t.db", (Path(tmp) / "x.gz").as_uri()
        try:
            try:
                server.szukaj("miód")
                raise RuntimeError("bez bazy narzędzie musi zgłosić błąd")
            except ValueError as e:
                assert "przygotowywana" in str(e) and not prawo.DB.exists()
            (Path(tmp) / "x.gz").write_bytes(gzip.compress(b"nowa")[:-6])
            try:
                prawo.download_ready()
                raise RuntimeError("ucięty plik nie może zostać bazą")
            except EOFError:
                assert not list(prawo.DB.parent.iterdir())
            for content, expected in ((b"nowa", b"nowa"), (b"inna", b"nowa")):
                (Path(tmp) / "x.gz").write_bytes(gzip.compress(content))
                prawo.download_ready()
                assert prawo.DB.read_bytes() == expected and len(list(prawo.DB.parent.iterdir())) == 1
        finally:
            prawo.DB, prawo.READY_DB = db_path, url


def test_limit():
    async def app(scope, receive, send):
        await send({"status": 200})

    async def ask(limit, size=b"10"):
        sent = []

        async def send(message):
            sent.append(message)
        await limit({"type": "http", "headers": [(b"content-length", size)]}, None, send)
        return sent[0]["status"]

    async def run():
        limit = server.Limit(app, 2)
        assert [await ask(limit, b"200000"), await ask(limit), await ask(limit), await ask(limit)] == [413, 200, 200, 429]
        limit.times[0] -= 61
        assert await ask(limit) == 200
    asyncio.run(run())


FIC, GFL, HIG, CLAIMS, NOVEL, SUPL = "32011R1169", "32002R0178", "32004R0852", "32006R1924", "32015R2283", "DU/2007/1425"
BZ, JH, MARN, PRZEW = "DU/2006/1225", "DU/2001/44", "DU/2019/1680", "DU/2021/2262"
QUESTIONS = [
    (FIC, "wykaz danych szczegółowych, które są obowiązkowe na etykiecie żywności", "art. 9"),
    (FIC, "substancje powodujące alergie wykaz", "załącznik II|art. 21"),
    (FIC, "minimalna wielkość czcionki informacji obowiązkowych", "art. 13|załącznik IV"),
    (FIC, "sprzedaż żywności na odległość informacje przed zakupem", "art. 14"),
    (FIC, "kraj pochodzenia składnika podstawowego", "art. 26"),
    (FIC, "data minimalnej trwałości i termin przydatności do spożycia", "art. 24|załącznik X"),
    (FIC, "informacja nie może wprowadzać w błąd ani przypisywać właściwości leczniczych", "art. 7"),
    (FIC, "kto odpowiada za informacje na temat żywności", "art. 8"),
    (GFL, "definicja żywności", "art. 2"),
    (GFL, "możliwość śledzenia traceability dostawców i odbiorców", "art. 18"),
    (GFL, "obowiązek wycofania niebezpiecznej żywności z rynku", "art. 19"),
    (GFL, "kiedy środek spożywczy jest niebezpieczny", "art. 14"),
    (GFL, "zasada ostrożności", "art. 7"),
    (HIG, "analiza zagrożeń i krytyczne punkty kontroli HACCP", "art. 5"),
    (HIG, "rejestracja i zatwierdzanie zakładów", "art. 6"),
    (CLAIMS, "zakazane oświadczenia zdrowotne odwołujące się do zaleceń lekarzy", "art. 12"),
    (CLAIMS, "warunki użycia oświadczenia niska zawartość cukru", "załącznik 1"),
    (NOVEL, "definicja nowej żywności spożycie przed 15 maja 1997", "art. 3"),
    (NOVEL, "tradycyjna żywność z państwa trzeciego powiadomienie", "art. 14|art. 15"),
    (BZ, "powiadomienie Głównego Inspektora Sanitarnego o wprowadzeniu suplementu diety", "art. 29|art. 30|art. 31"),
    (BZ, "definicja suplementu diety", "art. 3"),
    (BZ, "kara pieniężna za brak rejestracji zakładu", "art. 103"),
    (BZ, "kto produkuje żywność szkodliwą dla zdrowia podlega grzywnie", "art. 96"),
    (SUPL, "oznakowanie suplementu diety zalecana porcja", "§ 5|§ 6"),
    (JH, "kara za wprowadzenie do obrotu artykułów zafałszowanych", "art. 40a"),
    (JH, "zadania Inspekcji Jakości Handlowej Artykułów Rolno-Spożywczych", "art. 17"),
    (MARN, "umowa z organizacją pozarządową o nieodpłatne przekazywanie żywności", "art. 3"),
    (PRZEW, "praktyki nieuczciwie wykorzystujące przewagę kontraktową", "art. 5|art. 6|art. 8"),
]


def test_search_quality():
    if not prawo.DB.exists():
        print("pominięto test trafności: najpierw `uv run prawo.py`")
        return
    top3 = missed = 0
    with prawo.closing(prawo.connect()) as db:
        for doc, question, refs in QUESTIONS:
            found = [(r["doc"], r["ref"]) for r in prawo.search(db, question)]
            rank = next((i for i, (d, ref) in enumerate(found, 1) if d == doc and ref in refs.split("|")), None)
            top3 += bool(rank and rank <= 3)
            missed += rank is None
            if not rank or rank > 3:
                print(f"  miejsce {rank or '>8'}: {question} (oczekiwane {refs}, jest {[r for _, r in found[:3]]})")
    n = len(QUESTIONS)
    print(f"trafność: {top3}/{n} w pierwszej trójce, {n - missed}/{n} w pierwszej ósemce")
    assert n - missed >= 0.8 * n


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
