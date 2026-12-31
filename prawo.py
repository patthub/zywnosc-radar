"""Baza prawa żywnościowego UE i Polski: pobieranie, parsowanie, wyszukiwanie.

Uruchom `uv run prawo.py`, żeby zaktualizować bazę, albo `uv run prawo.py Sejm GIS` dla wybranych źródeł.
"""
import csv
import gzip
import html
import http.client
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import certifi
import numpy as np

DB = Path(os.environ.get("ZYWNOSC_RADAR_DB") or Path(__file__).with_name("prawo.db"))
READY_DB = "https://github.com/patthub/zywnosc-radar/releases/latest/download/prawo.db.gz"
FILES = Path(__file__).with_name("wytyczne")

# --- Zakres: tu dopisuje się kolejne akty i źródła -------------------------

EU_ACTS = {
    "32002R0178": "ogólne prawo żywnościowe",
    "32011R1169": "rozporządzenie o informacjach o żywności (FIC)",
    "32004R0852": "higiena środków spożywczych",
    "32004R0853": "higiena żywności pochodzenia zwierzęcego",
    "32017R0625": "kontrole urzędowe",
    "32005R2073": "kryteria mikrobiologiczne",
    "32023R0915": "zanieczyszczenia w żywności",
    "32005R0396": "pozostałości pestycydów",
    "32017R2158": "akrylamid",
    "32008R1331": "jednolita procedura zezwoleń",
    "32008R1332": "enzymy spożywcze",
    "32008R1333": "dodatki do żywności",
    "32008R1334": "aromaty",
    "32006R1924": "oświadczenia żywieniowe i zdrowotne",
    "32012R0432": "wykaz oświadczeń zdrowotnych",
    "32006R1925": "wzbogacanie żywności",
    "32002L0046": "dyrektywa o suplementach diety",
    "32013R0609": "żywność dla określonych grup",
    "32014R0828": "żywność bezglutenowa",
    "32015R2283": "nowa żywność",
    "32017R2470": "unijny wykaz nowej żywności",
    "32003R1829": "żywność i pasze GMO",
    "32003R1830": "śledzenie i etykietowanie GMO",
    "32004R1935": "materiały do kontaktu z żywnością",
    "32006R2023": "GMP materiałów do kontaktu z żywnością",
    "32011R0010": "tworzywa sztuczne do kontaktu z żywnością",
    "32018R0775": "pochodzenie składnika podstawowego",
    "32013R1337": "pochodzenie mięsa",
    "32018R0848": "produkcja ekologiczna",
    "32024R1143": "oznaczenia geograficzne",
    "32013R1308": "wspólna organizacja rynków rolnych",
    "32019R0787": "napoje spirytusowe",
    "32001L0110": "dyrektywa miodowa",
    "32001L0112": "dyrektywa o sokach",
    "32001L0113": "dyrektywa o dżemach",
    "32000L0036": "dyrektywa o czekoladzie",
    "32009L0054": "dyrektywa o wodach mineralnych",
    "32019L0633": "dyrektywa o nieuczciwych praktykach handlowych",
}
PL_ACTS = {
    "DU/2006/1225": "ustawa o bezpieczeństwie żywności i żywienia",
    "DU/2001/44": "ustawa o jakości handlowej",
    "DU/2006/127": "ustawa o produktach pochodzenia zwierzęcego",
    "DU/1985/49": "ustawa o Państwowej Inspekcji Sanitarnej",
    "DU/2022/1370": "ustawa o rolnictwie ekologicznym",
    "DU/2023/588": "ustawa o oznaczeniach geograficznych",
    "DU/2019/1680": "ustawa o marnowaniu żywności",
    "DU/2021/2262": "ustawa o przewadze kontraktowej",
    "DU/2022/24": "ustawa o wyrobach winiarskich",
    "DU/2006/1539": "ustawa o napojach spirytusowych",
    "DU/2015/29": "rozporządzenie o znakowaniu środków spożywczych",
    "DU/2007/1425": "rozporządzenie o suplementach diety",
    "DU/2024/420": "rozporządzenie o wzbogacaniu żywności",
    "DU/2011/466": "rozporządzenie o wodach mineralnych",
    "DU/2026/197": "rozporządzenie o żywności w szkołach",
    "DU/2015/1703": "rozporządzenie o sprzedaży bezpośredniej",
}
FEEDS = {
    "Komisja Europejska": "https://food.ec.europa.eu/node/2/rss_en",
    "EFSA": "https://www.efsa.europa.eu/en/press/rss",
    "Opinie EFSA": "https://www.efsa.europa.eu/en/all/rss",
}
# Aktualności na gov.pl
NEWS = {
    "GIS": ["gis/ostrzezenia", "gis/wiadomosci"],
    "IJHARS": ["ijhars/wiadomosci"],
    "Ministerstwo Rolnictwa": ["rolnictwo/wiadomosci"],
}
NEWS_ALL = {"gis/ostrzezenia", "ijhars/wiadomosci"}  # tu wszystko jest o żywności, bez filtra tematu
# Działy z wyjaśnieniami urzędów na gov.pl, przeglądane razem z podstronami i załącznikami PDF
GUIDANCE_PL = {
    "Wyjaśnienia GIS": ["gis/zywnosc", "gis/normy-i-prawo3", "gis/wytyczne-i-zalecenia-gis"],
    "Wyjaśnienia IJHARS": ["ijhars/jakosc-handlowa", "ijhars/rolnictwo-ekologiczne"],
    "Wyjaśnienia MRiRW": ["rolnictwo/bezpieczenstwo-zywnosci"],
}
# Główny Inspektorat Weterynarii: strony z wyjaśnieniami i instrukcjami w PDF, dalej listy aktualności
GIW = "https://www.wetgiw.gov.pl/"
GIW_PAGES = ["publikacje/bezpieczenstwo-zywnosci-pochodzenia-zwierzecego", "nadzor-weterynaryjny/rzeznie-rolnicze",
             "handel-eksport-import/rolniczy-handel-detaliczny", "handel-eksport-import/sprzedaz-bezposrednia",
             "handel-eksport-import/dzialalnosc-marginalna-lokalna-i-ograniczona", "nadzor-weterynaryjny/uboj-na-wlasny-uzytek",
             "handel-eksport-import/informacja-o-lancuchu-zywnosciowym",
             "inspekcja-weterynaryjna/zasady-przeprowadzania-kontroli-urzedowych"]
GIW_NEWS = ["main/aktualnosci", "main/komunikaty"]
# Rejestry DG SANTE: ścieżka API i parametry
SANTE = "https://api.datalake.sante.service.ec.europa.eu/"
REGISTERS = {
    "RASFF": ("rasff/irasff-general-info-view", {"api-version": "v1.2"}),
    "oświadczenia zdrowotne": ("health-claims/health-claims-list-details", {"api-version": "v2.0"}),
    "nowa żywność": ("novel-food-catalog/novel-food-catalog-list", {"api-version": "v2.0"}),
}
# Artykuły naukowe z Europe PMC (streszczenia otwartych publikacji)
SCIENCE = {
    "Opinie EFSA (archiwum)": 'JOURNAL:"EFSA J"',
    "Artykuły naukowe": '(TITLE_ABS:"food law" OR TITLE_ABS:"food legislation" OR TITLE_ABS:"novel food regulation" '
                        'OR TITLE_ABS:"food supplement legislation" OR TITLE_ABS:"1169/2011" OR TITLE_ABS:"1924/2006" '
                        'OR TITLE_ABS:"2015/2283" OR TITLE_ABS:"178/2002") AND (TITLE_ABS:"European Union" OR TITLE_ABS:EU '
                        'OR TITLE_ABS:Poland) NOT JOURNAL:"EFSA J"',
}
PPR = "https://pressto.amu.edu.pl/index.php/ppr/"  # Przegląd Prawa Rolnego
# nabory EFSA, tabele statystyczne i listy adresowe
GUIDANCE_PL_SKIP = {"/web/gis/efsa3", "/web/ijhars/dane-o-rolnictwie-ekologicznym", "/web/ijhars/jednostki-certyfikujace"}
# Działy serwisu Komisji (DG SANTE), z których bierzemy strony i wytyczne w PDF
GUIDANCE_EU = re.compile(
    r"/food-safety/(?:labelling-and-nutrition|novel-food|food-improvement-agents|biological-safety/food-hygiene"
    r"|chemical-safety/(?:food-contact-materials|contaminants)|food-waste/frequently|genetically-modified-organisms/gmo-leg)"
    r"|/horizontal-topics/general-food-law")
GUIDANCE_EU_SKIP = re.compile(r"-old_en|discussion-paper|register|expert-group|public-consult|event|evaluation|revision|china")
GUIDANCE = re.compile(r"(?i)guid|q-?(?:and|n|&)?-?a[_-]|\bq-and|faq|question|wytyczn|pytania|pytań|zawiadomienie komisji")
COURT_PHRASES = ['"bezpieczeństwie żywności i żywienia"', '"jakości handlowej artykułów rolno-spożywczych"',
                 '"178/2002"', '"1169/2011"', '"1924/2006"', '"przewagi kontraktowej w obrocie"']
ARCHIVE_FROM = "2024-01-01"  # jak daleko wstecz przeglądać aktualności i akty zmieniające
DOCS_FROM = "2018-01-01"  # jak daleko wstecz brać projekty, sprawozdania i komunikaty UE
SEJM_TERM = 10  # ponytail: zmień po wyborach, API nie wskazuje wprost bieżącej kadencji w tych adresach
PL_TITLES = ["żywności", "środków spożywczych", "rolno-spożywczych", "suplementów diety", "pochodzenia zwierzęcego",
             "ekologicznej", "napojów", "mięsa", "mleka", "miodu", "jaj", "wód mineralnych"]

TOPIC = re.compile(
    r"(?i:żywnoś|żywieni|spożywcz|suplement\w* diety|napoj|mięs|mlecz|mlek|wędlin|miod|aromatów|akrylamid|zoonoz"
    r"|do spożycia przez ludzi|wód mineralnych|wody mineraln|sok\w+ owocow|czekolad|dżem|nabiał|oliw\w+ z oliwek|\bjaj\b"
    r"|genetycznie zmodyfikowan|pozostałości pestycyd|najwyższych dopuszczalnych poziomów"
    r"|ekologiczn\w+ produkc|produkcj\w+ ekologiczn|produkt\w+ ekologiczn|rolnictw\w+ ekologiczn|winiarsk|\bwin[ao]?\b"
    r"|pochodzenia zwierzęcego|jakości handlowej|przewag\w+ kontraktow"
    r"|\bfoods?\b|foodstuff|nutrition|dietary|beverage|\bmeat\b|\bmilk\b|\bhoney\b|genetically modified|maximum residue"
    r"|178/2002|1169/2011|1924/2006|2015/2283|1333/2008)"
)
# frazy, które wyglądają na temat, a nim nie są
NOISE = re.compile(r"(?i)\blek\w+, środk\w+ spożywcz\w+ specjalnego przeznaczenia żywieniowego"
                   r"|Food and Agriculture Organi[sz]ation|European Food Safety Authority|refundacj\w+ wywozow\w+[^.]*")


