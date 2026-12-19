"""Shared voter search used by the search page and when building lists."""
from datetime import date

from .db import query
from .geo import bbox, in_turf, polygon_rings

FILTER_KEYS = ["q", "city", "ward", "precinct", "zip", "party", "status", "tag", "exclude_tag",
               "min_age", "max_age", "voted_in", "min_votes", "has_phone", "geocoded",
               "contact", "turf_id", "support", "demo"]


def filters_from(args):
    f = {}
    for k in FILTER_KEYS:
        if k == "party":
            vals = [p for p in args.getlist("party") if p] if hasattr(args, "getlist") else args.get("party") or []
            if vals:
                f["party"] = vals
        else:
            v = args.get(k)
            if v not in (None, ""):
                f[k] = v.strip() if isinstance(v, str) else v
    return f


def build_where(f, for_list=False):
    where, args = [], []
    if f.get("q"):
        for term in f["q"].split():
            where.append("(v.first_name LIKE ? OR v.last_name LIKE ? OR v.street_name LIKE ? "
                         "OR v.state_voter_id = ? OR v.phone LIKE ?)")
            args += [f"{term}%", f"{term}%", f"%{term}%", term, f"%{term}%"]
    for k in ("city", "ward", "precinct", "zip", "status"):
        if f.get(k):
            where.append(f"v.{k} = ? COLLATE NOCASE")
            args.append(f[k])
    if f.get("party"):
        where.append(f"v.party IN ({','.join('?' * len(f['party']))})")
        args += list(f["party"])
    if f.get("tag"):
        where.append("EXISTS (SELECT 1 FROM voter_tags t WHERE t.voter_id = v.id AND t.tag_id = ?)")
        args.append(int(f["tag"]))
    if f.get("exclude_tag"):
        where.append("NOT EXISTS (SELECT 1 FROM voter_tags t WHERE t.voter_id = v.id AND t.tag_id = ?)")
        args.append(int(f["exclude_tag"]))
    year = date.today().year
    if f.get("min_age"):
        where.append("v.birth_year <= ?"); args.append(year - int(f["min_age"]))
    if f.get("max_age"):
        where.append("v.birth_year >= ?"); args.append(year - int(f["max_age"]))
    if f.get("voted_in"):
        where.append("EXISTS (SELECT 1 FROM vote_history h WHERE h.voter_id = v.id AND h.election_date = ?)")
        args.append(f["voted_in"])
    if f.get("min_votes"):
        where.append("(SELECT COUNT(*) FROM vote_history h WHERE h.voter_id = v.id "
                     "AND h.election_date >= date('now','-6 years')) >= ?")
        args.append(int(f["min_votes"]))
    if f.get("has_phone") == "1":
        where.append("v.phone IS NOT NULL")
    if f.get("geocoded") == "1":
        where.append("v.lat IS NOT NULL")
    c = f.get("contact")
    if c == "never":
        where.append("NOT EXISTS (SELECT 1 FROM contact_attempts a WHERE a.voter_id = v.id)")
    elif c == "no_convo":
        where.append("NOT EXISTS (SELECT 1 FROM contact_attempts a WHERE a.voter_id = v.id AND a.result = 'contacted')")
    elif c == "convo":
        where.append("EXISTS (SELECT 1 FROM contact_attempts a WHERE a.voter_id = v.id AND a.result = 'contacted')")
    if f.get("support"):
        # latest answer to any question whose prompt mentions support, e.g. "Support level (1-5)"
        where.append("""EXISTS (SELECT 1 FROM survey_responses r JOIN contact_attempts a ON a.id = r.attempt_id
                        JOIN survey_questions q ON q.id = r.question_id
                        WHERE a.voter_id = v.id AND q.kind = 'scale' AND r.answer IN (%s))"""
                     % ",".join("?" * len(f["support"].split(","))))
        args += f["support"].split(",")
    if f.get("demo") in ("0", "1"):
        where.append("v.is_demo = ?"); args.append(int(f["demo"]))
    if for_list:
        where.append("v.do_not_contact = 0")
    if f.get("turf_id"):
        turf = query("SELECT geojson FROM turfs WHERE id = ?", (int(f["turf_id"]),), one=True)
        if turf:
            x0, y0, x1, y1 = bbox(polygon_rings(turf["geojson"]))
            where.append("v.lat BETWEEN ? AND ? AND v.lng BETWEEN ? AND ?")
            args += [y0, y1, x0, x1]
    return (" WHERE " + " AND ".join(where)) if where else "", args


def search(f, limit=100, offset=0, for_list=False):
    """Returns (rows, total). Turf filtering is exact (point-in-polygon) after the bbox prefilter."""
    where, args = build_where(f, for_list)
    sql = f"SELECT v.* FROM voters v{where} ORDER BY v.last_name, v.first_name"
    if f.get("turf_id"):
        turf = query("SELECT geojson FROM turfs WHERE id = ?", (int(f["turf_id"]),), one=True)
        rows = query(sql, args)
        if turf:
            rings = polygon_rings(turf["geojson"])
            rows = [r for r in rows if in_turf(r["lng"], r["lat"], rings)]
        total = len(rows)
        return (rows if limit is None else rows[offset:offset + limit]), total
    total = query(f"SELECT COUNT(*) AS n FROM voters v{where}", args, one=True)["n"]
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        args = args + [limit, offset]
    return query(sql, args), total
