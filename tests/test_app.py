import io
import re
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from massaction import create_app
from massaction.db import execute, init_db, query
from massaction.geo import point_in_polygon, walk_order
from massaction.importer import guess_mapping, import_csv
from massaction.demo import clear, counts, generate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.sqlite3"),
                      "SESSION_COOKIE_SECURE": False})
    with app.app_context():
        init_db()
        for name, email, role in [("Ada Admin", "admin@x.org", "admin"), ("Olu Organizer", "org@x.org", "organizer"),
                                  ("Val Volunteer", "vol@x.org", "volunteer"), ("Pat Other", "pat@x.org", "volunteer")]:
            execute("INSERT INTO users (name, email, password_hash, role, signed_agreement_at) VALUES (?,?,?,?, datetime('now'))",
                    (name, email, generate_password_hash("password123"), role))
        res = generate(600, ["Worcester"], history=True, seed=7)
        assert res["voters"] == 600
    return app


def client_for(app, email):
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as s:
        token = s["_csrf"]
    r = c.post("/login", data={"email": email, "password": "password123", "_csrf": token})
    assert r.status_code == 302, r.data
    c.token = token
    return c


def post(c, url, data=None, **kw):
    data = dict(data or {}, _csrf=c.token)
    return c.post(url, data=data, **kw)


def test_mapping_guess():
    m = guess_mapping("Voter ID Number,First Name,Last Name,Residential Address Street Number,"
                      "Residential Address Street Name,Residential Address Apartment Number,City/Town,Ward,Precinct")
    assert m["state_voter_id"] == "Voter ID Number"
    assert m["street_number"] == "Residential Address Street Number"
    assert m["unit"] == "Residential Address Apartment Number"
    assert m["city"] == "City/Town"


def test_reimport_updates_not_duplicates(app, tmp_path):
    with app.app_context():
        vid = query("SELECT state_voter_id FROM voters LIMIT 1", one=True)[0]
        csvtext = f"Voter ID Number,First Name,Last Name,City/Town\n{vid},Changed,Name,Worcester\n"
        stats = import_csv(io.StringIO(csvtext), guess_mapping(csvtext.splitlines()[0]))
        assert stats == {"rows": 1, "inserted": 0, "updated": 1, "skipped": 0}
        assert query("SELECT COUNT(*) n FROM voters", one=True)["n"] == 600
        v = query("SELECT * FROM voters WHERE state_voter_id = ?", (vid,), one=True)
        assert v["first_name"] == "Changed" and v["lat"] is not None  # coords kept


def test_geo_helpers():
    sq = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
    assert point_in_polygon(0.5, 0.5, sq) and not point_in_polygon(1.5, 0.5, sq)
    vs = [dict(street_name="A St", city="W", street_number=str(n), unit=None, last_name="x", lat=1, lng=1)
          for n in (2, 1, 4, 3)]
    assert [v["street_number"] for v in walk_order(vs)] == ["1", "3", "4", "2"]


def test_csrf_required(app):
    c = client_for(app, "org@x.org")
    assert c.post("/lists/new", data={"kind": "canvass"}).status_code == 400


def test_all_pages_render(app):
    c = client_for(app, "admin@x.org")
    for url in ["/", "/voters", "/voters?city=Worcester", "/voters/1", "/lists", "/turf", "/events",
                "/people", "/surveys", "/reports", "/audit", "/import", "/tags",
                "/manifest.webmanifest", "/sw.js", "/more", "/demo", "/settings", "/voters?demo=1&ward=3"]:
        r = c.get(url)
        assert r.status_code == 200, (url, r.status_code)


