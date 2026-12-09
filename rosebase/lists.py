"""Turf cutting, walk/call/text lists, assignments and list reports."""
import json

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .auth import role_required
from .db import audit, execute, get_db, query
from .geo import polygon_rings, walk_order
from .search import filters_from, search
from .voters import filter_options

bp = Blueprint("lists", __name__)


# ---- turf ---------------------------------------------------------------

@bp.route("/turf")
@role_required("organizer")
def turf_map():
    turfs = query("SELECT id, name, geojson FROM turfs ORDER BY name")
    center = query("SELECT AVG(lat) AS lat, AVG(lng) AS lng FROM voters WHERE lat IS NOT NULL", one=True)
    return render_template("lists/turf.html", turfs=[dict(t) for t in turfs],
                           center=[center["lat"] or 42.2626, center["lng"] or -71.8023])  # Worcester default


@bp.route("/api/turf/points")
@role_required("organizer")
def turf_points():
    """Geocoded households in the visible map area, for drawing turf."""
    try:
        s, w, n, e = (float(request.args[k]) for k in ("s", "w", "n", "e"))
    except (KeyError, ValueError):
        abort(400)
    rows = query("""SELECT household_key, AVG(lat) AS lat, AVG(lng) AS lng, COUNT(*) AS n
                    FROM voters WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?
                    GROUP BY household_key LIMIT 5000""", (s, n, w, e))
    return jsonify([[r["lat"], r["lng"], r["n"]] for r in rows])


@bp.route("/api/turf", methods=["POST"])
@role_required("organizer")
def turf_save():
    data = request.get_json(force=True)
    name = (data.get("name") or "").strip()
    try:
        polygon_rings(data["geojson"])
    except Exception:
        abort(400, "Invalid polygon")
    if not name:
        abort(400, "Name required")
    cur = execute("INSERT INTO turfs (name, geojson, created_by) VALUES (?,?,?)",
                  (name, json.dumps(data["geojson"]), g.user["id"]))
    tid = cur.lastrowid
    _, total = search({"turf_id": tid}, limit=0)
    return jsonify({"id": tid, "name": name, "voters": total})


@bp.route("/api/turf/<int:tid>", methods=["DELETE"])
@role_required("organizer")
def turf_delete(tid):
    execute("UPDATE lists SET turf_id = NULL WHERE turf_id = ?", (tid,))
    execute("DELETE FROM turfs WHERE id = ?", (tid,))
    return jsonify({"ok": True})


# ---- lists --------------------------------------------------------------

@bp.route("/lists")
@role_required("organizer")
def index():
    rows = query("""SELECT l.*, s.name AS survey_name, t.name AS turf_name,
                      (SELECT COUNT(*) FROM list_members m WHERE m.list_id = l.id) AS total,
                      (SELECT COUNT(*) FROM list_members m WHERE m.list_id = l.id AND m.done = 1) AS done,
                      (SELECT GROUP_CONCAT(u.name, ', ') FROM list_assignments a JOIN users u ON u.id = a.user_id
                         WHERE a.list_id = l.id) AS assignees
                    FROM lists l LEFT JOIN surveys s ON s.id = l.survey_id LEFT JOIN turfs t ON t.id = l.turf_id
                    ORDER BY l.status, l.created_at DESC""")
    return render_template("lists/index.html", lists=rows)


def _fill_list(list_id, kind, filters):
    rows, total = search(filters, limit=None, for_list=True)
    if kind == "canvass":
        rows = walk_order([r for r in rows if r["street_name"]])
    elif kind in ("phone", "text"):
        rows = [r for r in rows if r["phone"]]
    db = get_db()
    db.executemany("INSERT OR IGNORE INTO list_members (list_id, voter_id, position) VALUES (?,?,?)",
                   [(list_id, r["id"], i) for i, r in enumerate(rows)])
    db.commit()
    return len(rows)


