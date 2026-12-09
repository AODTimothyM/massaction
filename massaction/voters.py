"""Voter search, voter profile, tags, notes, and voter-file import."""
import csv
import io
import json

from flask import (Blueprint, Response, abort, flash, g, redirect, render_template, request,
                   session, url_for)

from .auth import login_required, role_required
from .db import audit, execute, get_db, query
from .geo import age_from_birth_year
from .importer import FIELDS, guess_mapping, import_csv, import_history, sniff_delimiter
from .search import filters_from, search

bp = Blueprint("voters", __name__)

RESULTS = {
    "door": ["contacted", "not_home", "refused", "moved", "inaccessible", "deceased", "left_lit", "come_back"],
    "phone": ["contacted", "no_answer", "voicemail", "refused", "wrong_number", "disconnected", "call_back"],
    "text": ["sent", "contacted", "refused", "wrong_number", "opted_out"],
}
RESULT_LABELS = {
    "contacted": "Talked to them", "not_home": "Not home", "refused": "Refused", "moved": "Moved",
    "inaccessible": "Can't reach door", "deceased": "Deceased", "left_lit": "Left literature",
    "come_back": "Come back later", "no_answer": "No answer", "voicemail": "Left voicemail",
    "wrong_number": "Wrong number", "disconnected": "Disconnected", "call_back": "Call back",
    "sent": "Text sent", "opted_out": "Opted out (STOP)",
}


@bp.app_context_processor
def labels():
    return {"RESULT_LABELS": RESULT_LABELS}


def filter_options():
    return {
        "cities": [r["city"] for r in query("SELECT DISTINCT city FROM voters WHERE city IS NOT NULL ORDER BY city")],
        "parties": [r["party"] for r in query("SELECT DISTINCT party FROM voters WHERE party IS NOT NULL ORDER BY party")],
        "tags": query("SELECT * FROM tags ORDER BY name"),
        "elections": [r["election_date"] for r in query(
            "SELECT DISTINCT election_date FROM vote_history ORDER BY election_date DESC LIMIT 30")],
        "turfs": query("SELECT id, name FROM turfs ORDER BY name"),
        "surveys": query("SELECT id, name FROM surveys WHERE active = 1 ORDER BY name"),
        "volunteers": query("SELECT id, name FROM users WHERE active = 1 ORDER BY name"),
    }


@bp.route("/voters")
@role_required("organizer")
def index():
    f = filters_from(request.args)
    page = max(int(request.args.get("page", 1) or 1), 1)
    rows, total = search(f, limit=50, offset=(page - 1) * 50) if f else ([], None)
    return render_template("voters/index.html", f=f, rows=rows, total=total, page=page,
                           opts=filter_options(), filters_json=json.dumps(f))


@bp.route("/voters/export.csv")
@role_required("admin")
def export():
    f = filters_from(request.args)
    rows, total = search(f, limit=None)
    audit("export_voters", f"{total} rows {json.dumps(f)}")
    out = io.StringIO()
    cols = ["state_voter_id", "first_name", "last_name", "party", "street_number", "street_name",
            "unit", "city", "zip", "ward", "precinct", "phone", "email"]
    w = csv.writer(out)
    w.writerow(cols)
    for r in rows:
        w.writerow([r[c] for c in cols])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=voters.csv"})


def can_view_voter(voter_id):
    if g.user["role"] in ("organizer", "admin"):
        return True
    # volunteers may only open voters on lists assigned to them
    return query("""SELECT 1 FROM list_members m JOIN list_assignments a ON a.list_id = m.list_id
                    JOIN lists l ON l.id = m.list_id
                    WHERE m.voter_id = ? AND a.user_id = ? AND l.status = 'open'""",
                 (voter_id, g.user["id"]), one=True) is not None


@bp.route("/voters/<int:vid>")
@login_required
def detail(vid):
    if not can_view_voter(vid):
        abort(403)
    v = query("SELECT * FROM voters WHERE id = ?", (vid,), one=True) or abort(404)
    attempts = query("""SELECT a.*, u.name AS volunteer FROM contact_attempts a
                        LEFT JOIN users u ON u.id = a.user_id WHERE a.voter_id = ?
                        ORDER BY a.contacted_at DESC""", (vid,))
    responses = query("""SELECT r.attempt_id, q.prompt, r.answer FROM survey_responses r
                         JOIN survey_questions q ON q.id = r.question_id
                         JOIN contact_attempts a ON a.id = r.attempt_id WHERE a.voter_id = ?""", (vid,))
    by_attempt = {}
    for r in responses:
        by_attempt.setdefault(r["attempt_id"], []).append(r)
    tags = query("""SELECT t.* FROM tags t JOIN voter_tags vt ON vt.tag_id = t.id
                    WHERE vt.voter_id = ? ORDER BY t.name""", (vid,))
    household = query("""SELECT * FROM voters WHERE household_key = ? AND id != ?
                         ORDER BY unit, last_name""", (v["household_key"], vid)) if v["household_key"] else []
    history = query("SELECT * FROM vote_history WHERE voter_id = ? ORDER BY election_date DESC", (vid,))
    audit("view_voter", vid)
    return render_template("voters/detail.html", v=v, attempts=attempts, by_attempt=by_attempt,
                           tags=tags, all_tags=query("SELECT * FROM tags ORDER BY name"),
                           household=household, history=history, age=age_from_birth_year(v["birth_year"]))