def on_topic(title, body=""):
    """Temat w tytule albo wyraźnie obecny w treści; pojedyncza wzmianka to za mało."""
    # ponytail: reguła na słowach; ocena modelem językowym, jeśli szum zacznie przeszkadzać
    return bool(TOPIC.search(NOISE.sub(" ", title))) or len(TOPIC.findall(NOISE.sub(" ", body))) >= 3


# --- Pobieranie ------------------------------------------------------------

CELLAR = "https://publications.europa.eu/"
SEJM = "https://api.sejm.gov.pl/"
# systemowy magazyn Pythona na macOS nie zna certyfikatu Certum, którego używa Sejm
TLS = ssl.create_default_context(cafile=certifi.where())


def get(url, timeout=60, **headers):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*", **headers})
    for last in (False, True):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=TLS) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if last or e.code not in (429, 503):
                raise
            wait = e.headers.get("Retry-After") or ""
            time.sleep(min(int(wait) if wait.isdigit() else 10, 60))  # serwer prosi o przerwę
        except (http.client.IncompleteRead, TimeoutError, ConnectionError):  # urwane albo zawieszone pobieranie
            if last:
                raise


def get_json(url):
    return json.loads(get(url))


def fetch_all(fetch, items):
    """Pobiera po 4 naraz i oddaje pary (element, wynik). Pojedyncze błędy pomija, następna aktualizacja spróbuje znowu."""
    def attempt(item):
        try:
            return fetch(item)
        except Exception as e:
            return e

    items, failed = list(items), 0
    with ThreadPoolExecutor(4) as pool:
        for item, result in zip(items, pool.map(attempt, items)):
            if isinstance(result, Exception):
                failed += 1
                print(f"pominięto {item}: {type(result).__name__}: {result}", file=sys.stderr)
            else:
                yield item, result
    if failed > 5 and failed == len(items):
        raise ValueError(f"nie udało się pobrać żadnego z {failed} dokumentów")


def sparql(query):
    prefix = (
        "PREFIX cdm: <http://publications.europa.eu/ontology/cdm#> "
        "PREFIX xsd: <http://www.w3.org/2001/XMLSchema#> "
        "PREFIX lang: <http://publications.europa.eu/resource/authority/language/> "
    )
    url = CELLAR + "webapi/rdf/sparql?" + urllib.parse.urlencode(
        {"query": prefix + query, "format": "application/sparql-results+json"}
    )
    for wait in (3, 15, 40, None):
        data = get(url, timeout=45)
        try:
            rows = json.loads(data)["results"]["bindings"]
            break
        except ValueError:  # przeciążony Cellar odpowiada czasem z kodem 200, ale bez wyniku
            if wait is None:
                raise ValueError(f"Cellar nie odpowiada na zapytania: {data[:80]!r}") from None
            time.sleep(wait)
    return [{k: v["value"] for k, v in row.items()} for row in rows]


def strip_tags(markup):
    markup = re.sub(r"(?s)<(script|style)\b.*?</\1>|</?em>", "", markup)
    markup = re.sub(r"</?(?:%s)\b[^>]*>" % "|".join(BLOCKS), "\n", markup)
    return clean(html.unescape(re.sub(r"<[^>]+>", " ", markup)))


def one_line(markup):
    return re.sub(r"\s+", " ", strip_tags(markup))


def pl_date(text):
    """'30.12.2026' -> '2026-12-30'"""
    d, m, y = text.strip().split(".")
    return f"{y}-{m}-{d}"


# --- Parsowanie ------------------------------------------------------------

BLOCKS = {"p", "div", "td", "tr", "table", "li", "br", "hr", "h1", "h2", "h3"}


def clean(text):
    text = re.sub(r"[\ud800-\udfff]", "", text)  # śmieci z uszkodzonych fontów w PDF, SQLite ich nie zapisze
    text = re.sub(r"▼\w+|►\w+|◄", "", text.replace("\xa0", " "))
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    # numer punktu stoi w osobnej komórce tabeli: doklej go do treści
    return re.sub(r"(?m)^(\(?\w{1,5}[.)]|[—–-])\n", r"\1 ", text)


def table_row(tr):
    """Komórki wiersza tabeli z danymi (np. limitów); [] dla tabel, które tylko układają punkty listy."""
    cells = [" ".join(el_text(c).split("\n")) for c in tr if isinstance(c.tag, str) and c.tag.rsplit("}", 1)[-1] in ("td", "th")]
    return cells if sum(map(bool, cells)) > 2 else []


def el_text(el):
    out = []

    def walk(e):
        tag = e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""
        if tag in ("script", "style"):
            return
        if tag == "tr" and len(row := table_row(e)) > 2:
            out.append("\n" + " | ".join(row) + "\n")
            return
        block = tag in BLOCKS
        out.append("\n" if block else "")
        out.append(re.sub(r"\s+", " ", e.text or ""))
        for child in e:
            walk(child)
            out.append(re.sub(r"\s+", " ", child.tail or ""))
        out.append("\n" if block else "")

    walk(el)
    return clean("".join(out))


def split_title(text):
    """(tytuł, treść) artykułu; starsze dyrektywy nie mają tytułów i zaczynają się od razu pierwszym ustępem."""
    title, _, body = text.partition("\n")
    if not body or re.match(r"\(?\w{1,3}[.)]\s", title) or title[-1:] in ".:;,":
        return "", text
    return title, body


def parse_eu(parts, kinds=("art", "anx", "rct")):
    """Zwraca [(oznaczenie, tytuł, tekst)] dla artykułów, załączników i motywów."""
    names = {"art": "art.", "anx": "załącznik", "rct": "motyw"}
    units, texts = [], []
    for data in parts:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:  # starszy HTML
            texts.append(strip_tags(data.decode("utf-8", "replace")))
            continue
        texts.append(el_text(root))
        for el in root.iter():
            m = re.fullmatch(r"(art|anx|rct)_(\w+)", el.get("id") or "")
            if not m or m[1] not in kinds:
                continue
            lines = el_text(el).split("\n")
            title, body = "", None
            number = m[2]
            if m[1] != "rct":
                head = lines.pop(0)  # "Artykuł 6" / "ZAŁĄCZNIK III"
                if m[1] == "anx" and (real := re.search(r" ([IVXLC]+[a-z]?)$", head)):
                    number = real[1]  # w części plików id są błędne (np. pięć razy anx_V)
                title, body = split_title("\n".join(lines))
            units.append((f"{names[m[1]]} {number}", title, "\n".join(lines) if body is None else body))
    if not any(ref.startswith("art.") for ref, _, _ in units):  # starszy format bez identyfikatorów
        units = [u for u in parse_eu_text("\n".join(texts)) if any(u[0].startswith(names[k]) for k in kinds)]
    return units


def parse_eu_text(text):
    """Dzieli akt UE po samych nagłówkach „Artykuł 5” i „ZAŁĄCZNIK II”."""
    heads, last, annexes = [], 0, set()
    for m in re.finditer(r"(?m)^(?:Artykuł (\d+)([a-z]*)|ZAŁ[ĄA]CZNIK(?: ([IVXLC]+[a-z]?|\d+))?)$", text):
        if m[1]:
            if not annexes and int(m[1]) >= last:  # w załącznikach bywają cytowane cudze artykuły
                last = int(m[1])
                heads.append((m, f"art. {m[1]}{m[2]}"))
        elif last and (number := m[3] or "1") not in annexes:
            annexes.add(number)
            heads.append((m, f"załącznik {number}"))
    units, n = [], 0
    preamble = text[:heads[0][0].start()] if heads else ""
    for m in re.finditer(r"(?ms)^\((\d+)\) (.*?)(?=^\(\d+\) |^PRZYJMUJ|^STANOWI|\Z)", preamble):
        if int(m[1]) == n + 1:
            n += 1
            units.append((f"motyw {n}", "", m[0].strip()))
    for (m, ref), end in zip(heads, [h[0].start() for h in heads[1:]] + [len(text)]):
        units.append((ref, *split_title(text[m.end():end].strip())))
    return units


def parse_pl(text, unified=False):
    """Dzieli tekst z Dziennika Ustaw na artykuły (albo paragrafy rozporządzenia). `unified`: tekst ujednolicony Kancelarii Sejmu."""
    text = re.sub(r"(?m)^\s*Dziennik Ustaw\s+–\s*\d+\s*–\s+Poz\. \d+\s*$", "", text)
    text = re.sub(r"(?m)^\s*©\s?Kancelaria Sejmu.*\n(?:\s*\d{4}-\d\d-\d\d\s*$)?", "", text)
    # tekst jednolity: sam akt jest załącznikiem do obwieszczenia
    text = re.split(r"(?m)^\s*Załącznik do obwieszczenia\b.*$", text, maxsplit=1)[-1]
    text = re.sub(r"-[ \t]*\n[ \t]*-(?=\w)", "-", text)  # „rolno-/-spożywczy” przeniesione do nowego wiersza
    text = clean(re.sub(r"(\w)-[ \t]*\n[ \t]*(?=[a-ząćęłńóśźż])", r"\1", text))
    for pattern, name in ((r"(?m)^Art\. (\d+)([a-z]*)(?:[–-](\d+)[a-z]*)?\.\)? ?", "art."),
                          (r"(?m)^§ (\d+)([a-z]*)(?:[–-](\d+)[a-z]*)?\. ?", "§")):
        # Ustawy zmieniające cytują cudze artykuły, więc przyjmujemy tylko kolejne numery.
        # W tekście ujednoliconym cytatów nie ma, za to brakuje uchylonych rozdziałów.
        found, last = [], 0
        for m in re.finditer(pattern, text):
            n = int(m[1])
            if n == last + 1 or (n == last and m[2]) or (unified and n > last):
                found.append(m)
                last = int(m[3] or n)
        if found:
            ends = [m.start() for m in found[1:]] + [len(text)]
            units = [(f"{name} {m[1]}{m[2]}", "", text[m.end():e].strip()) for m, e in zip(found, ends)]
            ref, title, last = units[-1]
            body, sep, annex = last.partition("\nZałącznik")
            if len(annex) > 500:  # załączniki rozporządzeń: listy substancji, limity, wzory
                units[-1] = (ref, title, body)
                units += [(r, "załącznik", t) for r, _, t in chunks(sep.strip() + annex)]
            return units
    return chunks(text)


def eu_units(parts):
    """Jednostki dokumentu UE z jednego lub kilku plików (akt i załączniki), bez gubienia treści spoza artykułów."""
    texts, units = [], []
    for data in parts:
        try:
            texts.append(el_text(ET.fromstring(data)))
        except ET.ParseError:  # starszy HTML
            texts.append(strip_tags(data.decode("utf-8", "replace")))
        else:
            units = parse_eu([data]) if len(parts) == 1 else []
    if not units and len(parts) == 1:
        units = parse_eu_text(texts[0])
    text = re.sub(r"(?m)^\S+\.(?:docx|xml)\n", "", "\n".join(texts))  # nazwy plików źródłowych
    if sum(len(t) for _, _, t in units) < 0.6 * len(text):
        return chunks(text)
    seen = {line for _, title, t in units for line in (title, *t.split("\n"))}
    rest = "\n".join(l for l in text.split("\n") if l not in seen and not re.match(r"\(\s?\*?\d+\s?\) ", l))  # bez przypisów
    if len(rest) > 1500:
        units += [(ref, "pozostała treść, m.in. załączniki i tabele", t) for ref, _, t in chunks(rest)]
    return units


