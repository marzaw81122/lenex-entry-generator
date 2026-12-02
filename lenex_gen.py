import argparse
import csv
import io
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from pathlib import Path

try:
    from defusedxml import DefusedXmlException
    from defusedxml import ElementTree as DefusedET
except ImportError:
    print(
        "Błąd: Brak wymaganej biblioteki 'defusedxml'. "
        "Zainstaluj ją poleceniem: pip install -r requirements.txt",
        file=sys.stderr,
    )
    sys.exit(1)

MAX_XML_BYTES = 20 * 1024 * 1024  # 20 MB limit (ochrona przed Zip Bomb)
ALLOWED_AGE_MATCHING = {"open", "auto", "csv_column"}
ALLOWED_BIRTHDATE_POLICY = {"real_year", "omit", "clamp_to_event"}
ALLOWED_CLUB_MODES = {"create", "update_existing", "update_or_create"}
ALLOWED_STROKES = {"FREE", "BACK", "BREAST", "FLY", "MEDLEY"}
ALLOWED_GENDERS = {"M", "F", "X"}


def strip_polish_chars(text: str) -> str:
    """Usuwa polskie znaki diakrytyczne na potrzeby starszych systemów."""
    if not text:
        return ""
    cleaned = text.replace("ł", "l").replace("Ł", "L")
    return (
        unicodedata.normalize("NFKD", cleaned)
        .encode("ascii", "ignore")
        .decode("ascii")
    )


def normalize_column_name(name: str) -> str:
    """Normalizuje nazwy kolumn CSV (odporność na kodowanie i spacje)."""
    cleaned = strip_polish_chars(str(name)).lower()
    return re.sub(r"[^a-z0-9]", "", cleaned)


def get_csv_value(row: dict, *column_names: str) -> str:
    """Pobiera wartość z wiersza CSV po dokładnej lub znormalizowanej nazwie kolumny."""
    for col in column_names:
        if col in row and row[col] is not None:
            return str(row[col]).strip()

    normalized_row = {
        normalize_column_name(k): v
        for k, v in row.items()
        if k is not None and v is not None
    }
    for col in column_names:
        val = normalized_row.get(normalize_column_name(col))
        if val is not None:
            return str(val).strip()
    return ""


def smart_normalize_time(time_raw: str) -> str:
    """Konwertuje dowolny format czasu pływackiego na standard LENEX HH:MM:SS.ss."""
    if time_raw is None:
        return ""
    t_str = str(time_raw).strip()
    t_upper = t_str.upper()

    if not t_upper or "NT" in t_upper or t_upper == "-":
        return ""

    # Obsługa ułamka doby z Excela/Google Sheets (np. 0.049039352 -> 00:01:10.37)
    if re.match(r"^0\.\d{5,}$", t_str):
        total_seconds = float(t_str) * 86400
        h, rem = divmod(round(total_seconds), 3600)
        m, s = divmod(rem, 60)
        return f"00:{int(h):02d}:{int(m):02d}.{int(s):02d}"

    # Pełny format LENEX HH:MM:SS.ss
    if re.match(r"^(\d{2}):(\d{2}):(\d{2})\.(\d{2})$", t_str):
        return t_str

    blocks = re.findall(r"\d+", t_str)
    if not blocks:
        return ""

    mins, secs, ms = 0, 0, 0
    if len(blocks) == 1:
        secs = int(blocks[0])
    elif len(blocks) == 2:
        val1 = int(blocks[0])
        val2 = int(blocks[1].ljust(2, "0")[:2])
        sep_match = re.search(r"\D+", t_str)
        separator = sep_match.group(0) if sep_match else "."
        if ":" in separator and val1 < 15:
            mins, secs = val1, int(blocks[1])
        else:
            secs, ms = val1, val2
    else:
        val1 = int(blocks[0])
        val2 = int(blocks[1])
        val3 = int(blocks[2].ljust(2, "0")[:2])
        if val1 >= 15:
            secs, ms = val1, val2
        else:
            mins, secs, ms = val1, val2, val3

    if secs >= 60:
        mins += secs // 60
        secs = secs % 60

    return f"00:{mins:02d}:{secs:02d}.{ms:02d}"


