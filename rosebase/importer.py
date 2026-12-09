"""Voter-file CSV import with column auto-detection.

Massachusetts lists come from different places (town clerks' street lists,
a campaign/party export, etc.) with different headers, so the import page lets
an organizer confirm the column mapping before loading. Re-importing the same
file updates existing voters by voter ID instead of duplicating them.
"""
import csv
import io
import re
from datetime import datetime

from .db import get_db
from .geo import household_key

FIELDS = {
    # field: (label, header aliases — matched after lowercasing/stripping punctuation)
    "state_voter_id": ("Voter ID", ["voter id number", "voter id", "voterid", "state voter id", "sos id", "id number", "voter_id", "registrant id"]),
    "first_name": ("First name", ["first name", "firstname", "first", "fname", "given name"]),
    "middle_name": ("Middle name", ["middle name", "middle", "middlename", "mname"]),
    "last_name": ("Last name", ["last name", "lastname", "last", "lname", "surname"]),
    "suffix": ("Suffix", ["suffix", "title", "name suffix"]),
    "birth_year": ("Date of birth / birth year", ["date of birth", "dob", "birth date", "birthdate", "birth year", "year of birth"]),
    "party": ("Party", ["party affiliation", "party", "party code", "enrollment", "party enrollment", "designation"]),
    "status": ("Voter status", ["voter status", "status"]),
    "street_number": ("Street number", ["residential address street number", "street number", "house number", "street no", "house no", "res street number", "st num"]),
    "street_name": ("Street name", ["residential address street name", "street name", "street", "res street name", "st name"]),
    "unit": ("Apt / unit", ["residential address apartment number", "apartment number", "apt", "unit", "apartment", "apt no", "unit number"]),
    "city": ("City / town", ["city/town", "city town", "residential city", "city", "town", "municipality", "res city"]),
    "zip": ("ZIP", ["residential address zip code", "zip code", "zip", "zipcode", "postal code", "res zip"]),
    "ward": ("Ward", ["ward", "ward number"]),
    "precinct": ("Precinct", ["precinct", "precinct number", "pct"]),
    "phone": ("Phone", ["phone", "phone number", "telephone", "cell", "cell phone", "mobile"]),
    "email": ("Email", ["email", "email address", "e-mail"]),
    "registered_on": ("Registration date", ["date of registration", "registration date", "reg date", "registered"]),
    "lat": ("Latitude", ["latitude", "lat"]),
    "lng": ("Longitude", ["longitude", "lng", "lon", "long"]),
}
FIELD_ORDER = list(FIELDS)


def _norm(h):
    return re.sub(r"[^a-z0-9/ ]+", " ", h.lower()).strip().replace("  ", " ")


def guess_mapping(header_line_or_list):
    headers = header_line_or_list
    if isinstance(headers, str):
        headers = next(csv.reader([headers], delimiter=sniff_delimiter(headers)))
    normed = [_norm(h) for h in headers]
    mapping = {}
    used = set()
    for field, (_label, aliases) in FIELDS.items():
        # exact alias match first, then "header contains alias" for long aliases
        for alias in aliases:
            for i, h in enumerate(normed):
                if i not in used and h == alias:
                    mapping[field] = headers[i]; used.add(i); break
            if field in mapping:
                break
        if field not in mapping:
            for alias in aliases:
                if len(alias) < 5:
                    continue
                for i, h in enumerate(normed):
                    if i not in used and alias in h:
                        mapping[field] = headers[i]; used.add(i); break
                if field in mapping:
                    break
    return mapping


def sniff_delimiter(sample):
    first = sample.splitlines()[0] if sample else ""
    counts = {d: first.count(d) for d in [",", "|", "\t", ";"]}
    return max(counts, key=counts.get) if any(counts.values()) else ","


def _birth_year(s):
    s = (s or "").strip()
    if not s:
        return None
    m = re.search(r"(19|20)\d{2}", s)
    return int(m.group()) if m else None