def chunks(text, size=2500):
    """Dokument bez artykułów (wytyczne, komunikaty): kawałki po całych akapitach."""
    parts, current = [], ""
    for line in text.split("\n"):
        if current and len(current) + len(line) > size:
            parts.append(current)
            current = ""
        current += line + "\n"
    if current.strip():
        parts.append(current)
    return [(f"część {i}", "", p.strip()) for i, p in enumerate(parts, 1)]


def pdf_text(data, body_font=0):
    """Tekst PDF; `body_font` odcina mniejszy druk (przypisy w tekstach ujednoliconych ustaw)."""
    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # ostrzega o każdym nietypowym foncie

    if not body_font:
        return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)
    out = []

    def visit(text, cm, tm, font, size):
        if not text.strip() or abs(size * tm[3] * cm[3]) >= body_font:
            out.append(text)

    for page in PdfReader(io.BytesIO(data)).pages:
        page.extract_text(visitor_text=visit)
        out.append("\n")
    return "".join(out)


def page_text(markup, end="</main>"):
    """Treść strony od nagłówka h1 do znacznika `end`."""
    return strip_tags(markup[markup.index("<h1"):].split(end, 1)[0])


def celex_status(celex, title=""):
    """prawo / projekt / wytyczne i komunikaty / orzecznictwo, na podstawie numeru CELEX."""
    if re.match(r"3\d{4}[RLD]", celex):  # rozporządzenia, dyrektywy, decyzje
        return "prawo UE"
    if celex[0] == "6":
        return "orzecznictwo UE"
    if re.match(r"5\d{4}(PC|AG|AP|XG)", celex):
        return "projekt UE"
    if "XC" in celex and GUIDANCE.search(title):
        return "wytyczne UE"
    return "dokument UE"  # zalecenia, komunikaty, sprawozdania, opinie: nie są prawem


