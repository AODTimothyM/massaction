"""Fake voter data for testing, training and demos.

Everything made here is marked (voters.is_demo = 1, demo accounts use the reserved
@demo.invalid domain, the survey is named "[Demo] …") so it can be removed in one
step without touching real voters.

Names are random combinations, house numbers and placement are invented, and phone
numbers use the 555-0100–0199 range set aside for fiction, so a volunteer practising
with demo data can never reach a real person.
"""
import json
import math
import random
from datetime import date, datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from .db import get_db
from .geo import household_key, walk_order

# Approximate town centres. (name, lat, lng, area code, zip, wards, precincts per ward)
TOWNS = {
    "Worcester": (42.2626, -71.8023, "508", "01610", 10, 5),
    "Fitchburg": (42.5834, -71.8023, "978", "01420", 6, 2),
    "Leominster": (42.5251, -71.7598, "978", "01453", 6, 2),
    "Gardner": (42.5751, -71.9981, "978", "01440", 5, 2),
    "Marlborough": (42.3459, -71.5523, "508", "01752", 7, 2),
    "Shrewsbury": (42.2959, -71.7128, "508", "01545", 0, 12),
    "Westborough": (42.2695, -71.6162, "508", "01581", 0, 4),
    "Auburn": (42.1945, -71.8356, "508", "01501", 0, 5),
    "Holden": (42.3518, -71.8634, "508", "01520", 0, 4),
    "Clinton": (42.4168, -71.6829, "978", "01510", 0, 3),
    "Southbridge": (42.0751, -72.0334, "508", "01550", 0, 6),
    "Webster": (42.0501, -71.8801, "508", "01570", 0, 4),
}

FIRST = """Aaliyah Abdi Adriana Aisha Alejandro Alex Amara Ana Andre Angela Ari Ashley Ben Bianca Brandon
Brianna Camila Carlos Carmen Chen Chloe Chris Daniel Danielle Darius David Deja Devon Diego Dmitri Elena
Elijah Emily Emma Eric Esperanza Fatima Felix Gabriel Grace Hannah Hassan Hector Ibrahim Imani Isaac Isabel
Jamal Jasmine Javier Jayden Jenna Jessica Joao Jordan Jose Joseph Juan Julia Kayla Kevin Kim Kofi Kwame
Laura Leah Liam Linh Lucas Luis Maria Mariana Mark Maya Michael Mohamed Nadia Nathan Nia Nicole Noah Olga
Omar Pablo Patrick Paul Priya Rafael Rosa Ryan Sam Samantha Sean Sofia Stephanie Tariq Thanh Thomas Tyler
Uma Valentina Victor Vy Wei William Xavier Yasmin Yusuf Zoe""".split()
LAST = """Adeyemi Alvarez Anderson Asante Barros Bergeron Boateng Brennan Burke Castillo Chen Cruz Desrosiers
Diaz Doherty Dolan Duarte Estrada Ferreira Fitzgerald Flores Gagnon Garcia Gomes Gonzalez Haddad Hernandez
Huynh Ibrahim Jean-Baptiste Johnson Kelly Kowalski LeBlanc Lee Lopez Lynch Martin Martinez Medeiros Mensah
Morales Murphy Nguyen O'Brien O'Connor Okafor Oliveira Ortiz Owusu Patel Pereira Pham Quinn Ramirez Reyes
Rivera Robinson Rodriguez Ryan Santiago Santos Silva Smith Sullivan Thibodeau Torres Tran Vargas Walsh
Williams Wright Yang Zhang""".split()
STREETS = """Main St|Elm St|Pleasant St|Park Ave|Highland St|Maple St|School St|Chestnut St|Water St|Grove St
|Oak St|Cedar St|Church St|Mill St|Spring St|Union St|Prospect St|Summer St|Winter St|Franklin St|Lincoln St
|Washington St|Green St|Hill St|Pine St|Walnut St|Central St|Lake Ave|River St|Myrtle St|Vernon St|Russell St
|Harrison St|Grafton St|Lancaster St|Southgate St|Burncoat St|Hamilton St|Pearl St|Granite St""".replace("\n", "").split("|")
UNITS = ["1", "2", "3", "1L", "1R", "2L", "2R", "3L", "3R", "A", "B"]
# Rough Massachusetts mix: most voters are unenrolled
PARTIES = ["U"] * 58 + ["D"] * 29 + ["R"] * 9 + ["L", "G", "J", "J"]
ELECTIONS = [("2020-11-03", "state", .78), ("2022-11-08", "state", .55), ("2023-11-07", "municipal", .22),
             ("2024-03-05", "primary", .28), ("2024-11-05", "state", .74), ("2025-11-04", "municipal", .24)]
