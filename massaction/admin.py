"""People (volunteer accounts), surveys/scripts, reports and the audit log."""
import json
import secrets

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .auth import ROLES, role_required
from .db import audit, execute, get_db, query

bp = Blueprint("admin", __name__)


@bp.route("/people", methods=["GET", "POST"])
@role_required("organizer")
def people():
    temp_pw = None
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        if action == "add":
            role = f.get("role", "volunteer")
            if role not in ROLES or (role != "volunteer" and g.user["role"] != "admin"):
                abort(403)
            temp_pw = secrets.token_urlsafe(9)
            try:
                execute("INSERT INTO users (name, email, phone, password_hash, role) VALUES (?,?,?,?,?)",
                        (f["name"].strip(), f["email"].strip(), f.get("phone"), generate_password_hash(temp_pw), role))
                audit("add_user", f["email"])
                flash(f"Added {f['name']}. Give them this temporary password: {temp_pw}", "ok")
            except Exception:
                flash("That email already has an account.", "error")
        elif action == "reset" and g.user["role"] == "admin":
            temp_pw = secrets.token_urlsafe(9)
            execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(temp_pw), f["user_id"]))
            audit("reset_password", f["user_id"])
            flash(f"New temporary password: {temp_pw}", "ok")
        elif action == "role" and g.user["role"] == "admin" and f.get("role") in ROLES:
            execute("UPDATE users SET role = ? WHERE id = ?", (f["role"], f["user_id"]))
            audit("change_role", f"{f['user_id']} -> {f['role']}")
        elif action == "toggle" and g.user["role"] == "admin" and int(f["user_id"]) != g.user["id"]:
            execute("UPDATE users SET active = 1 - active WHERE id = ?", (f["user_id"],))
            audit("toggle_user", f["user_id"])
        return redirect(url_for("admin.people"))
    users = query("""SELECT u.*, (SELECT COUNT(*) FROM contact_attempts a WHERE a.user_id = u.id) AS attempts,
                       (SELECT COUNT(*) FROM contact_attempts a WHERE a.user_id = u.id AND a.result = 'contacted') AS convos,
                       (SELECT COUNT(*) FROM event_signups s WHERE s.user_id = u.id AND s.status = 'attended') AS shifts
                     FROM users u ORDER BY u.active DESC, u.name""")
    return render_template("admin/people.html", users=users, roles=ROLES)


@bp.route("/more")
@role_required("organizer")
def more():
    from .demo import counts
    return render_template("admin/more.html", demo=counts())


@bp.route("/demo", methods=["GET", "POST"])
@role_required("admin")
def demo():
    from .demo import TOWNS, clear, counts, generate
    if request.method == "POST":
        if request.form.get("action") == "clear":
            res = clear()
            audit("demo_clear", res)
            flash(f"Removed {res['removed_voters']:,} demo voters and {res['removed_attempts']:,} demo contacts. "
                  "Real voters were not touched.", "ok")
        else:
            n = max(10, min(int(request.form.get("voters") or 500), 25000))
            towns = request.form.getlist("towns") or ["Worcester"]
            res = generate(n, towns, history=bool(request.form.get("history")),
                           activity=bool(request.form.get("activity")))
            audit("demo_generate", res)
            msg = f"Created {res['voters']:,} fake voters in {', '.join(res['towns'])}."
            if res.get("contact_attempts"):
                msg += f" Added {res['contact_attempts']} fake door knocks on “{res['demo_list']}”."
            flash(msg, "ok")
        return redirect(url_for("admin.demo"))
    return render_template("admin/demo.html", towns=list(TOWNS), c=counts())


# ---- surveys ------------------------------------------------------------

@bp.route("/surveys", methods=["GET", "POST"])
@role_required("organizer")
def surveys():
    if request.method == "POST":
        cur = execute("INSERT INTO surveys (name, script, sms_template) VALUES (?,?,?)",
                      (request.form["name"], DEFAULT_SCRIPT, DEFAULT_SMS))
        sid = cur.lastrowid
        execute("INSERT INTO survey_questions (survey_id, position, prompt, kind, options) VALUES (?,?,?,?,?)",
                (sid, 0, "Support level (1 = strong support, 5 = strong oppose)", "scale", "[]"))
        return redirect(url_for("admin.survey_edit", sid=sid))
    rows = query("""SELECT s.*, (SELECT COUNT(*) FROM survey_questions q WHERE q.survey_id = s.id) AS nq
                    FROM surveys s ORDER BY s.active DESC, s.created_at DESC""")
    return render_template("admin/surveys.html", surveys=rows)


DEFAULT_SCRIPT = ("Hi, is {first_name} home? My name is {volunteer} and I'm a volunteer with {chapter}. "
                  "We're talking with neighbors about ... Can I ask you a couple of quick questions?")