def parse_event_name(name: str) -> tuple[str, str]:
    """Wyciąga dystans i styl z nazwy konkurencji w formularzu."""
    lowered = str(name).lower()
    dist_match = re.search(r"(\d+)\s*m", lowered)
    if not dist_match:
        dist_match = re.search(r"\b(25|50|100|200|400|800|1500)\b", lowered)
    distance = dist_match.group(1) if dist_match else "50"

    stroke = "FREE"
    if "klasycz" in lowered or "zab" in lowered or "breast" in lowered:
        stroke = "BREAST"
    elif "grzbiet" in lowered or "back" in lowered:
        stroke = "BACK"
    elif "motyl" in lowered or "delfin" in lowered or "fly" in lowered:
        stroke = "FLY"
    elif "zmienn" in lowered or "medley" in lowered:
        stroke = "MEDLEY"

    return distance, stroke


def parse_lenex_age(val: str | None) -> int | None:
    """Konwertuje atrybut agemin/agemax z LENEX (-1 oznacza brak limitu)."""
    if val is None or val == "" or str(val) == "-1":
        return None
    try:
        parsed = int(val)
        return None if parsed < 0 else parsed
    except ValueError:
        return None


def load_and_validate_config(config_path: Path) -> dict:
    """Wczytuje plik JSON i waliduje go zgodnie z białą listą dozwolonych opcji."""
    if not config_path.is_file():
        raise FileNotFoundError(f"Nie znaleziono pliku konfiguracji: {config_path}")

    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)

    if not isinstance(config, dict) or "club" not in config:
        raise ValueError("Plik konfiguracji musi zawierać sekcję 'club'.")

    club = config["club"]
    if not club.get("name"):
        raise ValueError("Pole 'club.name' jest wymagane.")

    settings = config.setdefault("settings", {})
    age_matching = settings.get("age_matching", "open")
    if age_matching not in ALLOWED_AGE_MATCHING:
        raise ValueError(
            f"Nieprawidłowe 'settings.age_matching': {age_matching}. "
            f"Dozwolone: {', '.join(sorted(ALLOWED_AGE_MATCHING))}"
        )

    birthdate_policy = settings.get("birthdate_policy", "real_year")
    if birthdate_policy not in ALLOWED_BIRTHDATE_POLICY:
        raise ValueError(
            f"Nieprawidłowe 'settings.birthdate_policy': {birthdate_policy}. "
            f"Dozwolone: {', '.join(sorted(ALLOWED_BIRTHDATE_POLICY))}"
        )

    club_mode = settings.get("club_mode", "update_or_create")
    if club_mode not in ALLOWED_CLUB_MODES:
        raise ValueError(
            f"Nieprawidłowe 'settings.club_mode': {club_mode}. "
            f"Dozwolone: {', '.join(sorted(ALLOWED_CLUB_MODES))}"
        )

    if age_matching == "csv_column":
        mapping = settings.get("category_mapping")
        if not isinstance(mapping, dict) or "column" not in mapping or "rules" not in mapping:
            raise ValueError(
                "Tryb 'csv_column' wymaga zdefiniowania 'settings.category_mapping' "
                "z polami 'column' oraz 'rules'."
            )

    validation = config.setdefault("validation", {})
    for lo_key, hi_key in [
        ("min_male", "max_male"),
        ("min_female", "max_female"),
        ("min_entries_per_athlete", "max_entries_per_athlete"),
    ]:
        lo, hi = validation.get(lo_key), validation.get(hi_key)
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"Błąd w sekcji validation: {lo_key} ({lo}) > {hi_key} ({hi}).")

    for num_key in (
        "max_athletes_with_multiple_entries",
        "max_athletes_with_multiple_entries_male",
        "max_athletes_with_multiple_entries_female",
    ):
        val = validation.get(num_key)
        if val is not None and (not isinstance(val, int) or isinstance(val, bool) or val < 0):
            raise ValueError(
                f"Błąd w sekcji validation: '{num_key}' musi być liczbą całkowitą >= 0 lub null."
            )

    for idx, relay in enumerate(config.get("relays", []), start=1):
        stroke = str(relay.get("stroke", "")).upper()
        gender = str(relay.get("gender", "")).upper()
        if stroke not in ALLOWED_STROKES:
            raise ValueError(f"Sztafeta #{idx}: nieprawidłowy styl '{stroke}'.")
        if gender not in ALLOWED_GENDERS:
            raise ValueError(f"Sztafeta #{idx}: nieprawidłowa płeć '{gender}'.")
        if not isinstance(relay.get("times", []), list):
            raise ValueError(f"Sztafeta #{idx}: pole 'times' musi być listą.")

    return config