@bp.route("/voters/<int:vid>/tag", methods=["POST"])
@login_required
def tag(vid):
    if not can_view_voter(vid):
        abort(403)
    tag_id = request.form.get("tag_id")
    if request.form.get("remove"):
        execute("DELETE FROM voter_tags WHERE voter_id = ? AND tag_id = ?", (vid, tag_id))
    elif tag_id:
        execute("INSERT OR IGNORE INTO voter_tags (voter_id, tag_id, added_by) VALUES (?,?,?)",
                (vid, tag_id, g.user["id"]))
    return redirect(url_for("voters.detail", vid=vid))


@bp.route("/voters/<int:vid>/edit", methods=["POST"])
@login_required
def edit(vid):
    if not can_view_voter(vid):
        abort(403)
    phone = "".join(ch for ch in request.form.get("phone", "") if ch.isdigit())[-10:] or None
    execute("""UPDATE voters SET phone = ?, email = ?, notes = ?, do_not_contact = ?,
               updated_at = datetime('now') WHERE id = ?""",
            (phone, request.form.get("email") or None, request.form.get("notes") or None,
             1 if request.form.get("do_not_contact") else 0, vid))
    audit("edit_voter", vid)
    flash("Saved.", "ok")
    return redirect(url_for("voters.detail", vid=vid))


@bp.route("/voters/<int:vid>/log", methods=["POST"])
@login_required
def log_contact(vid):
    """Manual contact log from the profile page (e.g. met at an event)."""
    if not can_view_voter(vid):
        abort(403)
    execute("INSERT INTO contact_attempts (voter_id, user_id, method, result, notes) VALUES (?,?,?,?,?)",
            (vid, g.user["id"], request.form.get("method", "other"), request.form.get("result", "contacted"),
             request.form.get("notes")))
    return redirect(url_for("voters.detail", vid=vid))


# ---- import -------------------------------------------------------------

@bp.route("/import", methods=["GET", "POST"])
@role_required("admin")
def import_start():
    if request.method == "POST":
        kind = request.form.get("kind", "voters")
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Choose a CSV file.", "error")
            return redirect(url_for("voters.import_start"))
        if kind == "history":
            try:
                stats = import_history(io.TextIOWrapper(f.stream, encoding="utf-8-sig", errors="replace"))
            except ValueError as e:
                flash(str(e), "error")
                return redirect(url_for("voters.import_start"))
            audit("import_history", stats)
            flash(f"Loaded {stats['loaded']} vote-history rows ({stats['unmatched']} had no matching voter).", "ok")
            return redirect(url_for("voters.import_start"))
        # Save upload to the instance folder, then show the mapping screen.
        from flask import current_app
        import os, secrets
        token = secrets.token_hex(8)
        path = os.path.join(current_app.instance_path, f"upload-{token}.csv")
        f.save(path)
        session["import_file"] = path
        session["import_name"] = f.filename
        return redirect(url_for("voters.import_map"))
    recent = query("""SELECT i.*, u.name FROM imports i LEFT JOIN users u ON u.id = i.user_id
                      ORDER BY i.at DESC LIMIT 10""")
    return render_template("voters/import.html", recent=recent)


@bp.route("/import/map", methods=["GET", "POST"])
@role_required("admin")
def import_map():
    import os
    path = session.get("import_file")
    if not path or not os.path.exists(path):
        return redirect(url_for("voters.import_start"))
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        sample = fh.read(20000)
    delim = sniff_delimiter(sample)
    reader = csv.reader(io.StringIO(sample), delimiter=delim)
    headers = next(reader, [])
    preview = [row for _, row in zip(range(5), reader)]
    if request.method == "POST":
        mapping = {f: request.form.get(f) for f in FIELDS if request.form.get(f)}
        if not (mapping.get("last_name") or mapping.get("first_name")):
            flash("Map at least the name columns.", "error")
        else:
            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                stats = import_csv(fh, mapping, g.user["id"], session.get("import_name"))
            os.remove(path)
            session.pop("import_file", None)
            audit("import_voters", stats)
            flash(f"Imported {stats['rows']} rows: {stats['inserted']} new, {stats['updated']} updated, "
                  f"{stats['skipped']} skipped.", "ok")
            return redirect(url_for("voters.import_start"))
    return render_template("voters/import_map.html", headers=headers, preview=preview,
                           guess=guess_mapping(headers), fields=FIELDS)


@bp.route("/tags", methods=["GET", "POST"])
@role_required("organizer")
def tags():
    if request.method == "POST":
        if request.form.get("delete"):
            execute("DELETE FROM tags WHERE id = ?", (request.form["delete"],))
        elif request.form.get("name"):
            execute("INSERT OR IGNORE INTO tags (name, color) VALUES (?,?)",
                    (request.form["name"].strip(), request.form.get("color") or "#c8102e"))
        return redirect(url_for("voters.tags"))
    rows = query("""SELECT t.*, COUNT(vt.voter_id) AS n FROM tags t
                    LEFT JOIN voter_tags vt ON vt.tag_id = t.id GROUP BY t.id ORDER BY t.name""")
    return render_template("voters/tags.html", tags=rows)