# --- Baza ------------------------------------------------------------------

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS docs(
  id TEXT PRIMARY KEY, source TEXT, status TEXT, name TEXT, title TEXT, url TEXT,
  date TEXT, state TEXT, notes TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS units(
  id INTEGER PRIMARY KEY, doc TEXT, version TEXT, current INTEGER,
  ref TEXT, title TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS units_doc ON units(doc, current, ref);
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, unit INTEGER, head TEXT, text TEXT, vec BLOB);
CREATE INDEX IF NOT EXISTS chunks_unit ON chunks(unit);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(head, body);
CREATE VIRTUAL TABLE IF NOT EXISTS registry USING fts5(
  register UNINDEXED, id UNINDEXED, day UNINDEXED, url UNINDEXED, title, body);
CREATE TABLE IF NOT EXISTS events(day TEXT, doc TEXT, what TEXT);
CREATE TABLE IF NOT EXISTS skipped(url TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS runs(source TEXT PRIMARY KEY, last_ok TEXT, error TEXT);
"""


def connect(path=None):
    db = sqlite3.connect(path or DB, timeout=120)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def download_ready():
    """Pobiera gotową bazę z Releases. Plik pojawia się dopiero w całości; istniejącej bazy nie rusza."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    tmp = DB.with_name(f"{DB.name}.{os.getpid()}.tmp")
    try:
        with urllib.request.urlopen(READY_DB, timeout=120, context=TLS) as r, gzip.open(r) as data, tmp.open("wb") as out:
            shutil.copyfileobj(data, out, 1 << 20)
        if not DB.exists():  # drugi proces mógł skończyć wcześniej
            os.replace(tmp, DB)
    finally:
        tmp.unlink(missing_ok=True)


def today():
    return date.today().isoformat()


def save_doc(db, baseline, id, source, status, title, url, day, state="", name="", notes="", summary=""):
    """Zapisuje dokument. Nowy dokument i zmiana stanu trafiają do `events`."""
    old = db.execute("SELECT state FROM docs WHERE id=?", (id,)).fetchone()
    db.execute(
        "INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
        "status=excluded.status, name=excluded.name, title=excluded.title, url=excluded.url, date=excluded.date, "
        "state=excluded.state, notes=excluded.notes, summary=excluded.summary",
        (id, source, status, name, title, url, day, state, notes, summary),
    )
    if old is None:
        # przy pierwszym pobraniu źródła i przy starych dokumentach "nowość" ma datę dokumentu, nie dzisiejszą
        old_news = day and day < (date.today() - timedelta(days=60)).isoformat()
        db.execute("INSERT INTO events VALUES(?,?,?)", (day if baseline or old_news else today(), id, "nowy dokument"))
    elif old["state"] != state:
        db.execute("INSERT INTO events VALUES(?,?,?)", (today(), id, f"zmiana: {old['state'] or '—'} → {state or '—'}"))


def save_units(db, doc, version, units):
    """Zapisuje treść; poprzednia wersja zostaje w bazie jako archiwalna."""
    old = {r["ref"]: r["text"] for r in db.execute("SELECT ref, text FROM units WHERE doc=? AND current=1", (doc,))}
    new = {ref: text for ref, _, text in units}
    if old == new:
        db.execute("UPDATE units SET version=? WHERE doc=? AND current=1", (version, doc))
        return
    if list(old) == ["opis"]:
        old = {}  # opis zastępujemy pełnym tekstem, to nie jest zmiana treści
    # ucięty tekst: ubyła ponad połowa artykułów albo, w dokumencie bez artykułów, treści
    # (nowelizacja potrafi uchylić cały rozdział: z rozp. 2019/787 zniknęła naraz jedna trzecia artykułów)
    articles = lambda units: sum(not ref.startswith(("motyw", "część")) for ref in units)
    size = lambda units: sum(map(len, units.values()))
    if not new or articles(new) < 0.5 * articles(old) or not articles(old) and size(new) < 0.5 * size(old):
        raise ValueError(f"{doc}: nowy tekst jest podejrzanie krótki ({len(new)} jednostek zamiast {len(old)}), zostawiam starą wersję")
    stale = "SELECT c.id FROM chunks c JOIN units u ON u.id=c.unit WHERE u.doc=?"
    db.execute(f"DELETE FROM fts WHERE rowid IN ({stale})", (doc,))
    db.execute(f"DELETE FROM chunks WHERE id IN ({stale})", (doc,))
    db.execute("UPDATE units SET current=0 WHERE doc=?", (doc,))
    d = db.execute("SELECT name, title, source, status FROM docs WHERE id=?", (doc,)).fetchone()
    # Sprawozdania, projekty i ogólne wytyczne UE mają setki stron, więc przeszukujemy tylko ich fragmenty o żywności.
    # Całość jest w `units` i czyta ją `pobierz_artykul`.
    only_topic = d["source"] == "EUR-Lex" and (d["status"] in ("dokument UE", "projekt UE")
                                               or d["status"] == "wytyczne UE" and not TOPIC.search(d["title"]))
    name = d["name"] or d["title"][:200]
    for n, (ref, title, text) in enumerate(units):
        rowid = db.execute(
            "INSERT INTO units(doc, version, current, ref, title, text) VALUES(?,?,1,?,?,?)",
            (doc, version, ref, title, text),
        ).lastrowid
        # indeksujemy fragmenty, bo ranking bm25 zaniża długie artykuły (np. definicje)
        for i, (_, _, part) in enumerate(chunks(text, 900)):
            if only_topic and (n or i) and not TOPIC.search(part):
                continue
            head = f"{name}, {ref} {title}".strip()
            chunk = db.execute("INSERT INTO chunks(unit, head, text) VALUES(?,?,?)", (rowid, head, part)).lastrowid
            db.execute("INSERT INTO fts(rowid, head, body) VALUES(?,?,?)", (chunk, fold(f"{name} {title}"), fold(part)))
    if old:
        changed = [r for r in new if old.get(r) != new[r]] + [r + " (usunięty)" for r in old if r not in new]
        db.execute("INSERT INTO events VALUES(?,?,?)", (today(), doc, "zmiana treści: " + ", ".join(changed)))


def try_save_units(db, doc, version, units):
    """Jak `save_units`, ale podejrzany tekst jednego z wielu dokumentów nie zatrzymuje całego źródła."""
    try:
        save_units(db, doc, version, units)
    except ValueError as e:
        print(f"pominięto {e}", file=sys.stderr)


def has_text(db, doc):
    return db.execute("SELECT 1 FROM units WHERE doc=? AND current=1 AND ref!='opis'", (doc,)).fetchone() is not None


def is_skipped(db, url):
    """Strona już sprawdzona i nie na temat."""
    return db.execute("SELECT 1 FROM skipped WHERE url=?", (url,)).fetchone() is not None


# --- Źródła ----------------------------------------------------------------


def consolidated(celexes):
    """{celex: [daty wersji skonsolidowanych, już obowiązujących, od najnowszej]}"""
    out = {}
    # Serwery Cellar bywają niezsynchronizowane i to samo zapytanie raz pomija najnowszą wersję: sumujemy trzy odpowiedzi.
    for i in [i for i in range(0, len(celexes), 50) for _ in range(3)]:
        values = " ".join(f'"{c}"^^xsd:string' for c in celexes[i:i + 50])
        time.sleep(0.5)
        for r in sparql(f"SELECT DISTINCT ?a ?c WHERE {{ VALUES ?a {{ {values} }} ?x cdm:resource_legal_id_celex ?a . "
                        "?w cdm:act_consolidated_consolidates_resource_legal ?x ; cdm:resource_legal_id_celex ?c }"):
            prefix = "0" + r["a"][1:] + "-"
            # wersja skonsolidowana może mieć datę przyszłą
            if r["c"].startswith(prefix) and r["c"][len(prefix):] <= today().replace("-", ""):
                out.setdefault(r["a"], set()).add(r["c"][len(prefix):])
    return {a: sorted(dates, reverse=True) for a, dates in out.items()}


def iso(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def is_date(version):
    return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", version or ""))


def current_version(db, doc):
    row = db.execute("SELECT version FROM units WHERE doc=? AND current=1 AND ref!='opis' LIMIT 1", (doc,)).fetchone()
    return row and row["version"]


def eur_lex_url(db, celex):
    """Link do tej wersji tekstu, która jest w bazie."""
    version = current_version(db, celex) or ""
    if is_date(version):
        celex = f"0{celex[1:]}-{version.replace('-', '')}"
    return f"https://eur-lex.europa.eu/legal-content/PL/TXT/?uri=CELEX:{celex}"


def sync_eu_act(db, celex, name, dates, baseline):
    base = f'?a cdm:resource_legal_id_celex "{celex}"^^xsd:string . '
    meta = sparql(
        f"SELECT ?t ?d WHERE {{ {base} ?a cdm:work_date_document ?d . ?e cdm:expression_belongs_to_work ?a ; "
        "cdm:expression_uses_language lang:POL ; cdm:expression_title ?t }"
    )[0]
    stored = current_version(db, celex)
    # nie każda konsolidacja ma tekst w HTML
    files = eu_files([celex] + [f"0{celex[1:]}-{d}" for d in dates])
    download = lambda source: [get(url, timeout=120) for url in files[source][1]]
    units, version, source_celex = None, "tekst pierwotny", celex
    if newest := next((d for d in dates if files.get(f"0{celex[1:]}-{d}", ("",))[0] == "pol"), None):
        source_celex, version = f"0{celex[1:]}-{newest}", iso(newest)
    if is_date(stored) and (not newest or version < stored):  # niepełna odpowiedź Cellar: nie cofamy wersji
        source_celex, version = f"0{celex[1:]}-{stored.replace('-', '')}", stored
    if version != stored:
        units = parse_eu(download(source_celex), ("art", "anx") if newest else ("art", "anx", "rct"))
        if newest and files.get(celex, ("",))[0] == "pol":  # konsolidacje pomijają motywy
            units += parse_eu(download(celex), ("rct",))
    amended = sparql(
        f"SELECT DISTINCT ?c ?d WHERE {{ {base} ?w cdm:resource_legal_amends_resource_legal ?a ; "
        "cdm:resource_legal_id_celex ?c ; cdm:work_date_document ?d }"
    )
    amended = sorted((r for r in amended if r["c"][0] == "3"), key=lambda r: r["d"], reverse=True)
    notes = "Motywy pochodzą z tekstu pierwotnego, więc nie uwzględniają nowelizacji."
    if amended:
        notes += " Ostatnie akty zmieniające: " + ", ".join(f"{r['c']} ({r['d']})" for r in amended[:10]) + "."
    late = [r["c"] for r in amended if version == "tekst pierwotny" or r["d"] > version]
    if late:
        notes += " UWAGA: tekst w bazie nie uwzględnia zmian: " + ", ".join(late[:20]) + "."
    save_doc(db, baseline, celex, "EUR-Lex", "prawo UE", meta["t"],
             f"https://eur-lex.europa.eu/legal-content/PL/TXT/?uri=CELEX:{source_celex}",
             meta["d"], version, name, notes)
    if units:
        save_units(db, celex, version, units)


AMENDING = re.compile(r"(?i)^.{0,160}?\d{4} ?r\.?,?\s+(?:zmieniając|w sprawie (?:zmiany|sprostowania)|uchylając|prostując)")


# akty jednostkowe i rynkowe, sprawozdania z delegacji i spory o znaki towarowe: nie regulują żywności
EU_NOISE = re.compile(
    r"(?i)specyfikacji(?! nowej)|jednolitego dokumentu|objęci\w+ ochroną|wpis\w+ (?:do rejestru )?nazw|rejestru chronionych|przyznając\w* ochronę|minimaln\w+ cen\w+ sprzedaży"
    r"|kontyngent|wstępnych przydziałów|Międzynarodowej (?:Rady|Organizacji) ds\.|upoważnieni\w+ do podjęcia negocjacji|przetarg"
    r"|uprawnień (?:do przyj|przekazan|powierzon)|Intellectual Property Office|Własności Intelektualnej|określenia tradycyjnego"
    r"|przywozow|współczynnik|przechowywani\w+")


def wanted(celex, title, day, in_force):
    """Które z tysięcy dokumentów UE powiązanych z aktami bazowymi są o żywności: 'tekst', 'tytuł' albo None."""
    kind = celex[5:7] if celex[0] in "56" else celex[5]
    topical = on_topic(title) and not EU_NOISE.search(title)
    if celex[0] == "3" and kind in "RLDH" and topical and in_force != "0":
        # akty czysto zmieniające są już w tekstach skonsolidowanych: zostaje tytuł i link do nowszych
        return "tekst" if not AMENDING.search(title) else "tytuł" if day >= ARCHIVE_FROM else None
    if celex[0] == "6" and kind in ("CJ", "TJ", "CC") and topical:
        return "tekst"
    if kind == "XC" and GUIDANCE.search(title) and not re.search(r"(?i)publikacja (?:wniosku|informacji)", title):
        return "tekst"
    if kind in ("PC", "DC") and topical and day >= DOCS_FROM:
        return "tekst"
    return None


def related(celex):
    """Dokumenty, które cytują akt albo mają go za podstawę prawną."""
    out = {}
    for relation in ("work_cites_work", "resource_legal_based_on_resource_legal"):
        for r in sparql(
            f'SELECT DISTINCT ?c ?d ?f ?pl ?en WHERE {{ ?a cdm:resource_legal_id_celex "{celex}"^^xsd:string . '
            f"?w cdm:{relation} ?a ; cdm:resource_legal_id_celex ?c ; cdm:work_date_document ?d . "
            "OPTIONAL { ?w cdm:resource_legal_in-force ?f } "
            "OPTIONAL { ?e cdm:expression_belongs_to_work ?w ; cdm:expression_uses_language lang:POL ; cdm:expression_title ?pl } "
            "OPTIONAL { ?g cdm:expression_belongs_to_work ?w ; cdm:expression_uses_language lang:ENG ; cdm:expression_title ?en } }"
        ):
            for language in {"pl", "en"} & r.keys():
                r[language] = re.sub(r"[\s#]+", " ", r[language]).strip()  # twarde spacje mylą filtry
            out[r["c"]] = r
    return out


def sync_eur_lex(db, baseline):
    dates = consolidated(list(EU_ACTS))
    problems = []
    for celex, name in EU_ACTS.items():
        try:
            sync_eu_act(db, celex, name, dates.get(celex, []), baseline)
        except (ValueError, IndexError, OSError) as e:  # kłopot z jednym aktem nie zatrzymuje reszty
            problems.append(f"{name}: {type(e).__name__}: {e}")
        db.commit()
    docs = {}
    for celex, rows in fetch_all(lambda c: related(c), EU_ACTS):
        for c, r in rows.items():
            docs.setdefault(c, {**r, "acts": set()})["acts"].add(EU_ACTS[celex])
    if not docs:
        raise ValueError("brak dokumentów powiązanych z aktami: zapytanie przestało działać")
    texts = []
    for celex, r in docs.items():
        title = r.get("pl") or r.get("en") or ""
        known = db.execute("SELECT 1 FROM docs WHERE id=?", (celex,)).fetchone()
        repealed = celex[0] == "3" and r.get("f") == "0"
        want = wanted(celex, title, r["d"], r.get("f"))
        if celex in EU_ACTS or not (want or known and repealed):
            continue
        status = "dokument UE" if repealed else celex_status(celex, title)
        state = "akt uchylony lub wygasły" if repealed else "akt zmieniający" if want == "tytuł" else ""
        save_doc(db, baseline, celex, "EUR-Lex", status, title, eur_lex_url(db, celex), r["d"], state,
                 notes="Powiązane akty: " + ", ".join(sorted(r["acts"])) + ".")
        if want == "tekst":
            texts.append(celex)
    db.commit()
    dates = consolidated([c for c in texts if c[0] == "3"])
    # {adres w Cellar: dokument}: najnowsza konsolidacja, a gdy jej nie ma, tekst pierwotny
    todo = {}
    for c in texts:
        newest = dates.get(c, [None])[0]
        have = current_version(db, c)
        if newest and not (is_date(have) and have >= iso(newest)):
            todo[f"0{c[1:]}-{newest}"] = c
        if not have:
            todo[c] = c
    files = eu_files(list(todo))  # dokumentów bez pliku tekstowego tu nie ma: zostaje tytuł i link
    best = {todo[source]: source for source in sorted(files, reverse=True)}  # konsolidacja (0…) wygrywa z oryginałem
    for source, parts in fetch_all(lambda s: [get(url, timeout=120) for url in files[s][1]], best.values()):
        celex, language = todo[source], files[source][0]
        version = iso(source[-8:]) if source[0] == "0" else f"tekst pierwotny ({language})"
        try_save_units(db, celex, version, eu_units(parts))
        db.execute("UPDATE docs SET url=? WHERE id=?", (eur_lex_url(db, celex), celex))
        db.commit()
    if problems:
        raise ValueError("; ".join(problems))


def eu_files(celexes):
    """{celex: (język, [adresy części])}, po polsku, a gdy nie ma, po angielsku."""
    found = {}
    for i in range(0, len(celexes), 30):
        values = " ".join(f'"{c}"^^xsd:string' for c in celexes[i:i + 30])
        for r in sparql(
            f"SELECT DISTINCT ?c ?l ?t ?i WHERE {{ VALUES ?c {{ {values} }} ?w cdm:resource_legal_id_celex ?c . "
            "?e cdm:expression_belongs_to_work ?w ; cdm:expression_uses_language ?l . "
            "?m cdm:manifestation_manifests_expression ?e ; cdm:manifestation_type ?t . ?i cdm:item_belongs_to_manifestation ?m . "
            "FILTER(?l IN (lang:POL, lang:ENG) && str(?t) IN ('xhtml', 'html')) }"
        ):
            rank = (r["l"][-3:] != "POL", r["t"] != "xhtml")
            found.setdefault(r["c"], {}).setdefault(rank, set()).add(r["i"])
    out = {}
    for celex, options in found.items():
        best = min(options)
        out[celex] = ("eng" if best[0] else "pol", sorted(options[best], key=lambda u: (len(u), u)))
    return out


def eli_key(eli):
    """'DU/2026/371' -> (2026, 371)"""
    return tuple(int(x) for x in eli.split("/")[-2:])


def fetch_pl_act(eli, versions):
    """(metadane, wersja, tekst). Tekst None, gdy w bazie jest już ta wersja albo akt nie obowiązuje."""
    act = get_json(SEJM + "eli/acts/" + eli)
    refs = act.get("references", {})
    unified = next((t for t in act.get("texts") or [] if t["type"] == "U"), None)
    restated = max((r["id"] for r in refs.get("Inf. o tekście jednolitym", [])), key=eli_key, default=None)
    if unified:
        version, path = f"tekst ujednolicony, stan {(act.get('changeDate') or '')[:10]}", f"{eli}/text/U/{unified['fileName']}"
    elif restated:  # rozporządzenia nie mają tekstu ujednoliconego, tylko obwieszczenia z tekstem jednolitym
        version, path = f"tekst jednolity {restated}", f"{restated}/text.pdf"
    else:
        version, path = "tekst ogłoszony", f"{eli}/text.pdf"
    act["changes"] = sorted((r["id"] for r in refs.get("Akty zmieniające", [])), key=eli_key)
    act["missing"] = [] if unified else [c for c in act["changes"] if not restated or eli_key(c) > eli_key(restated)]
    if act.get("inForce") == "NOT_IN_FORCE" or not (act.get("textPDF") or unified) or versions.get(eli) == version:
        return act, version, None
    data = get(SEJM + "eli/acts/" + path, timeout=120)
    return act, version, parse_pl(pdf_text(data, 11 if unified else 0), bool(unified))


def save_pl_act(db, eli, act, version, units, baseline):
    in_force = act.get("inForce") != "NOT_IN_FORCE"
    if not in_force and not db.execute("SELECT 1 FROM docs WHERE id=?", (eli,)).fetchone():
        return
    notes = [f"Wejście w życie: {act['entryIntoForce']}." if act.get("entryIntoForce") else "", act.get("comments") or ""]
    if act["changes"]:
        notes.append("Ostatnie akty zmieniające: " + ", ".join(act["changes"][-10:]) + ".")
    if act["missing"]:
        notes.append("UWAGA: tekst w bazie nie uwzględnia zmian: " + ", ".join(act["missing"]) + ".")
    status = "prawo PL" if in_force and act["type"] in ("Ustawa", "Rozporządzenie") else "dokument PL"
    save_doc(db, baseline, eli, "Sejm", status, act["title"],
             f"https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id={act['address']}",
             act.get("promulgation") or act.get("announcementDate") or "", act.get("status", ""),
             PL_ACTS.get(eli, ""), " ".join(n for n in notes if n))
    if units:
        (save_units if eli in PL_ACTS else try_save_units)(db, eli, version, units)


def sync_sejm(db, baseline):
    """Ustawy bazowe, ich rozporządzenia wykonawcze i inne obowiązujące akty o żywności."""
    versions = dict(db.execute("SELECT doc, version FROM units WHERE current=1 AND ref!='opis' AND doc LIKE 'DU/%' GROUP BY doc").fetchall())
    todo = set()
    missing = set()
    for eli, (act, version, units) in fetch_all(lambda e: fetch_pl_act(e, versions), PL_ACTS):
        save_pl_act(db, eli, act, version, units, baseline)
        missing |= set(act["missing"])
        for r in act["references"].get("Akty wykonawcze", []):
            todo.add(r["id"])
    if not todo:
        raise ValueError("API Sejmu nie zwróciło aktów wykonawczych")
    for phrase in PL_TITLES:
        q = urllib.parse.urlencode({"title": phrase, "limit": 1000, "inForce": "true"})
        todo |= {i["ELI"] for i in get_json(SEJM + "eli/acts/search?" + q)["items"]
                 if i["type"] in ("Ustawa", "Rozporządzenie") and i.get("inForce") == "IN_FORCE" and on_topic(i["title"])}
    # akty już zapisane sprawdzamy dalej, żeby zauważyć uchylenie
    todo |= {r["id"] for r in db.execute("SELECT id FROM docs WHERE source='Sejm' AND id LIKE 'DU/%'")}
    db.commit()
    acts = dict(fetch_all(lambda e: fetch_pl_act(e, versions), sorted(todo - set(PL_ACTS))))
    # Inspekcja Sanitarna i inne ustawy mają też rozporządzenia nie o żywności
    relevant = lambda title: on_topic(title) or re.search(r"(?i)inspekcj\w+ (?:sanitarn|jakości handl)|sanitarno-epid", title)
    acts = {e: a for e, a in acts.items() if relevant(a[0]["title"])}
    # nowelizacje są już w tekstach jednolitych: zostają świeże i te, których tekst aktu bazowego nie uwzględnia
    missing |= {m for a in acts.values() if a[0].get("inForce") != "NOT_IN_FORCE" for m in a[0]["missing"]}
    acts.update(fetch_all(lambda e: fetch_pl_act(e, versions), sorted(missing - set(acts) - set(PL_ACTS))))
    for eli, (act, version, units) in acts.items():
        if not relevant(act["title"]):
            continue
        amending = re.search(r"(?i)\br\. (?:zmieniając|uchylając|o zmianie ustaw)", act["title"])
        old = amending and eli.split("/")[1] < ARCHIVE_FROM[:4]
        spent = act.get("status") in ("akt jednorazowy", "bez statusu", "akt objęty tekstem jednolitym")
        if (old or spent) and eli not in missing and eli not in versions:
            continue
        save_pl_act(db, eli, act, version, units, baseline)
    db.commit()


def sync_bills(db, baseline):
    processes, size = [], 5000  # 5000 to maksimum tego API
    while page := get_json(SEJM + f"sejm/term{SEJM_TERM}/processes?limit={size}&offset={len(processes)}"):
        processes += page
        if len(page) < size:
            break
    if not processes:
        raise ValueError("pusta lista procesów legislacyjnych")
    for p in processes:
        if not on_topic(p.get("title", ""), p.get("description") or ""):
            continue
        full = get_json(SEJM + f"sejm/term{SEJM_TERM}/processes/{p['number']}")
        stages = [s for s in full.get("stages", []) if s.get("stageName")]
        state = stages[-1]["stageName"] if stages else ""
        if full.get("ELI"):
            state += f" ({full['ELI']})"
        id = f"druk {SEJM_TERM}/{p['number']}"
        save_doc(db, baseline, id, "Sejm", "projekt PL", p["title"],
                 f"https://www.sejm.gov.pl/Sejm{SEJM_TERM}.nsf/PrzebiegProc.xsp?nr={p['number']}",
                 (full.get("processStartDate") or "")[:10], state, summary=p.get("description") or "")
        sync_print(db, id, p["number"])
        db.commit()


def sync_print(db, id, number):
    """Druk sejmowy z uzasadnieniem oraz opinie do niego; pobiera ponownie, gdy przybędzie załączników."""
    base = SEJM + f"sejm/term{SEJM_TERM}/prints/"
    info = get_json(base + number)
    files = {f"{number}/{f}": "druk" for f in info.get("attachments", []) if f.endswith(".pdf")}
    for extra in info.get("additionalPrints", []):
        files.update({f"{extra['number']}/{f}": extra["title"] for f in extra.get("attachments", []) if f.endswith(".pdf")})
    version = lambda n: f"druk i załączniki ({n}/{len(files)})"  # niepełny zestaw pobierzemy znowu
    if db.execute("SELECT 1 FROM units WHERE doc=? AND current=1 AND version=?", (id, version(len(files)))).fetchone():
        return
    units, fetched = [], 0
    for path, data in fetch_all(lambda f: get(base + f, timeout=120), files):
        fetched += 1
        text = clean(pdf_text(data))
        if len(text) < 200:
            print(f"pominięto {path}: PDF nie ma warstwy tekstowej", file=sys.stderr)
            continue
        units += [(f"część {len(units) + i}", files[path], t) for i, (_, _, t) in enumerate(chunks(text), 1)]
    if units:
        save_units(db, id, version(fetched), units)


def sync_feed(db, source, url, baseline):
    items = list(ET.fromstring(get(url)).iter("item"))
    if not items:
        raise ValueError("kanał RSS jest pusty")
    for item in items:
        link = (item.findtext("link") or "").strip()
        title = html.unescape((item.findtext("title") or "").strip())
        summary = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))).strip()
        if not link or not on_topic(title, summary):
            continue
        try:
            day = parsedate_to_datetime(item.findtext("pubDate")).date().isoformat()
        except (TypeError, ValueError):
            day = today()
        opinion = "onlinelibrary.wiley.com" in link
        save_doc(db, baseline, link, "EFSA" if source == "Opinie EFSA" else source, "nauka" if opinion else "komunikat",
                 title, link, day, summary=summary[:3000],
                 notes="Opinia naukowa: baza ma streszczenie, pełny tekst pod linkiem." if opinion else "")
        # EFSA Journal i centrum prasowe Komisji nie oddają treści automatom: zostaje streszczenie
        if re.match(r"https://(?:www\.efsa|food\.ec)\.europa\.eu/", link) and not has_text(db, link):
            for _, markup in fetch_all(lambda u: get(u).decode(), [link]):
                save_units(db, link, "komunikat", chunks(page_text(markup)))


