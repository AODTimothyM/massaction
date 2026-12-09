"""Volunteer shifts: canvass launches, phone banks, meetings."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import is_organizer, login_required, role_required
from .db import audit, execute, query

bp = Blueprint("events", __name__)

KINDS = ["canvass", "phonebank", "textbank", "meeting", "training", "other"]


@bp.route("/events")
@login_required
def index():
    rows = query("""SELECT e.*, l.name AS list_name,
                      (SELECT COUNT(*) FROM event_signups s WHERE s.event_id = e.id AND s.status != 'cancelled') AS signed,
                      (SELECT status FROM event_signups s WHERE s.event_id = e.id AND s.user_id = ?) AS my_status
                    FROM events e LEFT JOIN lists l ON l.id = e.list_id
                    WHERE e.ends_at >= datetime('now','localtime','-1 day')
                    ORDER BY e.starts_at""", (g.user["id"],))
    past = query("""SELECT e.*, (SELECT COUNT(*) FROM event_signups s WHERE s.event_id = e.id
                      AND s.status = 'attended') AS attended
                    FROM events e WHERE e.ends_at < datetime('now','localtime','-1 day')
                    ORDER BY e.starts_at DESC LIMIT 20""") if is_organizer() else []
    lists = query("SELECT id, name FROM lists WHERE status = 'open' ORDER BY name") if is_organizer() else []
    return render_template("events/index.html", events=rows, past=past, kinds=KINDS, lists=lists)


@bp.route("/events/new", methods=["POST"])
@role_required("organizer")
def create():
    f = request.form
    if not (f.get("title") and f.get("starts_at") and f.get("ends_at")):
        flash("Title, start and end are required.", "error")
        return redirect(url_for("events.index"))
    execute("""INSERT INTO events (title, kind, starts_at, ends_at, location, capacity, list_id, details, created_by)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (f["title"], f.get("kind", "canvass"), f["starts_at"].replace("T", " "), f["ends_at"].replace("T", " "),
             f.get("location"), f.get("capacity") or None, f.get("list_id") or None, f.get("details"), g.user["id"]))
    flash("Event created.", "ok")
    return redirect(url_for("events.index"))


@bp.route("/events/<int:eid>")
@login_required
def detail(eid):
    e = query("SELECT e.*, l.name AS list_name FROM events e LEFT JOIN lists l ON l.id = e.list_id WHERE e.id = ?",
              (eid,), one=True) or abort(404)
    signups = query("""SELECT s.*, u.name, u.phone, u.email FROM event_signups s JOIN users u ON u.id = s.user_id
                       WHERE s.event_id = ? ORDER BY u.name""", (eid,)) if is_organizer() else []
    mine = query("SELECT status FROM event_signups WHERE event_id = ? AND user_id = ?", (eid, g.user["id"]), one=True)
    count = query("SELECT COUNT(*) AS n FROM event_signups WHERE event_id = ? AND status != 'cancelled'",
                  (eid,), one=True)["n"]
    return render_template("events/detail.html", e=e, signups=signups, mine=mine, count=count)


@bp.route("/events/<int:eid>/signup", methods=["POST"])
@login_required
def signup(eid):
    e = query("SELECT * FROM events WHERE id = ?", (eid,), one=True) or abort(404)
    if request.form.get("cancel"):
        execute("UPDATE event_signups SET status = 'cancelled' WHERE event_id = ? AND user_id = ?", (eid, g.user["id"]))
        return redirect(url_for("events.detail", eid=eid))
    count = query("SELECT COUNT(*) AS n FROM event_signups WHERE event_id = ? AND status != 'cancelled'",
                  (eid,), one=True)["n"]
    if e["capacity"] and count >= e["capacity"]:
        flash("This shift is full.", "error")
    else:
        execute("""INSERT INTO event_signups (event_id, user_id) VALUES (?,?)
                   ON CONFLICT(event_id, user_id) DO UPDATE SET status = 'signed_up'""", (eid, g.user["id"]))
        flash("You're signed up.", "ok")
    return redirect(url_for("events.detail", eid=eid))


@bp.route("/events/<int:eid>/manage", methods=["POST"])
@role_required("organizer")
def manage(eid):
    f = request.form
    if f.get("action") == "mark":
        execute("UPDATE event_signups SET status = ? WHERE event_id = ? AND user_id = ?",
                (f["status"], eid, f["user_id"]))
        # Attending a canvass/phonebank with a list gives that volunteer access to it.
        if f["status"] == "attended":
            e = query("SELECT list_id FROM events WHERE id = ?", (eid,), one=True)
            if e and e["list_id"]:
                execute("INSERT OR IGNORE INTO list_assignments (list_id, user_id) VALUES (?,?)",
                        (e["list_id"], f["user_id"]))
    elif f.get("action") == "assign_all":
        e = query("SELECT list_id FROM events WHERE id = ?", (eid,), one=True)
        if e and e["list_id"]:
            execute("""INSERT OR IGNORE INTO list_assignments (list_id, user_id)
                       SELECT ?, user_id FROM event_signups WHERE event_id = ? AND status != 'cancelled'""",
                    (e["list_id"], eid))
            flash("Everyone signed up can now open the list.", "ok")
    elif f.get("action") == "delete":
        execute("DELETE FROM events WHERE id = ?", (eid,))
        audit("delete_event", eid)
        return redirect(url_for("events.index"))
    return redirect(url_for("events.detail", eid=eid))