@bp.route("/lists/new", methods=["POST"])
@role_required("organizer")
def create():
    f = filters_from(request.form)
    kind = request.form.get("kind", "canvass")
    if kind not in ("canvass", "phone", "text"):
        abort(400)
    if kind in ("phone", "text"):
        f["has_phone"] = "1"
    name = request.form.get("name") or f"{kind.title()} list"
    survey_id = request.form.get("survey_id") or None
    cur = execute("INSERT INTO lists (name, kind, survey_id, turf_id, filters, created_by) VALUES (?,?,?,?,?,?)",
                  (name, kind, survey_id, f.get("turf_id"), json.dumps(f), g.user["id"]))
    n = _fill_list(cur.lastrowid, kind, f)
    split = int(request.form.get("split") or 1)
    audit("create_list", f"{cur.lastrowid} {name} ({n} voters)")
    if split > 1 and kind == "canvass":
        made = _split(cur.lastrowid, split)
        flash(f"Created {made} packets from {n} voters.", "ok")
        return redirect(url_for("lists.index"))
    flash(f"Created “{name}” with {n} voters.", "ok")
    return redirect(url_for("lists.detail", lid=cur.lastrowid))


@bp.route("/lists/<int:lid>/split", methods=["POST"])
@role_required("organizer")
def split(lid):
    made = _split(lid, int(request.form.get("parts") or 2))
    flash(f"Split into {made} packets.", "ok")
    return redirect(url_for("lists.index"))