def sync_guidance_eu(db, baseline):
    """Strony DG SANTE o prawie żywnościowym i wytyczne w PDF, do których prowadzą."""
    root = "https://food.ec.europa.eu"
    pages = [u for u in re.findall(rf"<loc>{root}(/.*?_en)</loc>", get(root + "/sitemap.xml").decode())
             if GUIDANCE_EU.match(u) and not GUIDANCE_EU_SKIP.search(u)]
    if not pages:
        raise ValueError("mapa strony Komisji nie zawiera działów o żywności")
    failed = 0
    for url in (root + p for p in pages):
        if has_text(db, url) or is_skipped(db, url):
            continue
        time.sleep(3)  # serwis odrzuca szybsze pobieranie (429)
        try:
            markup = get(url).decode()
            text = page_text(markup)
            main = markup[markup.index("<h1"):].split("</main>", 1)[0]
        except (urllib.error.HTTPError, ValueError) as e:
            failed += 1
            print(f"pominięto {url}: {e}", file=sys.stderr)
            continue
        title = strip_tags(main.split("</h1>")[0]).replace("\n", " ")
        links = {}  # ten sam plik bywa w 20 językach: bierzemy polski, a gdy go nie ma, angielski
        for path, file_id, language, label in re.findall(r'(?s)href="(/document/download/([\w-]+?)_(\w\w)\?[^"]+)"[^>]*>(.*?)</a>', main):
            if language == "pl" or language == "en" and file_id not in links:
                links[file_id] = path, label
        waiting = 0
        for path, label in links.values():
            pdf, file = root + html.unescape(path), path.split("filename=")[-1]
            if not GUIDANCE.search(file + " " + strip_tags(label)) or has_text(db, pdf) or is_skipped(db, pdf):
                continue
            time.sleep(3)
            waiting += 1
            for _, data in fetch_all(lambda u: get(u, timeout=120), [pdf]):
                waiting -= 1
                body = clean(pdf_text(data)) if data[:4] == b"%PDF" else ""
                if len(body) < 500:
                    db.execute("INSERT OR IGNORE INTO skipped VALUES(?)", (pdf,))
                    continue
                year = re.search(r"(?:19|20)\d\d", file)
                save_doc(db, baseline, pdf, "Komisja Europejska", "wytyczne UE",
                         f"{title}: {strip_tags(label) or file} ({file})".replace("\n", " "), pdf,
                         f"{year[0]}-01-01" if year and year[0] <= today()[:4] else "", notes=f"Plik ze strony {url}")
                save_units(db, pdf, "pełny tekst PDF", chunks(body))
                db.commit()  # nie blokujemy bazy na czas kolejnych pobrań
        if waiting:  # nie udało się pobrać PDF: stronę odwiedzimy znowu przy następnej aktualizacji
            pass
        elif len(text) < 400:
            db.execute("INSERT OR IGNORE INTO skipped VALUES(?)", (url,))
        else:
            save_doc(db, baseline, url, "Komisja Europejska", "wytyczne UE" if GUIDANCE.search(url) else "dokument UE", title, url, "")
            save_units(db, url, "treść strony", chunks(text))
        db.commit()  # limit zapytań w połowie listy nie cofnie zapisanych stron
    if failed > len(pages) / 2:
        raise ValueError(f"nie udało się pobrać {failed} z {len(pages)} stron")


def govpl_article(markup):
    """Właściwa treść strony gov.pl, bez menu."""
    main = markup[markup.index("<main"):].split("</main>", 1)[0]
    return main[main.index("<article"):].split("</article>", 1)[0]