def load_invite_xml(invite_path: Path) -> ET.Element:
    """Bezpiecznie wczytuje XML z pliku .lxf/.lef (ZIP lub czysty XML) w pamięci."""
    if not invite_path.is_file():
        raise FileNotFoundError(f"Nie znaleziono pliku zaproszenia: {invite_path}")

    if zipfile.is_zipfile(invite_path):
        with zipfile.ZipFile(invite_path, "r") as zf:
            candidates = [
                info
                for info in zf.infolist()
                if not info.is_dir() and info.filename.lower().endswith((".lef", ".xml"))
            ]
            if not candidates:
                raise ValueError("Archiwum zaproszenia nie zawiera pliku .lef ani .xml.")

            target = candidates[0]
            if target.file_size > MAX_XML_BYTES:
                raise ValueError("Plik XML wewnątrz archiwum przekracza bezpieczny limit 20 MB.")

            with zf.open(target, "r") as member:
                xml_bytes = member.read(MAX_XML_BYTES + 1)
                if len(xml_bytes) > MAX_XML_BYTES:
                    raise ValueError("Przekroczono limit rozmiaru danych po rozpakowaniu.")
    else:
        if invite_path.stat().st_size > MAX_XML_BYTES:
            raise ValueError("Plik zaproszenia przekracza bezpieczny limit 20 MB.")
        xml_bytes = invite_path.read_bytes()

    return DefusedET.fromstring(xml_bytes)