def test_canvass_flow(app):
    org = client_for(app, "org@x.org")
    post(org, "/surveys", {"name": "Rent survey"})
    sid = 1
    # turf around part of the demo area
    poly = {"type": "Polygon", "coordinates": [[[-71.84, 42.24], [-71.80, 42.24], [-71.80, 42.27],
                                                [-71.84, 42.27], [-71.84, 42.24]]]}
    r = org.post("/api/turf", json={"name": "Main South A", "geojson": poly}, headers={"X-CSRF-Token": org.token})
    assert r.status_code == 200 and r.json["voters"] > 0
    tid = r.json["id"]
    r = post(org, "/lists/new", {"name": "Sat doors", "kind": "canvass", "survey_id": sid, "turf_id": tid,
                                 "party": "D", "split": "1"})
    assert r.status_code == 302
    lid = int(re.search(r"/lists/(\d+)", r.location).group(1))
    post(org, f"/lists/{lid}/update", {"action": "assign", "user_id": 3})

    vol = client_for(app, "vol@x.org")
    assert vol.get("/").status_code == 200 and b"Sat doors" in vol.get("/").data
    pk = vol.get(f"/api/lists/{lid}/packet").json
    assert pk["households"] and pk["survey"]["questions"]
    v = pk["households"][0]["voters"][0]
    qid = pk["survey"]["questions"][0]["id"]
    attempt = {"client_uuid": "u-1", "list_id": lid, "voter_id": v["id"], "result": "contacted",
               "answers": {str(qid): "1"}, "notes": "great talk"}
    for _ in range(2):  # resend = idempotent
        r = vol.post("/api/sync", json={"attempts": [attempt]}, headers={"X-CSRF-Token": vol.token})
        assert r.json["accepted"] == ["u-1"]
    with app.app_context():
        assert query("SELECT COUNT(*) n FROM contact_attempts", one=True)["n"] == 1
        assert query("SELECT answer FROM survey_responses", one=True)["answer"] == "1"
    # volunteer can open their voter, but not others / not organizer pages
    assert vol.get(f"/voters/{v['id']}").status_code == 200
    assert vol.get("/voters").status_code == 403
    other = client_for(app, "pat@x.org")
    assert other.get(f"/api/lists/{lid}/packet").status_code == 403
    assert other.get(f"/voters/{v['id']}").status_code == 403
    # supporter filter finds them
    assert b"1 voters match" in org.get("/voters?support=1,2").data
    assert org.get(f"/lists/{lid}").status_code == 200
    assert org.get(f"/lists/{lid}/print").status_code == 200
    assert org.get(f"/canvass/{lid}").status_code == 200


def test_split_packets(app):
    org = client_for(app, "org@x.org")
    r = post(org, "/lists/new", {"name": "Big", "kind": "canvass", "city": "Worcester", "split": "3"},
             follow_redirects=True)
    assert r.status_code == 200
    with app.app_context():
        rows = query("SELECT name, (SELECT COUNT(*) FROM list_members m WHERE m.list_id = l.id) n FROM lists l")
        assert len(rows) == 3 and sum(r["n"] for r in rows) == 600
        # no household split across packets
        dup = query("""SELECT v.household_key FROM list_members m JOIN voters v ON v.id = m.voter_id
                       GROUP BY v.household_key HAVING COUNT(DISTINCT m.list_id) > 1""")
        assert not dup


def test_phonebank_claims(app):
    org = client_for(app, "org@x.org")
    r = post(org, "/lists/new", {"name": "Calls", "kind": "phone", "city": "Worcester"})
    lid = int(re.search(r"/lists/(\d+)", r.location).group(1))
    for uid in (3, 4):
        post(org, f"/lists/{lid}/update", {"action": "assign", "user_id": uid})
    a, b = client_for(app, "vol@x.org"), client_for(app, "pat@x.org")
    pa, pb = a.get(f"/call/{lid}").data, b.get(f"/call/{lid}").data
    va = int(re.search(rb"/call/\d+/(\d+)", pa).group(1))
    vb = int(re.search(rb"/call/\d+/(\d+)", pb).group(1))
    assert va != vb  # two callers never get the same person
    post(a, f"/call/{lid}/{va}", {"result": "wrong_number", "client_uuid": "p1"})
    with app.app_context():
        assert query("SELECT phone FROM voters WHERE id = ?", (va,), one=True)["phone"] is None
        assert query("SELECT done FROM list_members WHERE list_id=? AND voter_id=?", (lid, va), one=True)["done"] == 1
    # text list builds sms link
    r = post(org, "/lists/new", {"name": "Texts", "kind": "text", "city": "Worcester"})
    tl = int(re.search(r"/lists/(\d+)", r.location).group(1))
    assert b"sms:+1" in org.get(f"/call/{tl}").data