DEFAULT_SMS = ("Hi {first_name}, this is {volunteer}, a volunteer with {chapter}. ... "
               "Reply STOP to opt out.")


@bp.route("/surveys/<int:sid>", methods=["GET", "POST"])
@role_required("organizer")
def survey_edit(sid):
    s = query("SELECT * FROM surveys WHERE id = ?", (sid,), one=True) or abort(404)
    if request.method == "POST":
        f = request.form
        db = get_db()
        if f.get("action") == "save":
            db.execute("UPDATE surveys SET name = ?, script = ?, sms_template = ?, active = ? WHERE id = ?",
                       (f["name"], f["script"], f["sms_template"], 1 if f.get("active") else 0, sid))
            for q in query("SELECT id FROM survey_questions WHERE survey_id = ?", (sid,)):
                qid = q["id"]
                if f.get(f"del_{qid}"):
                    db.execute("DELETE FROM survey_questions WHERE id = ?", (qid,))
                    continue
                opts = [o.strip() for o in f.get(f"options_{qid}", "").split("\n") if o.strip()]
                db.execute("UPDATE survey_questions SET prompt = ?, kind = ?, options = ?, position = ? WHERE id = ?",
                           (f.get(f"prompt_{qid}"), f.get(f"kind_{qid}"), json.dumps(opts),
                            int(f.get(f"pos_{qid}") or 0), qid))
            if f.get("new_prompt"):
                opts = [o.strip() for o in f.get("new_options", "").split("\n") if o.strip()]
                db.execute("INSERT INTO survey_questions (survey_id, position, prompt, kind, options) VALUES (?,?,?,?,?)",
                           (sid, 99, f["new_prompt"], f.get("new_kind", "choice"), json.dumps(opts)))
            db.commit()
            flash("Survey saved.", "ok")
        return redirect(url_for("admin.survey_edit", sid=sid))
    qs = query("SELECT * FROM survey_questions WHERE survey_id = ? ORDER BY position, id", (sid,))
    questions = [dict(q, options_text="\n".join(json.loads(q["options"] or "[]"))) for q in qs]
    return render_template("admin/survey_edit.html", s=s, questions=questions)


# ---- reports ------------------------------------------------------------

@bp.route("/reports")
@role_required("organizer")
def reports():
    days = int(request.args.get("days", 30))
    since = f"-{days} days"
    daily = query("""SELECT date(contacted_at) AS d, COUNT(*) AS attempts, SUM(result = 'contacted') AS convos,
                       SUM(method = 'door') AS doors, SUM(method = 'phone') AS calls, SUM(method = 'text') AS texts
                     FROM contact_attempts WHERE contacted_at >= datetime('now', ?)
                     GROUP BY d ORDER BY d""", (since,))
    leaders = query("""SELECT u.name, COUNT(*) AS attempts, SUM(a.result = 'contacted') AS convos
                       FROM contact_attempts a JOIN users u ON u.id = a.user_id
                       WHERE a.contacted_at >= datetime('now', ?) GROUP BY u.id ORDER BY convos DESC LIMIT 15""",
                    (since,))
    by_area = query("""SELECT v.city, v.ward, v.precinct, COUNT(*) AS attempts, SUM(a.result = 'contacted') AS convos
                       FROM contact_attempts a JOIN voters v ON v.id = a.voter_id
                       WHERE a.contacted_at >= datetime('now', ?)
                       GROUP BY v.city, v.ward, v.precinct ORDER BY attempts DESC LIMIT 30""", (since,))
    support = query("""SELECT s.name AS survey, q.prompt, r.answer, COUNT(*) AS n
                       FROM survey_responses r JOIN survey_questions q ON q.id = r.question_id
                       JOIN surveys s ON s.id = q.survey_id JOIN contact_attempts a ON a.id = r.attempt_id
                       WHERE a.contacted_at >= datetime('now', ?)
                       GROUP BY q.id, r.answer ORDER BY s.name, q.position, r.answer""", (since,))
    grouped = {}
    for r in support:
        grouped.setdefault((r["survey"], r["prompt"]), []).append(r)
    totals = {k: sum(x["n"] for x in v) for k, v in grouped.items()}
    return render_template("admin/reports.html", daily=daily, leaders=leaders, by_area=by_area,
                           support=grouped, totals=totals, days=days,
                           daily_json=json.dumps([dict(d) for d in daily]))


@bp.route("/audit")
@role_required("admin")
def audit_log():
    rows = query("""SELECT a.*, u.name FROM audit_log a LEFT JOIN users u ON u.id = a.user_id
                    ORDER BY a.id DESC LIMIT 500""")
    return render_template("admin/audit.html", rows=rows)