def _split(lid, parts):
    """Cut a walk list into N contiguous packets (one per canvasser/pair). Returns packets made."""
    parent = query("SELECT * FROM lists WHERE id = ?", (lid,), one=True) or abort(404)
    parts = max(2, min(parts, 50))
    assignees = [r["user_id"] for r in query("SELECT user_id FROM list_assignments WHERE list_id = ?", (lid,))]
    members = query("SELECT m.voter_id, v.household_key FROM list_members m JOIN voters v ON v.id = m.voter_id "
                    "WHERE m.list_id = ? ORDER BY m.position", (lid,))
    # split on household boundaries so a door is never in two packets
    doors = []
    for m in members:
        if doors and doors[-1][0] == m["household_key"]:
            doors[-1][1].append(m["voter_id"])
        else:
            doors.append((m["household_key"], [m["voter_id"]]))
    size = -(-len(doors) // parts) if doors else 0
    db = get_db()
    made = 0
    for i in range(parts):
        chunk = doors[i * size:(i + 1) * size]
        if not chunk:
            break
        made += 1
        cur = db.execute("INSERT INTO lists (name, kind, survey_id, turf_id, filters, created_by) VALUES (?,?,?,?,?,?)",
                         (f"{parent['name']} — packet {i + 1}", parent["kind"], parent["survey_id"],
                          parent["turf_id"], parent["filters"], g.user["id"]))
        pos = 0
        for _, vids in chunk:
            for vid in vids:
                db.execute("INSERT INTO list_members (list_id, voter_id, position) VALUES (?,?,?)",
                           (cur.lastrowid, vid, pos))
                pos += 1
        for uid in assignees:
            db.execute("INSERT INTO list_assignments (list_id, user_id) VALUES (?,?)", (cur.lastrowid, uid))
    db.execute("UPDATE events SET list_id = NULL WHERE list_id = ?", (lid,))
    db.execute("DELETE FROM lists WHERE id = ?", (lid,))
    db.commit()
    return made


@bp.route("/lists/<int:lid>")
@role_required("organizer")
def detail(lid):
    lst = query("""SELECT l.*, s.name AS survey_name, t.name AS turf_name FROM lists l
                   LEFT JOIN surveys s ON s.id = l.survey_id LEFT JOIN turfs t ON t.id = l.turf_id
                   WHERE l.id = ?""", (lid,), one=True) or abort(404)
    progress = query("""SELECT COUNT(*) AS total, SUM(done) AS done,
                          COUNT(DISTINCT v.household_key) AS doors
                        FROM list_members m JOIN voters v ON v.id = m.voter_id WHERE m.list_id = ?""", (lid,), one=True)
    results = query("""SELECT result, COUNT(*) AS n FROM contact_attempts WHERE list_id = ?
                       GROUP BY result ORDER BY n DESC""", (lid,))
    answers = query("""SELECT q.id, q.prompt, r.answer, COUNT(*) AS n FROM survey_responses r
                       JOIN survey_questions q ON q.id = r.question_id
                       JOIN contact_attempts a ON a.id = r.attempt_id
                       WHERE a.list_id = ? GROUP BY q.id, r.answer ORDER BY q.position, n DESC""", (lid,))
    by_q = {}
    for a in answers:
        by_q.setdefault((a["id"], a["prompt"]), []).append(a)
    assignees = query("""SELECT u.id, u.name FROM list_assignments a JOIN users u ON u.id = a.user_id
                         WHERE a.list_id = ?""", (lid,))
    volunteers = query("SELECT id, name FROM users WHERE active = 1 ORDER BY name")
    by_vol = query("""SELECT u.name, COUNT(*) AS n, SUM(a.result = 'contacted') AS convos
                      FROM contact_attempts a JOIN users u ON u.id = a.user_id WHERE a.list_id = ?
                      GROUP BY u.id ORDER BY n DESC""", (lid,))
    return render_template("lists/detail.html", lst=lst, progress=progress, results=results, by_q=by_q,
                           assignees=assignees, volunteers=volunteers, by_vol=by_vol,
                           surveys=filter_options()["surveys"])


@bp.route("/lists/<int:lid>/update", methods=["POST"])
@role_required("organizer")
def update(lid):
    action = request.form.get("action")
    if action == "assign" and request.form.get("user_id"):
        execute("INSERT OR IGNORE INTO list_assignments (list_id, user_id) VALUES (?,?)",
                (lid, request.form["user_id"]))
    elif action == "unassign":
        execute("DELETE FROM list_assignments WHERE list_id = ? AND user_id = ?", (lid, request.form["user_id"]))
    elif action == "close":
        execute("UPDATE lists SET status = 'closed' WHERE id = ?", (lid,))
    elif action == "reopen":
        execute("UPDATE lists SET status = 'open' WHERE id = ?", (lid,))
    elif action == "rename":
        execute("UPDATE lists SET name = ?, survey_id = ? WHERE id = ?",
                (request.form.get("name"), request.form.get("survey_id") or None, lid))
    elif action == "reset_skipped":
        # put voters with no conversation back in play (e.g. second pass for not-homes)
        execute("""UPDATE list_members SET done = 0, claimed_by = NULL WHERE list_id = ? AND voter_id NOT IN
                   (SELECT voter_id FROM contact_attempts WHERE list_id = ? AND result IN
                    ('contacted','refused','moved','deceased','wrong_number','disconnected','opted_out'))""",
                (lid, lid))
    elif action == "delete":
        execute("DELETE FROM lists WHERE id = ?", (lid,))
        audit("delete_list", lid)
        return redirect(url_for("lists.index"))
    return redirect(url_for("lists.detail", lid=lid))


@bp.route("/lists/<int:lid>/print")
@role_required("organizer")
def printable(lid):
    """Paper backup walk sheet."""
    lst = query("SELECT * FROM lists WHERE id = ?", (lid,), one=True) or abort(404)
    rows = query("""SELECT v.* FROM list_members m JOIN voters v ON v.id = m.voter_id
                    WHERE m.list_id = ? ORDER BY m.position""", (lid,))
    survey = query("SELECT * FROM surveys WHERE id = ?", (lst["survey_id"],), one=True) if lst["survey_id"] else None
    questions = query("SELECT * FROM survey_questions WHERE survey_id = ? ORDER BY position",
                      (lst["survey_id"],)) if survey else []
    audit("print_list", lid)
    return render_template("lists/print.html", lst=lst, rows=rows, survey=survey, questions=questions)