def sync_guidance_pl(db, source, hubs, baseline):
    """Wyjaśnienia urzędu na gov.pl: przechodzi po podstronach działu, zapisuje treść i załączniki PDF."""
    root = "https://www.gov.pl"
    level, found = [f"/web/{hub}" for hub in hubs], 0
    seen = {*level, *GUIDANCE_PL_SKIP}
    prefix = f"/web/{hubs[0].split('/')[0]}/"
    while level and len(seen) < 600:  # bezpiecznik na wypadek zmiany układu strony
        following = []
        for path, markup in fetch_all(lambda p: get(root + p).decode(), level):
            article = govpl_article(markup)
            links = [html.unescape(l) for l in re.findall(r'href="([^"#]+)"', article)]
            links = [path.split("?")[0] + l if l.startswith("?page") else l for l in links]
            new = [l for l in dict.fromkeys(links) if l.startswith(prefix) and l not in seen]
            seen.update(new)
            following += [l for l in new if not has_text(db, root + l)]
            url, text = root + path, strip_tags(article)
            files = re.findall(r'(?s)<a[^>]*href="(/attachment/[^"]+)"[^>]*>(.*?)</a>', article)
            if '<div class="art-prev' in article or "?page" in path or len(text) < 400 and not files:
                continue  # spis podstron
            title = strip_tags(re.search(r"(?s)<h2[^>]*>(.*?)</h2>", article)[1]).replace("\n", " ")
            if not on_topic(title, text):
                continue
            found += 1
            day = re.search(r"\b(\d\d\.\d\d\.\d{4})\b", text[len(title):len(title) + 40])
            units = [(r, "", t) for r, _, t in chunks(text)]
            for (file, label), data in fetch_all(lambda f: get(root + f[0], timeout=120), dict.fromkeys(files)):
                body = clean(pdf_text(data)) if data[:4] == b"%PDF" else ""
                if len(body) > 300:
                    label = strip_tags(label).split("\n")[0][:150]
                    units += [(f"część {len(units) + i}", label, t) for i, (_, _, t) in enumerate(chunks(body), 1)]
            save_doc(db, baseline, url, source.split()[-1], "wytyczne PL", title, url, pl_date(day[1]) if day else "")
            save_units(db, url, "treść strony z załącznikami", units)
            db.commit()
        level = following
    if not found and not db.execute("SELECT 1 FROM docs WHERE status='wytyczne PL' AND source=?", (source.split()[-1],)).fetchone():
        raise ValueError("zmienił się układ stron z wyjaśnieniami")


def sync_files(db, baseline):
    """Pliki PDF dodane ręcznie do folderu `wytyczne`; nazwa pliku staje się tytułem."""
    for path in sorted(FILES.glob("*.pdf")):
        id = f"plik {path.name}"
        day = date.fromtimestamp(path.stat().st_mtime).isoformat()
        text = clean(re.sub(r"(\w)-[ \t]*\n[ \t]*(?=[a-ząćęłńóśźż])", r"\1", pdf_text(path.read_bytes())))
        if len(text) < 500:
            raise ValueError(f"{path.name}: PDF nie ma warstwy tekstowej")
        save_doc(db, baseline, id, "plik lokalny", "wytyczne UE", path.stem.replace("_", " "), path.as_uri(), day)
        save_units(db, id, "PDF", chunks(text))


def sync_government(db, baseline):
    """Wykaz prac legislacyjnych rządu: projekty na długo przed Sejmem."""
    page = get("https://www.gov.pl/web/premier/wplip-rm").decode()
    link = re.search(r'href="(/register-file/[^"]+\.csv)"', page)
    if not link:
        raise ValueError("na stronie wykazu nie ma pliku CSV")
    rows = list(csv.DictReader(io.StringIO(get("https://www.gov.pl" + link[1]).decode("utf-8-sig")), delimiter=";"))
    if not rows or "Numer projektu" not in rows[0]:
        raise ValueError("zmienił się format wykazu")
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items() if k}
        body = "\n".join(v for k, v in r.items() if k.startswith(("Cele projektu", "Istota rozwiązań")))
        if not on_topic(r["Tytuł"], body):
            continue
        state = "; ".join(x for x in (r["Status realizacji"], r["Planowane przyjęcie przez RM"],
                                      r["Informacja o rezygnacji z prac nad projektem"]) if x)
        id = f"wykaz {r['Numer projektu']}"
        save_doc(db, baseline, id, "Rząd", "projekt PL", r["Tytuł"], r["Podgląd"], r["Data publikacji"][:10],
                 state, notes=f"Odpowiada: {r['Organ odpowiedzialny za opracowanie projektu']}")
        if body:
            save_units(db, id, "opis z wykazu", chunks(clean(body)))


def sync_news(db, source, paths, baseline):
    """Aktualności urzędu na gov.pl, od najnowszych do `ARCHIVE_FROM` albo do wpisów już sprawdzonych."""
    root = "https://www.gov.pl"
    for path in paths:
        first, done = 1, False
        while not done:
            listing = lambda n: get(f"{root}/web/{path}?page={n}&size=10").decode()
            items = []
            for _, page in fetch_all(listing, range(first, first + 8)):
                items += re.findall(
                    r'(?s)<span class="date">\s*([\d.]+)\s*</span>.*?<div class="title">\s*<a href="([^"]+)">(.*?)</a>'
                    r'(?:\s*</div>\s*<div class="intro">(.*?)</div>)?', page)
            if not items and first == 1:
                raise ValueError(f"zmienił się układ listy {path}")
            todo, unseen = {}, 0
            for day, link, title, intro in items:
                url, day = root + link, pl_date(day)
                if day < ARCHIVE_FROM or has_text(db, url) or is_skipped(db, url):
                    continue
                unseen += 1
                title, intro = strip_tags(title).replace("\n", " "), strip_tags(intro)
                if path in NEWS_ALL or TOPIC.search(NOISE.sub(" ", f"{title}\n{intro}")):
                    todo[url] = title, day, intro
                else:
                    db.execute("INSERT OR IGNORE INTO skipped VALUES(?)", (url,))
            for url, (title, day, intro) in todo.items():
                save_doc(db, baseline, url, source, "komunikat", title, url, day, summary=intro)
            for url, page in fetch_all(lambda u: get(u).decode(), todo):
                save_units(db, url, "komunikat", chunks(strip_tags(govpl_article(page)) or todo[url][2]))
            db.commit()
            done = not unseen
            first += 8


def giw_get(urls, parse=lambda data: data):
    """Pojedynczo i z przerwą: przy równoległym pobieraniu serwis GIW odpowiada 503. Uszkodzoną stronę pomija."""
    for url in urls:
        yield from fetch_all(lambda u: parse(get(urllib.parse.quote(u, safe=":/%,"), timeout=120)), [url])
        time.sleep(1)


def sync_giw(db, baseline):
    """Weterynaria: instrukcje i wytyczne Głównego Lekarza Weterynarii oraz aktualności o żywności."""
    pdfs = {}
    content = lambda data: (lambda markup: markup[markup.index("<h1"):].split("/printpage", 1)[0])(data.decode())
    for url, main in giw_get([GIW + p for p in GIW_PAGES], content):  # treść zmienia się bez zmiany adresu
        title = strip_tags(main.split("</h1>")[0])
        for path, label in re.findall(r'(?s)<a[^>]*href="([^"]*download/[^"]+\.pdf)"[^>]*>(.*?)</a>', main):
            label = one_line(label)
            pdfs.setdefault(urllib.parse.urljoin(GIW, html.unescape(path)), (re.split(r"\s+[\d.]+ ?[KM]B\b", label)[0], url))
        text = strip_tags(re.sub(r"(?s)<a[^>]*download/.*?</a>", "", main))
        text = re.sub(r"(?m)^(?:ilość pobrań.*|\d{4}-\d\d-\d\d \d\d:\d\d|[\d.]+ ?[KM]B|\.?(?:pdf|zip|docx?|pptx?))\n?", "", text)
        if len(text) > 400:
            save_doc(db, baseline, url, "GIW", "wytyczne PL", title, url, "")
            save_units(db, url, "treść strony", chunks(text))
            db.commit()
    todo = [u for u in pdfs if not has_text(db, u) and not is_skipped(db, u)]
    for url, data in giw_get(todo):
        label, page = pdfs[url]
        body = clean(pdf_text(data)) if data[:4] == b"%PDF" else ""
        if len(body) < 500:  # skan bez warstwy tekstowej
            db.execute("INSERT OR IGNORE INTO skipped VALUES(?)", (url,))
            continue
        year = re.search(r"20[012]\d", label)
        save_doc(db, baseline, url, "GIW", "wytyczne PL", label or url.split("/")[-1], url,
                 f"{year[0]}-01-01" if year else "", notes=f"Plik ze strony {page}")
        save_units(db, url, "pełny tekst PDF", chunks(body))
        db.commit()
    for section in GIW_NEWS:
        for page in range(1, 100):
            items = giw_news(get(f"{GIW}{section}/st:{page}").decode())
            if not items and page == 1:
                raise ValueError(f"{section}: zmienił się układ strony")
            new = {u: i for u, i in items.items() if i[0] >= ARCHIVE_FROM and not has_text(db, u) and not is_skipped(db, u)}
            wanted_items = {u: i for u, i in new.items() if on_topic(*i[1:])}
            db.executemany("INSERT OR IGNORE INTO skipped VALUES(?)", [(u,) for u in new if u not in wanted_items])
            db.commit()
            for url, text in giw_get(wanted_items, lambda data: page_text(data.decode(), '<div class="stopka-nav')):
                day, title, lead = wanted_items[url]
                save_doc(db, baseline, url, "GIW", "komunikat", title, url, day, summary=lead)
                save_units(db, url, "komunikat", chunks(text))
                db.commit()
            time.sleep(1)
            # dalej są już tylko znane albo zbyt stare; przerwane pierwsze pobieranie musi dojść do końca listy
            if not new and not baseline or all(i[0] < ARCHIVE_FROM for i in items.values()):
                break


def giw_news(markup):
    """{adres: (data, tytuł, zajawka)} z listy aktualności GIW."""
    out = {}
    for day, path, title, lead in re.findall(
            r'(?s)<span class="aktualnosc-data">([\d-]{10})</span>\s*<h3>\s*<a href="([^"]+/idn:\d+)"[^>]*>(.*?)</a>\s*</h3>(.*?)</li>', markup):
        out[urllib.parse.urljoin(GIW, path)] = day, strip_tags(title), strip_tags(lead)
    return out


def sync_science(db, source, query, baseline):
    """Streszczenia z Europe PMC. Pełne teksty są pod linkiem: tysiące opinii zasłoniłyby przepisy."""
    base = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
    cursor, seen = "*", 0
    while True:
        page = get_json(base + urllib.parse.urlencode({
            "query": f"({query}) AND OPEN_ACCESS:y AND FIRST_PDATE:[{DOCS_FROM} TO 2099-12-31]",
            "format": "json", "resultType": "core", "pageSize": 1000, "cursorMark": cursor}))
        items = page["resultList"]["result"]
        seen += len(items)
        for a in items:
            title, abstract = (one_line(html.unescape(a.get(k) or "")) for k in ("title", "abstractText"))
            if not a.get("doi") or not abstract or title.startswith("RETRACTED") or not on_topic(title, abstract):
                continue
            efsa = a["doi"].startswith("10.2903/")
            url = ("https://efsa.onlinelibrary.wiley.com/doi/" if efsa else "https://doi.org/") + a["doi"]
            journal = a.get("journalInfo", {}).get("journal", {}).get("title", "")
            save_doc(db, baseline, url, "EFSA" if efsa else "Europe PMC", "nauka", title, url, a["firstPublicationDate"],
                     summary=abstract[:3000], notes="Opinia naukowa: baza ma streszczenie, pełny tekst pod linkiem." if efsa else
                     f"{a.get('authorString', '')[:200]} {journal}. Baza ma streszczenie, pełny tekst pod linkiem.")
        cursor = page.get("nextCursorMark")
        if len(items) < 1000 or not cursor:
            break
        db.commit()
    if not seen:
        raise ValueError("Europe PMC nie zwrócił żadnych publikacji")