def test_events(app):
    org = client_for(app, "org@x.org")
    post(org, "/events/new", {"title": "Canvass", "kind": "canvass", "starts_at": "2099-01-01T10:00",
                              "ends_at": "2099-01-01T13:00", "capacity": "1"})
    vol, pat = client_for(app, "vol@x.org"), client_for(app, "pat@x.org")
    post(vol, "/events/1/signup")
    r = post(pat, "/events/1/signup", follow_redirects=True)
    assert b"full" in r.data
    assert b"Val Volunteer" in org.get("/events/1").data


def test_volunteer_must_sign_agreement(app):
    with app.app_context():
        execute("UPDATE users SET signed_agreement_at = NULL WHERE email = 'vol@x.org'")
    c = client_for(app, "vol@x.org")
    assert "/agreement" in c.get("/").location


def test_demo_generate_and_clear(app):
    org = client_for(app, "admin@x.org")
    with app.app_context():
        # a real voter that must survive clearing
        execute("INSERT INTO voters (state_voter_id, first_name, last_name, city) VALUES ('REAL1','Real','Person','Worcester')")
        before = counts()
        assert before["voters"] == 600 and before["real_voters"] == 1
        # fictional phone range only
        bad = query("SELECT COUNT(*) n FROM voters WHERE is_demo = 1 AND phone IS NOT NULL "
                    "AND substr(phone, 4, 5) NOT BETWEEN '55501' AND '55501~'", one=True)["n"]
        assert bad == 0
        assert query("SELECT COUNT(*) n FROM vote_history", one=True)["n"] > 0
    r = post(org, "/demo", {"voters": "300", "towns": ["Fitchburg", "Gardner"], "history": "1", "activity": "1"},
             follow_redirects=True)
    assert b"Created 300 fake voters" in r.data
    assert b"DEMO" in org.get("/voters?city=Fitchburg").data
    rep = org.get("/reports").data
    assert b"Would you come to a tenant meeting?" in rep
    with app.app_context():
        assert counts()["voters"] == 900 and counts()["attempts"] > 0
    r = post(org, "/demo", {"action": "clear"}, follow_redirects=True)
    assert b"Removed 900 demo voters" in r.data
    with app.app_context():
        c = counts()
        assert c["voters"] == 0 and c["users"] == 0 and c["real_voters"] == 1
        assert query("SELECT COUNT(*) n FROM lists", one=True)["n"] == 0
        assert query("SELECT COUNT(*) n FROM surveys WHERE name LIKE '[Demo]%'", one=True)["n"] == 0


def test_demo_page_admin_only(app):
    assert client_for(app, "org@x.org").get("/demo").status_code == 403


def test_theme_setting(app):
    c = client_for(app, "vol@x.org")
    assert b'data-theme="system"' in c.get("/").data
    r = post(c, "/settings", {"action": "display", "theme": "dark", "text_size": "large"})
    assert "ma_theme=dark" in r.headers.get("Set-Cookie", "")
    page = c.get("/").data
    assert b'data-theme="dark"' in page and b'data-text="large"' in page
    # sign-in page remembers the device's choice
    c.post("/logout", data={"_csrf": c.token})
    assert b'data-theme="dark"' in c.get("/login").data


def test_migration_adds_columns(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, phone TEXT, "
                "password_hash TEXT, role TEXT, active INTEGER, signed_agreement_at TEXT, created_at TEXT, last_login_at TEXT)")
    old.execute("CREATE TABLE voters (id INTEGER PRIMARY KEY, state_voter_id TEXT UNIQUE, first_name TEXT, "
                "last_name TEXT, household_key TEXT, lat REAL, lng REAL, city TEXT, ward TEXT, precinct TEXT)")
    old.commit(); old.close()
    app = create_app({"TESTING": True, "DATABASE": str(path)})
    with app.app_context():
        init_db()
        cols = {r["name"] for r in query("PRAGMA table_info(users)")}
        assert {"theme", "text_size"} <= cols
        assert "is_demo" in {r["name"] for r in query("PRAGMA table_info(voters)")}
