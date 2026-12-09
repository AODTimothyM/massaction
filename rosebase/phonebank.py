"""Phone banking and peer-to-peer text banking.

Calls use the volunteer's own phone (tel: links). Texts open the volunteer's
messaging app with the script pre-filled (sms: links) — one person, one tap,
one text — so there is no SMS vendor, cost, or 10DLC registration to manage.
"""
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   url_for)

from .auth import login_required
from .canvass import fill_script, record_attempt, survey_payload, user_can_work_list
from .db import get_db, query
from .geo import age_from_birth_year
from .voters import RESULTS

bp = Blueprint("phone", __name__)


def _claim_next(lid):
    """Atomically claim the next uncalled voter for this volunteer."""
    db = get_db()
    mine = db.execute("SELECT voter_id FROM list_members WHERE list_id = ? AND claimed_by = ? AND done = 0",
                      (lid, g.user["id"])).fetchone()
    if mine:
        return mine["voter_id"]
    stale = (datetime.now(timezone.utc) - timedelta(minutes=current_app.config["CLAIM_MINUTES"])) \
        .strftime("%Y-%m-%d %H:%M:%S")
    for _ in range(5):
        row = db.execute("""SELECT m.voter_id FROM list_members m JOIN voters v ON v.id = m.voter_id
                            WHERE m.list_id = ? AND m.done = 0 AND v.do_not_contact = 0
                              AND v.phone IS NOT NULL
                              AND (m.claimed_by IS NULL OR m.claimed_at < ?)
                            ORDER BY m.position LIMIT 1""", (lid, stale)).fetchone()
        if not row:
            return None
        cur = db.execute("""UPDATE list_members SET claimed_by = ?, claimed_at = datetime('now')
                            WHERE list_id = ? AND voter_id = ? AND done = 0
                              AND (claimed_by IS NULL OR claimed_at < ?)""",
                         (g.user["id"], lid, row["voter_id"], stale))
        db.commit()
        if cur.rowcount:
            return row["voter_id"]
    return None


@bp.route("/call/<int:lid>")
@login_required
def work(lid):
    lst = user_can_work_list(lid)
    if lst["kind"] == "canvass":
        return redirect(url_for("canvass.walk", lid=lid))
    vid = _claim_next(lid)
    remaining = query("SELECT COUNT(*) AS n FROM list_members WHERE list_id = ? AND done = 0", (lid,), one=True)["n"]
    if vid is None:
        return render_template("phone/done.html", lst=lst, remaining=remaining)
    v = query("SELECT * FROM voters WHERE id = ?", (vid,), one=True)
    survey = survey_payload(lst["survey_id"])
    script = fill_script(survey["script"], v, g.user) if survey else ""
    sms_link = None
    if lst["kind"] == "text":
        body = fill_script(survey["sms_template"] if survey else "", v, g.user)
        # "?&body=" works on both iOS and Android messaging apps
        sms_link = f"sms:+1{v['phone']}?&body={quote(body)}"
    history = query("""SELECT a.*, u.name AS volunteer FROM contact_attempts a LEFT JOIN users u ON u.id = a.user_id
                       WHERE a.voter_id = ? ORDER BY a.contacted_at DESC LIMIT 5""", (vid,))
    return render_template("phone/work.html", lst=lst, v=v, survey=survey, script=script,
                           sms_link=sms_link, results=RESULTS["text" if lst["kind"] == "text" else "phone"],
                           history=history, remaining=remaining, age=age_from_birth_year(v["birth_year"]),
                           attempt_uuid=str(uuid.uuid4()))


@bp.route("/call/<int:lid>/<int:vid>", methods=["POST"])
@login_required
def log(lid, vid):
    lst = user_can_work_list(lid)
    db = get_db()
    if request.form.get("skip"):
        db.execute("UPDATE list_members SET claimed_by = NULL, position = position + 100000 "
                   "WHERE list_id = ? AND voter_id = ?", (lid, vid))
        db.commit()
        return redirect(url_for("phone.work", lid=lid))
    result = request.form.get("result")
    if not result:
        flash("Pick a result.", "error")
        return redirect(url_for("phone.work", lid=lid))
    answers = {k[2:]: v for k, v in request.form.items() if k.startswith("q_")}
    record_attempt(db, {"client_uuid": request.form.get("client_uuid"), "voter_id": vid, "result": result,
                        "notes": request.form.get("notes"), "answers": answers,
                        "phone": request.form.get("new_phone")}, g.user, lst)
    db.commit()
    if request.form.get("stop"):
        return redirect(url_for("auth.home"))
    return redirect(url_for("phone.work", lid=lid))