def read_csv_rows(csv_path: Path) -> list[dict]:
    """Wczytuje plik CSV z Google Forms lub Excela (UTF-8 / Windows-1250, , lub ;)."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"Nie znaleziono pliku CSV: {csv_path}")

    raw_bytes = csv_path.read_bytes()
    try:
        csv_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        csv_text = raw_bytes.decode("cp1250")

    lines = [line for line in csv_text.splitlines() if line.strip()]
    if not lines:
        return []

    delimiter = ";" if lines[0].count(";") >= lines[0].count(",") else ","
    return list(csv.DictReader(io.StringIO(csv_text), delimiter=delimiter))


def extract_meet_year(root: ET.Element) -> int:
    """Odczytuje rok zawodów z tagu AGEDATE lub SESSION w zaproszeniu."""
    agedate = root.find(".//MEET/AGEDATE")
    if agedate is not None and agedate.get("value"):
        match = re.match(r"^(\d{4})", agedate.get("value", ""))
        if match:
            return int(match.group(1))

    session = root.find(".//SESSION")
    if session is not None and session.get("date"):
        match = re.match(r"^(\d{4})", session.get("date", ""))
        if match:
            return int(match.group(1))

    return date.today().year


def index_events(root: ET.Element) -> tuple[list[dict], list[dict]]:
    """Indeksuje konkurencje indywidualne i sztafetowe z zaproszenia LENEX."""
    individual_events = []
    relay_events = []

    for event in root.findall(".//EVENT"):
        swimstyle = event.find("SWIMSTYLE")
        if swimstyle is None:
            continue

        event_id = event.get("eventid")
        relaycount = int(swimstyle.get("relaycount", "1") or "1")
        gender = (event.get("gender") or "").strip().upper()
        if gender in {"MIX", "A"} or (not gender and relaycount > 1):
            gender = "X"

        distance = str(swimstyle.get("distance", ""))
        stroke = (swimstyle.get("stroke") or "FREE").upper()

        agegroups = []
        for ag in event.findall(".//AGEGROUP"):
            agegroups.append(
                {
                    "agemin": parse_lenex_age(ag.get("agemin")),
                    "agemax": parse_lenex_age(ag.get("agemax")),
                }
            )
        if not agegroups:
            agegroups.append({"agemin": None, "agemax": None})

        record = {
            "eventid": event_id,
            "gender": gender,
            "distance": distance,
            "stroke": stroke,
            "relaycount": relaycount,
            "agegroups": agegroups,
        }
        if relaycount > 1:
            relay_events.append(record)
        else:
            individual_events.append(record)

    return individual_events, relay_events

def find_existing_club(clubs_node: ET.Element, club_cfg: dict) -> ET.Element | None:
    """Szuka istniejącego węzła CLUB w zaproszeniu po kodzie lub nazwie."""
    target_code = (club_cfg.get("code") or "").strip().lower()
    target_name = (club_cfg.get("name") or "").strip().lower()

    if target_code:
        for existing in clubs_node.findall("CLUB"):
            if (existing.get("code") or "").strip().lower() == target_code:
                return existing

    if target_name:
        for existing in clubs_node.findall("CLUB"):
            if (existing.get("name") or "").strip().lower() == target_name:
                return existing

    return None


def resolve_club_node(
    clubs_node: ET.Element,
    club_cfg: dict,
    club_mode: str,
    fmt_text,
) -> tuple[ET.Element, str]:
    """Zwraca docelowy węzeł CLUB zgodnie z trybem create / update_existing / update_or_create."""
    existing_club = find_existing_club(clubs_node, club_cfg)

    if club_mode == "update_existing":
        if existing_club is None:
            available = [c.get("name", "(bez nazwy)") for c in clubs_node.findall("CLUB")]
            available_str = ", ".join(available) if available else "brak klubów w zaproszeniu"
            raise ValueError(
                f"Tryb 'update_existing': nie znaleziono klubu '{club_cfg['name']}' w zaproszeniu. "
                f"Dostępne nazwy: {available_str}"
            )
        club_node = existing_club
        action_label = "zaktualizowano istniejący klub w zaproszeniu"
    elif club_mode == "update_or_create" and existing_club is not None:
        club_node = existing_club
        action_label = "zaktualizowano istniejący klub w zaproszeniu"
    else:
        if existing_club is not None:
            clubs_node.remove(existing_club)
        club_node = ET.SubElement(clubs_node, "CLUB")
        action_label = "utworzono nowy węzeł klubu"

    club_node.set("name", fmt_text(club_cfg["name"]))
    for key in ("code", "region", "nation"):
        if club_cfg.get(key):
            club_node.set(key, fmt_text(str(club_cfg[key])))

    # Wyczyść stare sekcje wewnętrzne, aby nie dublować CONTACT / ATHLETES / RELAYS
    for child_tag in ("CONTACT", "ATHLETES", "RELAYS"):
        for old_child in list(club_node.findall(child_tag)):
            club_node.remove(old_child)

    contact_cfg = club_cfg.get("contact") or {}
    contact_attrs = {}
    for key in ("name", "phone", "email", "street", "zip", "city", "internet"):
        if contact_cfg.get(key):
            contact_attrs[key] = fmt_text(str(contact_cfg[key]))
    region_val = contact_cfg.get("region") or club_cfg.get("region")
    if region_val and contact_attrs.get("city"):
        contact_attrs["state"] = fmt_text(str(region_val))
    if contact_attrs:
        ET.SubElement(club_node, "CONTACT", **contact_attrs)

    return club_node, action_label


def age_matches_group(age: int, agemin: int | None, agemax: int | None) -> bool:
    if agemin is not None and age < agemin:
        return False
    if agemax is not None and age > agemax:
        return False
    return True


def find_individual_event(
    events: list[dict],
    gender: str,
    distance: str,
    stroke: str,
    age_matching: str,
    athlete_age: int | None,
    category_rule: dict | None,
) -> dict | None:
    """Dopasowuje konkurencję indywidualną zgodnie z wybraną polityką wiekową."""
    candidates = [
        ev
        for ev in events
        if ev["gender"] == gender and ev["distance"] == distance and ev["stroke"] == stroke
    ]
    if not candidates:
        return None

    if age_matching == "open":
        for ev in candidates:
            if any(ag["agemin"] is None and ag["agemax"] is None for ag in ev["agegroups"]):
                return ev
        return candidates[0]

    if age_matching == "csv_column" and category_rule:
        req_min = category_rule.get("agemin")
        req_max = category_rule.get("agemax")
        for ev in candidates:
            for ag in ev["agegroups"]:
                if ag["agemin"] == req_min and ag["agemax"] == req_max:
                    return ev
        for ev in candidates:
            for ag in ev["agegroups"]:
                if (req_max is not None and ag["agemax"] == req_max) or (
                    req_min is not None and ag["agemin"] == req_min
                ):
                    return ev
        return None

    if age_matching == "auto" and athlete_age is not None:
        for ev in candidates:
            if any(
                age_matches_group(athlete_age, ag["agemin"], ag["agemax"])
                for ag in ev["agegroups"]
            ):
                return ev
        return None

    return candidates[0]


def resolve_birthdate(
    birth_year: int | None,
    meet_year: int,
    policy: str,
    matched_event: dict | None,
    category_rule: dict | None,
) -> str | None:
    """Wyznacza atrybut birthdate zgodnie z polityką i widełkami konkurencji."""
    if policy == "omit" or birth_year is None:
        return None

    if policy == "real_year":
        return f"{birth_year}-01-01"

    # policy == "clamp_to_event"
    age = meet_year - birth_year
    min_age = None
    max_age = None

    if category_rule:
        min_age = category_rule.get("clamp_min_age", category_rule.get("agemin"))
        max_age = category_rule.get("agemax")
    elif matched_event and matched_event["agegroups"]:
        min_age = matched_event["agegroups"][0]["agemin"]
        max_age = matched_event["agegroups"][0]["agemax"]

    if min_age is not None and age < min_age:
        if category_rule and category_rule.get("omit_if_too_young"):
            return None
        age = min_age

    if max_age is not None and age > max_age:
        age = max_age

    safe_year = meet_year - age
    return f"{safe_year}-01-01"


def detect_event_slot_numbers(row: dict) -> list[int]:
    """Wykrywa numery kolumn konkurencji w CSV (Konkurencja 1, Konkurencja 2, ...)."""
    slots = set()
    for key in row.keys():
        if not key:
            continue
        norm = normalize_column_name(key)
        match = re.match(r"^konkurencja(\d+)$", norm)
        if match:
            slots.add(int(match.group(1)))
    return sorted(slots) if slots else [1, 2]


def run_validation(stats: dict, validation_cfg: dict) -> list[str]:
    """Sprawdza limity kadrowe i startowe zdefiniowane w sekcji 'validation'."""
    issues = []

    checks = [
        ("min_male", stats["male"], "<", "Za mało mężczyzn"),
        ("max_male", stats["male"], ">", "Za dużo mężczyzn"),
        ("min_female", stats["female"], "<", "Za mało kobiet"),
        ("max_female", stats["female"], ">", "Za dużo kobiet"),
        (
            "max_athletes_with_multiple_entries",
            stats["multi_entry_athletes"],
            ">",
            "Przekroczono łączny limit osób startujących w więcej niż 1 konkurencji",
        ),
        (
            "max_athletes_with_multiple_entries_male",
            stats["multi_entry_male"],
            ">",
            "Przekroczono limit mężczyzn startujących w więcej niż 1 konkurencji",
        ),
        (
            "max_athletes_with_multiple_entries_female",
            stats["multi_entry_female"],
            ">",
            "Przekroczono limit kobiet startujących w więcej niż 1 konkurencji",
        ),
    ]

    for key, actual, op, label in checks:
        limit = validation_cfg.get(key)
        if limit is None:
            continue
        if (op == "<" and actual < limit) or (op == ">" and actual > limit):
            issues.append(f"{label}: jest {actual}, limit z konfiguracji: {limit}.")

    min_entries = validation_cfg.get("min_entries_per_athlete")
    max_entries = validation_cfg.get("max_entries_per_athlete")
    for athlete_name, count in stats["entries_per_athlete"]:
        if min_entries is not None and count < min_entries:
            issues.append(
                f"Zawodnik {athlete_name} ma {count} start(ów) — minimum to {min_entries}."
            )
        if max_entries is not None and count > max_entries:
            issues.append(
                f"Zawodnik {athlete_name} ma {count} start(ów) — maksimum to {max_entries}."
            )

    return issues


def build_lenex(config: dict, invite_path: Path, csv_path: Path, output_path: Path) -> None:
    root = load_invite_xml(invite_path)
    meet_year = extract_meet_year(root)
    individual_events, relay_events = index_events(root)

    # Własny znacznik generatora (bez naruszania znaków towarowych innych programów)
    for existing_ctor in list(root.findall("CONSTRUCTOR")):
        root.remove(existing_ctor)
    ctor = ET.Element("CONSTRUCTOR", name="LenexEntryGenerator", version="1.1.0")
    root.insert(0, ctor)

    meet = root.find("MEETS/MEET")
    if meet is None:
        raise ValueError("Plik zaproszenia nie zawiera wymaganej sekcji MEETS/MEET.")

    clubs_node = meet.find("CLUBS")
    if clubs_node is None:
        clubs_node = ET.SubElement(meet, "CLUBS")

    club_cfg = config["club"]
    settings = config["settings"]
    strip_pl = bool(settings.get("strip_polish_chars", False))
    fmt_text = strip_polish_chars if strip_pl else (lambda x: x)
    club_mode = settings.get("club_mode", "update_or_create")

    club_node, club_action = resolve_club_node(clubs_node, club_cfg, club_mode, fmt_text)

    athletes_node = ET.SubElement(club_node, "ATHLETES")
    relays_node = ET.SubElement(club_node, "RELAYS")

    rows = read_csv_rows(csv_path)
    age_matching = settings.get("age_matching", "open")
    birthdate_policy = settings.get("birthdate_policy", "real_year")
    ignore_dups = bool(settings.get("ignore_duplicate_events", True))
    cat_mapping = settings.get("category_mapping")

    stats = {
        "male": 0,
        "female": 0,
        "entries_per_athlete": [],
        "multi_entry_athletes": 0,
        "multi_entry_male": 0,
        "multi_entry_female": 0,
        "skipped_events": [],
    }

    athlete_id = 1
    for row in rows:
        firstname = fmt_text(get_csv_value(row, "Imię", "Imie"))
        lastname = fmt_text(get_csv_value(row, "Nazwisko"))
        if not firstname and not lastname:
            continue

        gender_raw = get_csv_value(row, "Płeć", "Plec").lower()
        gender = "F" if ("kobiet" in gender_raw or gender_raw.startswith(("k", "f"))) else "M"
        if gender == "F":
            stats["female"] += 1
        else:
            stats["male"] += 1

        birth_year_raw = get_csv_value(row, "Rok urodzenia")
        birth_year = int(birth_year_raw) if birth_year_raw.isdigit() else None
        athlete_age = (meet_year - birth_year) if birth_year else None

        category_rule = None
        if age_matching == "csv_column" and cat_mapping:
            col_val = get_csv_value(row, cat_mapping["column"])
            for rule_key, rule_val in cat_mapping["rules"].items():
                if rule_key.strip().lower() == col_val.strip().lower():
                    category_rule = rule_val
                    break

        slots = detect_event_slot_numbers(row)
        matched_entries = []
        seen_event_ids = set()

        for slot in slots:
            konk = get_csv_value(row, f"Konkurencja {slot}")
            czas = get_csv_value(
                row,
                f"Czas przewidywany w konkurencji {slot}",
                f"Czas {slot}",
            )
            if not konk or konk.lower() == "brak":
                continue

            dist, stroke = parse_event_name(konk)
            ev = find_individual_event(
                individual_events,
                gender,
                dist,
                stroke,
                age_matching,
                athlete_age,
                category_rule,
            )
            if ev is None:
                stats["skipped_events"].append(f"{firstname} {lastname}: brak '{konk}' w zaproszeniu")
                continue

            if ignore_dups and ev["eventid"] in seen_event_ids:
                continue

            seen_event_ids.add(ev["eventid"])
            matched_entries.append((ev, smart_normalize_time(czas)))

        first_event = matched_entries[0][0] if matched_entries else None
        birthdate = resolve_birthdate(
            birth_year, meet_year, birthdate_policy, first_event, category_rule
        )

        athlete_attrs = {
            "lastname": lastname,
            "firstname": firstname,
            "gender": gender,
            "athleteid": str(athlete_id),
        }
        if birthdate:
            athlete_attrs["birthdate"] = birthdate

        athlete_el = ET.SubElement(athletes_node, "ATHLETE", **athlete_attrs)
        if matched_entries:
            entries_el = ET.SubElement(athlete_el, "ENTRIES")
            for ev, norm_time in matched_entries:
                entry_el = ET.SubElement(entries_el, "ENTRY", eventid=ev["eventid"])
                if norm_time:
                    entry_el.set("entrytime", norm_time)

        entry_count = len(matched_entries)
        stats["entries_per_athlete"].append((f"{firstname} {lastname}", entry_count))
        if entry_count > 1:
            stats["multi_entry_athletes"] += 1
            if gender == "F":
                stats["multi_entry_female"] += 1
            else:
                stats["multi_entry_male"] += 1
        athlete_id += 1

    # Generowanie sztafet z konfiguracji JSON
    relay_id = 1
    relays_added = 0
    for rel_cfg in config.get("relays", []):
        if not rel_cfg.get("enabled", True):
            continue

        req_gender = str(rel_cfg["gender"]).upper()
        req_dist = str(rel_cfg["distance"])
        req_stroke = str(rel_cfg["stroke"]).upper()
        req_count = int(rel_cfg.get("relaycount", 4))
        req_min = rel_cfg.get("agemin")
        req_max = rel_cfg.get("agemax")

        matching_relays = [
            ev
            for ev in relay_events
            if ev["gender"] == req_gender
            and ev["distance"] == req_dist
            and ev["stroke"] == req_stroke
            and ev["relaycount"] == req_count
            and (
                (req_min is None and req_max is None)
                or any(
                    ag["agemin"] == req_min and ag["agemax"] == req_max
                    for ag in ev["agegroups"]
                )
            )
        ]

        for ev in matching_relays:
            for team_number, raw_time in enumerate(rel_cfg.get("times", []), start=1):
                relay_el = ET.SubElement(
                    relays_node,
                    "RELAY",
                    gender=ev["gender"],
                    number=str(team_number),
                    relayid=str(relay_id),
                )
                rel_entries = ET.SubElement(relay_el, "ENTRIES")
                rel_entry = ET.SubElement(rel_entries, "ENTRY", eventid=ev["eventid"])
                norm_time = smart_normalize_time(raw_time)
                if norm_time:
                    rel_entry.set("entrytime", norm_time)
                relay_id += 1
                relays_added += 1

    # Raport i walidacja limitów
    print(f"Podsumowanie ({config.get('preset_name', club_cfg['name'])}):")
    print(f"  Klub: {club_cfg['name']} ({club_action})")
    print(f"  Zawodnicy: {stats['male'] + stats['female']} (M: {stats['male']}, K: {stats['female']})")
    print(
        f"  Startujący 2+ razy: {stats['multi_entry_athletes']} "
        f"(M: {stats['multi_entry_male']}, K: {stats['multi_entry_female']})"
    )
    print(f"  Dodane sztafety: {relays_added}")
    if stats["skipped_events"]:
        print("  Pominięte konkurencje:")
        for msg in stats["skipped_events"]:
            print(f"    - {msg}")

    validation_cfg = config.get("validation", {})
    issues = run_validation(stats, validation_cfg)
    if issues:
        prefix = "BŁĄD WALIDACJI" if validation_cfg.get("strict") else "OSTRZEŻENIE WALIDACJI"
        print(f"\n[{prefix}] Wykryto niezgodności z limitami:")
        for issue in issues:
            print(f"  ! {issue}")
        if validation_cfg.get("strict"):
            print("Zapis zablokowany (validation.strict = true).", file=sys.stderr)
            sys.exit(2)

    print("Uwaga: Składy osobowe sztafet nie są walidowane przez skrypt — zweryfikuj je w edytorze.")

    if hasattr(ET, "indent"):
        ET.indent(root, space="  ")

    output_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    output_xml = output_xml.replace(
        b"version='1.0' encoding='utf-8'", b'version="1.0" encoding="UTF-8"'
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("entries.lef", output_xml)

    print(f"\nGotowe! Zapisano plik zgłoszeniowy: {output_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generator plików zgłoszeniowych LENEX (.lxf) z pliku CSV i konfiguracji JSON."
    )
    parser.add_argument("-c", "--config", required=True, type=Path, help="Ścieżka do pliku JSON z konfiguracją klubu.")
    parser.add_argument("-i", "--invite", required=True, type=Path, help="Ścieżka do zaproszenia (.lxf lub .lef).")
    parser.add_argument("-s", "--csv", required=True, type=Path, help="Ścieżka do pliku CSV ze zgłoszeniami.")
    parser.add_argument("-o", "--output", type=Path, help="Ścieżka wyjściowego pliku .lxf (opcjonalna).")
    parser.add_argument("--age-matching", choices=sorted(ALLOWED_AGE_MATCHING), help="Nadpisz settings.age_matching.")
    parser.add_argument("--birthdate-policy", choices=sorted(ALLOWED_BIRTHDATE_POLICY), help="Nadpisz settings.birthdate_policy.")
    parser.add_argument("--club-mode", choices=sorted(ALLOWED_CLUB_MODES), help="Nadpisz settings.club_mode.")
    parser.add_argument("--strip-polish", action="store_true", help="Wymuś usunięcie polskich znaków.")
    parser.add_argument("--strict", action="store_true", help="Zablokuj zapis przy błędach walidacji.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        config = load_and_validate_config(args.config)
        if args.age_matching:
            config["settings"]["age_matching"] = args.age_matching
        if args.birthdate_policy:
            config["settings"]["birthdate_policy"] = args.birthdate_policy
        if args.club_mode:
            config["settings"]["club_mode"] = args.club_mode
        if args.strip_polish:
            config["settings"]["strip_polish_chars"] = True
        if args.strict:
            config["validation"]["strict"] = True

        output_path = args.output
        if output_path is None:
            safe_code = re.sub(r"[^A-Za-z0-9_-]", "", config["club"].get("code") or "club")
            output_path = Path(f"{safe_code}_entries.lxf")

        build_lenex(config, args.invite, args.csv, output_path)
    except (
        FileNotFoundError,
        ValueError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
        ET.ParseError,
        DefusedXmlException,
    ) as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()