RESULT_MIX = ["contacted"] * 30 + ["not_home"] * 45 + ["refused"] * 8 + ["left_lit"] * 12 + ["moved"] * 3 + ["come_back"] * 2


def _streets_for(rnd, lat, lng, n):
    """Invent n short street segments scattered around a town centre."""
    names = rnd.sample(STREETS, min(n, len(STREETS)))
    out = []
    for name in names:
        r = rnd.uniform(0.002, 0.018)                    # distance from centre (degrees)
        a = rnd.uniform(0, 2 * math.pi)
        cx, cy = lng + r * math.cos(a) * 1.35, lat + r * math.sin(a)
        heading = rnd.choice([0, math.pi / 2]) + rnd.uniform(-.35, .35)
        length = rnd.uniform(0.003, 0.008)
        out.append((name, cx, cy, heading, length))
    return out


def generate(n_voters=1000, towns=("Worcester",), history=True, activity=False, seed=None):
    rnd = random.Random(seed)
    towns = [t for t in towns if t in TOWNS] or ["Worcester"]
    db = get_db()
    start = db.execute("SELECT COUNT(*) FROM voters WHERE is_demo = 1").fetchone()[0]
    per_town = [n_voters // len(towns) + (1 if i < n_voters % len(towns) else 0) for i in range(len(towns))]
    year = date.today().year
    rows, made = [], 0

    for town, count in zip(towns, per_town):
        lat, lng, area, zipc, wards, pcts = TOWNS[town]
        streets = _streets_for(rnd, lat, lng, max(6, min(40, count // 25)))
        house_counter = {s[0]: 1 for s in streets}
        while count > 0:
            name, cx, cy, heading, length = rnd.choice(streets)
            num = house_counter[name]
            house_counter[name] += rnd.choice([1, 2, 2, 3, 4])
            t = (num % 160) / 160 - .5
            side = 1 if num % 2 else -1
            hlat = cy + math.sin(heading) * length * t + math.cos(heading) * 0.00009 * side
            hlng = cx + math.cos(heading) * length * t * 1.35 - math.sin(heading) * 0.00012 * side
            ward = str(rnd.randint(1, wards)) if wards else None
            precinct = str(rnd.randint(1, pcts))
            triple_decker = rnd.random() < (.35 if town in ("Worcester", "Fitchburg") else .12)
            units = rnd.sample(UNITS[:3], 3) if triple_decker else [None]
            for unit in units:
                family = rnd.choice(LAST)
                for _ in range(min(count, rnd.choice([1, 1, 2, 2, 2, 3, 4]))):
                    by = rnd.randint(year - 90, year - 18)
                    phone = f"{area}5550{rnd.randint(100, 199)}" if rnd.random() < .45 else None
                    last = family if rnd.random() < .8 else rnd.choice(LAST)
                    first = rnd.choice(FIRST)
                    rows.append({
                        "state_voter_id": f"DEMO-{town[:3].upper()}-{start + made + 1:06d}",
                        "first_name": first, "last_name": last, "birth_year": by,
                        "party": rnd.choice(PARTIES), "status": "A" if rnd.random() < .93 else "I",
                        "street_number": str(num), "street_name": name, "unit": unit, "city": town,
                        "zip": zipc, "ward": ward, "precinct": precinct, "phone": phone,
                        "registered_on": (date(by + 18, 1, 1) + timedelta(days=rnd.randint(0, 365 * max(1, year - by - 18)))).isoformat(),
                        "lat": round(hlat, 6), "lng": round(hlng, 6),
                        "household_key": household_key(str(num), name, town),
                    })
                    made += 1
                    count -= 1
                if count <= 0:
                    break

    cols = list(rows[0].keys()) if rows else []
    db.executemany(f"INSERT INTO voters ({', '.join(cols)}, is_demo) VALUES ({', '.join('?' * len(cols))}, 1)",
                   [[r[c] for c in cols] for r in rows])
    ids = dict(db.execute("SELECT state_voter_id, id FROM voters WHERE is_demo = 1").fetchall())

    n_hist = 0
    if history:
        hist = []
        for r in rows:
            age = year - r["birth_year"]
            habit = rnd.random() * (1.25 if age > 45 else .9)
            for d, kind, rate in ELECTIONS:
                if date.fromisoformat(d) < date.fromisoformat(r["registered_on"]):
                    continue
                if rnd.random() < rate * habit * 1.2:
                    ballot = r["party"] if kind == "primary" and r["party"] in ("D", "R") else (
                        rnd.choice(["D", "R"]) if kind == "primary" else None)
                    hist.append((ids[r["state_voter_id"]], d, kind, ballot))
        db.executemany("INSERT OR IGNORE INTO vote_history VALUES (?,?,?,?)", hist)
        n_hist = len(hist)

    summary = {"voters": made, "towns": towns, "vote_history_rows": n_hist}
    if activity and rows:
        summary.update(_activity(db, rnd, [ids[r["state_voter_id"]] for r in rows]))
    db.commit()
    return summary


def _activity(db, rnd, voter_ids):
    """Fake volunteers, a demo survey, a walk list and a few weeks of results, so
    Reports, list pages and voter histories have something to show."""
    vols = []
    for name in ["Demo Volunteer Ana", "Demo Volunteer Ben", "Demo Volunteer Chris", "Demo Volunteer Dee"]:
        email = name.lower().replace(" ", ".") + "@demo.invalid"
        row = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row:
            vols.append(row[0])
            continue
        cur = db.execute("INSERT INTO users (name, email, password_hash, role, active, signed_agreement_at) "
                         "VALUES (?,?,?, 'volunteer', 0, datetime('now'))",
                         (name, email, generate_password_hash(rnd.randbytes(16).hex())))
        vols.append(cur.lastrowid)

    sid = db.execute("SELECT id FROM surveys WHERE name = '[Demo] Tenant rights survey'").fetchone()
    if sid:
        sid = sid[0]
    else:
        sid = db.execute("INSERT INTO surveys (name, script, sms_template) VALUES (?,?,?)", (
            "[Demo] Tenant rights survey",
            "Hi, is {first_name} home? I'm {volunteer}, a volunteer with {chapter}. We're talking with "
            "neighbors about rising rents. Has your rent gone up in the last two years?",
            "Hi {first_name}, it's {volunteer} with {chapter}. We're organizing tenants in your neighborhood — "
            "can I tell you about our next meeting? Reply STOP to opt out.")).lastrowid
        db.execute("INSERT INTO survey_questions (survey_id, position, prompt, kind, options) VALUES (?,?,?,?,?)",
                   (sid, 0, "Support level (1 = strong support, 5 = strong oppose)", "scale", "[]"))
        db.execute("INSERT INTO survey_questions (survey_id, position, prompt, kind, options) VALUES (?,?,?,?,?)",
                   (sid, 1, "Would you come to a tenant meeting?", "choice", json.dumps(["Yes", "Maybe", "No"])))
    qs = db.execute("SELECT id, kind FROM survey_questions WHERE survey_id = ? ORDER BY position", (sid,)).fetchall()

    sample = rnd.sample(voter_ids, min(len(voter_ids), 400))
    vrows = db.execute(f"SELECT * FROM voters WHERE id IN ({','.join('?' * len(sample))})", sample).fetchall()
    ordered = walk_order([dict(v) for v in vrows])
    lid = db.execute("INSERT INTO lists (name, kind, survey_id, filters) VALUES (?, 'canvass', ?, '{\"demo\": 1}')",
                     ("[Demo] Practice walk list", sid)).lastrowid
    db.executemany("INSERT INTO list_members (list_id, voter_id, position) VALUES (?,?,?)",
                   [(lid, v["id"], i) for i, v in enumerate(ordered)])
    worked = ordered[: int(len(ordered) * .65)]
    attempts = 0
    now = datetime.now(timezone.utc)
    for v in worked:
        result = rnd.choice(RESULT_MIX)
        when = (now - timedelta(days=rnd.randint(0, 27), hours=rnd.randint(0, 8))).strftime("%Y-%m-%d %H:%M:%S")
        aid = db.execute("""INSERT INTO contact_attempts (voter_id, user_id, list_id, method, result, contacted_at)
                            VALUES (?,?,?, 'door', ?, ?)""", (v["id"], rnd.choice(vols), lid, result, when)).lastrowid
        attempts += 1
        if result == "contacted":
            for q in qs:
                ans = rnd.choice(["1", "1", "2", "2", "2", "3", "3", "4", "5"]) if q["kind"] == "scale" \
                    else rnd.choice(["Yes", "Maybe", "Maybe", "No"])
                db.execute("INSERT INTO survey_responses (attempt_id, question_id, answer) VALUES (?,?,?)",
                           (aid, q["id"], ans))
        db.execute("UPDATE list_members SET done = ? WHERE list_id = ? AND voter_id = ?",
                   (0 if result == "come_back" else 1, lid, v["id"]))
    return {"demo_volunteers": len(vols), "contact_attempts": attempts, "demo_list": "[Demo] Practice walk list"}


def counts():
    db = get_db()
    return {
        "voters": db.execute("SELECT COUNT(*) FROM voters WHERE is_demo = 1").fetchone()[0],
        "real_voters": db.execute("SELECT COUNT(*) FROM voters WHERE is_demo = 0").fetchone()[0],
        "attempts": db.execute("SELECT COUNT(*) FROM contact_attempts a JOIN voters v ON v.id = a.voter_id "
                               "WHERE v.is_demo = 1").fetchone()[0],
        "users": db.execute("SELECT COUNT(*) FROM users WHERE email LIKE '%@demo.invalid'").fetchone()[0],
        "towns": [r[0] for r in db.execute("SELECT DISTINCT city FROM voters WHERE is_demo = 1 ORDER BY city")],
    }


def clear():
    """Delete every demo voter and everything that only existed because of them."""
    db = get_db()
    before = counts()
    # lists made only of demo voters
    db.execute("""DELETE FROM lists WHERE id IN (
                    SELECT m.list_id FROM list_members m JOIN voters v ON v.id = m.voter_id
                    GROUP BY m.list_id HAVING SUM(v.is_demo = 0) = 0)""")
    db.execute("DELETE FROM voters WHERE is_demo = 1")      # cascades history, tags, attempts, responses
    demo_users = "SELECT id FROM users WHERE email LIKE '%@demo.invalid'"
    db.execute(f"UPDATE contact_attempts SET user_id = NULL WHERE user_id IN ({demo_users})")
    db.execute(f"DELETE FROM users WHERE id IN ({demo_users})")
    demo_surveys = "SELECT id FROM surveys WHERE name LIKE '[Demo]%'"
    db.execute(f"UPDATE lists SET survey_id = NULL WHERE survey_id IN ({demo_surveys})")
    db.execute(f"DELETE FROM surveys WHERE id IN ({demo_surveys})")
    db.commit()
    return {"removed_voters": before["voters"], "removed_attempts": before["attempts"],
            "removed_accounts": before["users"]}