def _date(s):
    s = (s or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y%m%d", "%m-%d-%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return s or None


def _phone(s):
    digits = re.sub(r"\D", "", s or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else None


def _float(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def clean_row(raw, mapping):
    v = {f: (raw.get(col) or "").strip() for f, col in mapping.items() if col}
    out = {f: v.get(f) or None for f in FIELD_ORDER}
    out["birth_year"] = _birth_year(v.get("birth_year"))
    out["registered_on"] = _date(v.get("registered_on"))
    out["phone"] = _phone(v.get("phone"))
    out["lat"], out["lng"] = _float(v.get("lat")), _float(v.get("lng"))
    for f in ("first_name", "middle_name", "last_name", "street_name", "city"):
        if out[f] and out[f].isupper():
            out[f] = out[f].title()
    if out["party"]:
        out["party"] = out["party"].upper()[:3]
    if out["status"]:
        out["status"] = out["status"].upper()[:1]
    out["household_key"] = household_key(out["street_number"], out["street_name"], out["city"])
    return out


def import_csv(fileobj, mapping, user_id=None, filename=None):
    """fileobj: text stream. Returns stats dict."""
    text = fileobj.read()
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text), delimiter=sniff_delimiter(text[:5000]))
    db = get_db()
    stats = {"rows": 0, "inserted": 0, "updated": 0, "skipped": 0}
    cols = FIELD_ORDER + ["household_key"]
    # Keep existing lat/lng/phone when the new file has blanks.
    keep_if_blank = {"lat", "lng", "phone", "email"}
    sets = ", ".join(
        f"{c} = COALESCE(excluded.{c}, voters.{c})" if c in keep_if_blank else f"{c} = excluded.{c}"
        for c in cols if c != "state_voter_id")
    upsert = (f"INSERT INTO voters ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
              f"ON CONFLICT(state_voter_id) DO UPDATE SET {sets}, updated_at = datetime('now')")
    plain = f"INSERT INTO voters ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    for raw in reader:
        stats["rows"] += 1
        row = clean_row(raw, mapping)
        if not (row["last_name"] or row["first_name"]):
            stats["skipped"] += 1
            continue
        values = [row[c] for c in cols]
        if row["state_voter_id"]:
            existed = db.execute("SELECT 1 FROM voters WHERE state_voter_id = ?", (row["state_voter_id"],)).fetchone()
            db.execute(upsert, values)
            stats["updated" if existed else "inserted"] += 1
        else:
            db.execute(plain, values)
            stats["inserted"] += 1
    db.execute("INSERT INTO imports (filename, rows_in, inserted, updated, skipped, user_id) VALUES (?,?,?,?,?,?)",
               (filename, stats["rows"], stats["inserted"], stats["updated"], stats["skipped"], user_id))
    db.commit()
    return stats


HISTORY_FIELDS = {
    "state_voter_id": ["voter id number", "voter id", "voterid", "id number", "voter_id"],
    "election_date": ["election date", "date of election", "date"],
    "election_type": ["election type", "type", "election"],
    "party_ballot": ["party", "ballot party", "party voted"],
}


def import_history(fileobj):
    """CSV with one row per voter per election: voter id, election date, type, party ballot."""
    text = fileobj.read()
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text), delimiter=sniff_delimiter(text[:5000]))
    normed = {_norm(h): h for h in (reader.fieldnames or [])}
    col = {}
    for f, aliases in HISTORY_FIELDS.items():
        col[f] = next((normed[a] for a in aliases if a in normed), None)
    if not col["state_voter_id"] or not col["election_date"]:
        raise ValueError("History file needs a voter ID column and an election date column.")
    db = get_db()
    ids = dict(db.execute("SELECT state_voter_id, id FROM voters WHERE state_voter_id IS NOT NULL").fetchall())
    n = missing = 0
    for raw in reader:
        vid = ids.get((raw.get(col["state_voter_id"]) or "").strip())
        if not vid:
            missing += 1
            continue
        db.execute(
            "INSERT OR REPLACE INTO vote_history (voter_id, election_date, election_type, party_ballot) VALUES (?,?,?,?)",
            (vid, _date(raw.get(col["election_date"])),
             (raw.get(col["election_type"]) or "").strip() or None if col["election_type"] else None,
             (raw.get(col["party_ballot"]) or "").strip() or None if col["party_ballot"] else None))
        n += 1
    db.commit()
    return {"loaded": n, "unmatched": missing}