def sync_ppr(db, baseline):
    """Przegląd Prawa Rolnego (UAM): artykuły o żywności na licencji Creative Commons, z pełnym tekstem."""
    records, query = [], "metadataPrefix=oai_dc"
    while query:
        page = get(f"{PPR}oai?verb=ListRecords&{query}").decode()
        records += page.split("<record>")[1:]
        token = re.search(r"<resumptionToken[^>]*>([^<]+)<", page)
        query = token and "resumptionToken=" + urllib.parse.quote(token[1])
    if not records:
        raise ValueError("czasopismo nie zwróciło żadnych artykułów")
    todo = {}
    for r in records:
        field = lambda name, attrs="": [html.unescape(x).strip() for x in
                                        re.findall(rf"(?s)<dc:{name}[^>]*{attrs}[^>]*>(.*?)</dc:{name}>", r)]
        titles, link = field("title"), re.search(r"/article/view/(\d+)/(\d+)", r)
        summary = "\n".join(dict.fromkeys(strip_tags(d) for d in field("description")))
        if not titles or not link or "creativecommons.org" not in r or not on_topic(" ".join(titles), summary):
            continue
        url = f"{PPR}article/view/{link[1]}"
        title = (field("title", 'xml:lang="pl') or titles)[0]
        save_doc(db, baseline, url, "Przegląd Prawa Rolnego", "nauka", one_line(title), url, (field("date") or [""])[0],
                 summary=summary[:3000], notes=f"Autor: {', '.join(dict.fromkeys(field('creator')))}. Licencja: {(field('rights') or [''])[-1]}")
        if not has_text(db, url) and not is_skipped(db, url):
            todo[url] = f"{PPR}article/download/{link[1]}/{link[2]}"
    db.commit()
    for url, data in fetch_all(lambda u: get(todo[u], timeout=120), todo):
        body = clean(pdf_text(data)) if data[:4] == b"%PDF" else ""
        if len(body) < 1500:
            db.execute("INSERT OR IGNORE INTO skipped VALUES(?)", (url,))
        else:
            save_units(db, url, "pełny tekst PDF", chunks(body))
        db.commit()


def sante(path, **params):
    """Wszystkie strony wyniku z API DG SANTE. Parametr $filter serwer ignoruje, więc bierzemy całość."""
    url, out = SANTE + path + "?" + urllib.parse.urlencode({"format": "json", "$first": 10000, **params}), []
    while url:
        page = json.loads(get(url, timeout=120))
        out += page["value"]
        url = (page.get("nextLink") or "").replace(" ", "%20")
    return out


def sync_register(db, name):
    path, params = REGISTERS[name]
    rows = {"RASFF": rasff_rows, "oświadczenia zdrowotne": claim_rows, "nowa żywność": novel_rows}[name](sante(path, **params))
    save_register(db, name, rows)


def sync_products(db, baseline):
    """Nazwy produktów z bazy pestycydów. Same limity `pestycydy` pobiera na żywo."""
    names = {}
    for language in ("PL", "EN"):
        for p in sante("sante/pesticides/pesticide-residues-products", language=language, **{"api-version": "v3.0"}):
            names.setdefault(p["product_id"], []).append(p)
    title = lambda id: " / ".join(dict.fromkeys(re.sub(r"^\(?\w\) ", "", x["product_name"]) for x in names[id]))
    save_register(db, "produkty", [
        # ta sama nazwa bywa w dwóch grupach (truskawka: owoc i napar z liści), więc grupa jest potrzebna w odpowiedzi
        (id, "", p[0]["product_code"], title(id), (title(p[0]["product_parent_id"]) if p[0]["product_parent_id"] in names else "") + "\n"
         + ", ".join(x[k] for x in p for k in ("product_scientific_names", "product_synonym_names") if x.get(k)))
        for id, p in names.items()])


def save_register(db, name, rows):
    """Podmienia cały rejestr. Wiersz: (id, data, adres, tytuł, treść)."""
    old = db.execute("SELECT count(*) FROM registry WHERE register=?", (name,)).fetchone()[0]
    if not rows or len(rows) < 0.8 * old:
        raise ValueError(f"{name}: serwer oddał {len(rows)} pozycji zamiast ok. {old}, zostawiam stare")
    db.execute("DELETE FROM registry WHERE register=?", (name,))
    db.executemany("INSERT INTO registry(register, id, day, url, title, body) VALUES(?,?,?,?,?,?)", [(name, *r) for r in rows])


def labelled(row, labels):
    """Wypełnione pola jako wiersze „etykieta: wartość”."""
    return "\n".join(f"{label}: {one_line(str(row[key]))}" for key, label in labels.items() if row.get(key))


def rasff_rows(rows):
    labels = {"PRODUCT_NAME": "Produkt", "PRODUCT_CATEGORY_DESC": "Kategoria", "FINDING_NAME_CATEGORY": "Zagrożenie",
              "RISK_DECISION_DESC": "Ryzyko", "NOTIFICATION_CLASSIFICAT_DESC": "Rodzaj", "NOTIFICATION_BASIS_DESC": "Podstawa",
              "ORIGIN_COUNTRY_DESC": "Pochodzenie", "NOTIFYNG_COUNTRY_DESC": "Zgłosił", "DISTRIBUTION_COUNTRY_DESC": "Dystrybucja"}
    return [(r["NOTIFICATION_REFERENCE"], r["NOTIF_DATE"][:10],
             f"https://webgate.ec.europa.eu/rasff-window/screen/notification/{r['NOTIF_ID']}", (r["NOTIF_SUBJECT"] or "").strip(),
             labelled(r, labels).replace(" *** ", ", ")) for r in rows]


def claim_rows(rows):
    labels = {"claim_status": "Status", "nutrient_subst_food_no_html": "Składnik", "claim_type": "Rodzaj",
              "condition_of_use": "Warunki stosowania", "restrictions_of_use": "Ograniczenia",
              "reasons_of_non_authorisation": "Powód odmowy", "health_relation": "Związek ze zdrowiem",
              "legislation_reference": "Podstawa prawna", "efsa_question": "Opinia EFSA"}
    # to samo oświadczenie powtarza się przy każdej opinii EFSA
    return list({r["policy_item_code"]: (r["policy_item_code"], "", r["fip_url"], one_line(r["claim"] or ""),
                                         labelled(r, labels)) for r in rows}.values())


def novel_rows(rows):
    labels = {"description": "Opis", "synonyms": "Synonimy", "common_name": "Nazwy zwyczajowe"}
    items = {}
    for r in rows:
        item = items.setdefault(r["policy_item_code"], (strip_tags(r["novel_food_name"] or ""), {}))[1]
        # wiersz to jedna nazwa zwyczajowa i jedna część rośliny; różne części mają różny status
        status = f"{r['novel_food_status'] or 'brak'}. {one_line(r['novel_food_status_desc'] or '')}"
        item.setdefault("Status", {})[f"Status ({r['part_of_novel_food'] or 'całość'}): {status}"] = None
        for key, label in labels.items():
            if r[key]:
                item.setdefault(label, {})[one_line(r[key])] = None
    return [(code, "", "https://ec.europa.eu/food/food-feed-portal/screen/novel-food-catalogue/search", name, "\n".join(
        [*item["Status"], *(f"{label}: {', '.join(item[label])}" for label in labels.values() if label in item)]))
        for code, (name, item) in items.items()]


def sync_courts(db, baseline):
    """Orzeczenia sądów powszechnych z SAOS. Sądów administracyjnych SAOS nie ma, a NSA zabrania automatom szukania."""
    acts = re.compile(r"(?i)bezpieczeństwie\s+żywności\s+i\s+żywienia|jakości\s+handlowej\s+artykułów|178/2002|1169/2011|1924/2006"
                      r"|przewagi\s+kontraktowej\s+w\s+obrocie")
    ids, api = {}, "https://www.saos.org.pl/api/"
    for phrase in COURT_PHRASES:
        for page in range(20):
            q = urllib.parse.urlencode({"all": phrase, "pageSize": 100, "pageNumber": page,
                                        "sortingField": "JUDGMENT_DATE", "sortingDirection": "DESC"})
            items = get_json(api + "search/judgments?" + q)["items"]
            ids.update({i["id"]: i for i in items})
            if len(items) < 100:
                break
    if not ids:
        raise ValueError("SAOS nie zwrócił żadnych orzeczeń")
    todo = {f"https://www.saos.org.pl/judgments/{id}": id for id in ids}
    todo = {u: id for u, id in todo.items() if not has_text(db, u) and not is_skipped(db, u)}
    for url, j in fetch_all(lambda u: get_json(f"{api}judgments/{todo[u]}")["data"], todo):
        text = strip_tags(j["textContent"])
        if not acts.search(text) or not on_topic("", text):
            db.execute("INSERT OR IGNORE INTO skipped VALUES(?)", (url,))
            continue
        court = ((j.get("division") or {}).get("court") or {}).get("name", "")
        title = f"{j['courtCases'][0]['caseNumber']}, {court}".strip(", ")
        save_doc(db, baseline, url, "SAOS", "orzecznictwo PL", title, url, j["judgmentDate"],
                 notes="Słowa kluczowe: " + ", ".join(j.get("keywords") or []) if j.get("keywords") else "")
        save_units(db, url, "orzeczenie", chunks(text))


def index(db, baseline):
    """Opisy dokumentów bez pełnego tekstu i wektory znaczeniowe brakujących fragmentów."""
    for d in db.execute("SELECT * FROM docs WHERE id NOT IN (SELECT doc FROM units)").fetchall():
        save_units(db, d["id"], "tytuł i opis", [("opis", "", f"{d['title']}\n{d['summary']}".strip())])
    db.commit()  # liczenie wektorów trwa, nie trzymamy w tym czasie blokady zapisu
    # najpierw akty bazowe i dokumenty na temat, żeby przy pierwszym uruchomieniu szybko dało się szukać
    rows = db.execute("SELECT c.id, c.head, c.text FROM chunks c JOIN units u ON u.id=c.unit JOIN docs d ON d.id=u.doc "
                      "WHERE c.vec IS NULL ORDER BY d.name='', d.source='EUR-Lex', length(c.text)").fetchall()
    for i in range(0, len(rows), 256):
        if i % 5120 == 0 and len(rows) > 5120:
            print(f"       indeksowanie: {i}/{len(rows)}", file=sys.stderr)
        batch = rows[i:i + 256]
        vectors = embed([f"passage: {r['head']}\n{r['text']}" for r in batch])
        with db:
            db.executemany("UPDATE chunks SET vec=? WHERE id=?", [(v.tobytes(), r["id"]) for v, r in zip(vectors, batch)])


def sync(only=()):
    """Aktualizuje wszystkie źródła (albo tylko wymienione). Awaria jednego nie zatrzymuje reszty. Zwraca {źródło: błąd}."""
    jobs = {"EUR-Lex": sync_eur_lex, "Sejm": sync_sejm, "Druki sejmowe": sync_bills}
    for name, url in FEEDS.items():
        jobs[name] = lambda db, baseline, n=name, u=url: sync_feed(db, n, u, baseline)
    for name, hubs in GUIDANCE_PL.items():
        jobs[name] = lambda db, baseline, n=name, h=hubs: sync_guidance_pl(db, n, h, baseline)
    for name, paths in NEWS.items():
        jobs[name] = lambda db, baseline, n=name, p=paths: sync_news(db, n, p, baseline)
    for name, query in SCIENCE.items():
        jobs[name] = lambda db, baseline, n=name, q=query: sync_science(db, n, q, baseline)
    for name in REGISTERS:
        jobs[f"Rejestr: {name}"] = lambda db, baseline, n=name: sync_register(db, n)
    jobs |= {"Rejestr: produkty": sync_products, "GIW": sync_giw, "Przegląd Prawa Rolnego": sync_ppr}
    jobs |= {"Wytyczne KE": sync_guidance_eu, "Pliki": sync_files, "Rząd": sync_government,
             "Orzeczenia": sync_courts, "Indeks": index}
    errors = {}
    with closing(connect()) as db:
        for source, job in jobs.items():
            if only and source not in (*only, "Indeks"):
                continue
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            row = db.execute("SELECT last_ok FROM runs WHERE source=?", (source,)).fetchone()
            baseline = not (row and row["last_ok"])
            try:
                with db:
                    job(db, baseline)
                    db.execute("INSERT INTO runs VALUES(?,?,NULL) ON CONFLICT(source) DO UPDATE "
                               "SET last_ok=excluded.last_ok, error=NULL", (source, now))
                print(f"ok     {source}", file=sys.stderr)
            except Exception as e:  # granica źródła: błąd zapisujemy i pokazujemy użytkownikowi
                errors[source] = f"{type(e).__name__}: {e}"
                with db:
                    db.execute("INSERT INTO runs VALUES(?,NULL,?) ON CONFLICT(source) DO UPDATE "
                               "SET error=excluded.error", (source, errors[source]))
                print(f"BŁĄD   {source}: {errors[source]}", file=sys.stderr)
    return errors


# --- Wyszukiwanie ----------------------------------------------------------

STOP = set("a aby albo ale by byc co czy dla do gdy i ich ile jak jaka jaki jakie jest kiedy kto ktora ktore ktory "
           "ma moze musi na nie o od oraz po pod przez przy sa sie ta tak te tego to tym w we z za ze "
           "the of to and in for is are what which".split())


def fold(text):
    text = unicodedata.normalize("NFKD", text.casefold().replace("ł", "l"))
    return "".join(c for c in text if not unicodedata.combining(c))


def stems(query):
    # ponytail: obcięcie końcówki zamiast polskiego stemmera; Morfologik lub embeddingi, gdy testy pokażą braki
    words = [w for w in re.findall(r"\w+", fold(query)) if w not in STOP]
    return list(dict.fromkeys(w if len(w) < 5 else w[: max(4, len(w) - (3 if len(w) > 7 else 2))] for w in words))


_model = None


def embed(texts):
    """Lokalny model wielojęzyczny (MIT, ok. 0,5 GB pobierane raz): polskie pytanie znajdzie też angielski tekst."""
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType

        name = "intfloat/multilingual-e5-small"
        TextEmbedding.add_custom_model(model=name, pooling=PoolingType.MEAN, normalization=True, dim=384,
                                       sources=ModelSource(hf=name), model_file="onnx/model.onnx")
        cache = os.environ.get("FASTEMBED_CACHE_PATH") or str(Path.home() / ".cache" / "fastembed")
        _model = TextEmbedding(name, cache_dir=cache)
    return [np.asarray(v, dtype=np.float32) for v in _model.embed(texts, batch_size=32)]


def title_match(terms, title):
    """Pytanie mieści się w tytule artykułu („definicja żywności”) albo tytuł w pytaniu („Możliwość śledzenia”)."""
    words = stems(title)
    same = lambda a, b: a.startswith(b) or b.startswith(a)
    covers = lambda big, small: len(small) > 1 and all(any(same(a, b) for b in big) for a in small)
    return covers(words, terms) or covers(terms, words)


def balanced(ids, statuses, limit):
    """Pierwsze `limit` przepisów, ale co najmniej po jednej trzeciej z prawa UE i z prawa polskiego, jeśli tyle ich jest."""
    keep = set()
    for side in ("prawo UE", "prawo PL"):
        keep.update([i for i, s in zip(ids, statuses) if s == side][:limit // 3])
    keep.update([i for i in ids if i not in keep][:limit - len(keep)])
    return [i for i in ids if i in keep]


def search(db, query, status=None, limit=8, others=4):
    """Łączy ranking po słowach i po znaczeniu (reciprocal rank fusion).

    Najpierw do `limit` przepisów, potem do `others` innych źródeł, żeby wytyczne i komunikaty nie wypchnęły prawa.
    """
    query = query[:1000]
    terms = stems(query)
    if not terms:
        return []
    # ponytail: wszystkie wektory w pamięci przy każdym pytaniu; sqlite-vec powyżej ok. 100 tys. fragmentów
    rows = {r["id"]: r for r in db.execute(
        "SELECT c.id, c.unit, c.vec, u.title, u.ref, u.doc, d.name, d.status FROM chunks c JOIN units u ON u.id=c.unit JOIN docs d ON d.id=u.doc "
        "WHERE ? IS NULL OR d.status LIKE ? || '%'", (status, status))}
    match = " OR ".join(f'"{t}"*' for t in terms)
    by_words = [r[0] for r in db.execute(
        "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts, 2.0, 1.0)", (match,)) if r[0] in rows][:200]
    ids = [i for i, r in rows.items() if r["vec"]]
    by_meaning = []
    if ids:
        try:
            q = embed(["query: " + query])[0]
        except Exception as e:  # np. model niepobrany i brak sieci: zostaje wyszukiwanie po słowach
            print(f"Wyszukiwanie po znaczeniu niedostępne: {e}", file=sys.stderr)
        else:
            similarity = np.frombuffer(b"".join(rows[i]["vec"] for i in ids), dtype=np.float32).reshape(len(ids), -1) @ q
            by_meaning = [ids[i] for i in np.argsort(-similarity)[:200]]
    scores = {}
    for ranking in (by_words, by_meaning):
        for rank, id in enumerate(ranking):
            scores[id] = scores.get(id, 0) + 1 / (60 + rank)
    best = {}
    for id, score in scores.items():
        r = rows[id]
        # przepisy aktów bazowych przed motywami i dokumentami, które tylko o nich mówią
        score *= 1.6 if title_match(terms, r["title"]) else 1
        score *= (0.75 if r["ref"].startswith("motyw") else 1) * (1 if r["name"] else 0.75)
        if score > best.get(r["unit"], (0, 0))[0]:
            best[r["unit"]] = (score, id)
    law, other, per_doc, science = [], [], {}, 0
    for _, id in sorted(best.values(), reverse=True):
        r = rows[id]
        if r["status"].startswith("prawo"):
            law.append(id)
        elif per_doc.get(r["doc"], 0) < 2:  # najwyżej dwa fragmenty z jednego dokumentu
            science += r["status"] == "nauka"
            if r["status"] == "nauka" and science > 1 and not status:
                continue  # tysiące opinii naukowych nie mogą wypchnąć wytycznych i orzeczeń
            per_doc[r["doc"]] = per_doc.get(r["doc"], 0) + 1
            other.append(id)
    # gdy filtr wyklucza prawo, inne źródła dostają cały limit
    top = balanced(law, [rows[i]["status"] for i in law], limit) + other[:others if law else limit]
    return [dict(db.execute(
        "SELECT u.*, c.text AS passage, d.name, d.title AS doc_title, d.status, d.url, d.date, d.state FROM chunks c "
        "JOIN units u ON u.id=c.unit JOIN docs d ON d.id=u.doc WHERE c.id=?", (id,)).fetchone()) for id in top]


def search_register(db, name, query, limit=10):
    """Pozycje rejestru ze wszystkimi słowami; gdy takich nie ma, z którymkolwiek. Puste pytanie: najnowsze."""
    terms = [f'"{t}"' + "*" * (len(t) > 2) for t in stems(query[:1000])]  # „C” w „vitamin C” to całe słowo
    order = "day DESC, " if name == "RASFF" else ""
    if not terms:
        return True, db.execute("SELECT * FROM registry WHERE register=? ORDER BY day DESC LIMIT ?", (name, limit)).fetchall()
    for joiner, order in ((" AND ", order), (" OR ", "")):
        rows = db.execute(f"SELECT * FROM registry WHERE registry MATCH ? AND register=? ORDER BY {order}bm25(registry, 0,0,0,0,3,1) "
                          "LIMIT ?", (joiner.join(terms), name, limit)).fetchall()
        if rows:
            break
    return joiner == " AND ", rows


def find_products(db, query):
    """(najlepsze, pozostałe) produkty z bazy pestycydów. Najlepszych jest kilka, gdy ta sama nazwa jest w różnych grupach."""
    terms, found = stems(query), []
    same = lambda a, b: a.startswith(b) or b.startswith(a) and len(a) > 3
    hit = lambda words: all(any(same(w, t) for w in words) for t in terms)
    for r in db.execute("SELECT id, url AS code, title, body FROM registry WHERE register='produkty'") if terms else ():
        group, _, synonyms = r["body"].partition("\n")
        names = [len(n) for n in map(stems, r["title"].split("/")) if hit(n)]
        if names or hit(stems(synonyms)):
            found.append((min(names, default=100), r["code"], {**r, "group": group}))
    found.sort(key=lambda f: f[:2])
    best = [p for score, _, p in found if score == found[0][0] < 100] or [p for *_, p in found[:1]]
    return best[:4], [p for *_, p in found if p not in best[:4]]


def pesticide_limits(product_id):
    """[(substancja, limit, uwaga)] obowiązujące teraz dla produktu, prosto z bazy Komisji."""
    rows = sante("sante/pesticides/product-current-mrl-all-residues", PRODUCT_ID=product_id, **{"api-version": "v3.0"})
    out = {}
    for r in rows:
        # MRL_DISPLAY bywa puste, choć limit istnieje
        limit = r["MRL_DISPLAY"] or (f"{float(r['MRL_VALUE']):g}{r['MRL_LOD'] or ''}" if r["MRL_VALUE"] else "brak liczby w bazie")
        out[r["PESTICIDE_RESIDUE_NAME"], limit] = re.sub(r"\s+", " ", r["MRL_FOOTNOTE"] or "")
    return [(name, limit, note) for (name, limit), note in sorted(out.items())]


def warnings(db, max_age_days=3):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    out = []
    for r in db.execute("SELECT * FROM runs"):
        if r["error"] or (r["last_ok"] or "") < cutoff:
            out.append(f"{r['source']}: ostatnia udana aktualizacja {r['last_ok'] or 'nigdy'}"
                       + (f", błąd: {r['error']}" if r["error"] else ""))
    return out


if __name__ == "__main__":
    sys.exit(1 if sync(sys.argv[1:]) else 0)
