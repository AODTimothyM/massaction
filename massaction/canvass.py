"""Door-to-door canvassing: offline-capable walk packets and result syncing."""
import json

from flask import Blueprint, abort, current_app, g, jsonify, render_template, request

from .auth import login_required
from .db import get_db, query
from .geo import age_from_birth_year

bp = Blueprint("canvass", __name__)

# Results that keep a voter "in play" on the list for another try.
RETRY_RESULTS = {"come_back", "call_back"}


def user_can_work_list(lid):
    lst = query("SELECT * FROM lists WHERE id = ?", (lid,), one=True)
    if lst is None:
        abort(404)
    if g.user["role"] in ("organizer", "admin"):
        return lst
    ok = query("SELECT 1 FROM list_assignments WHERE list_id = ? AND user_id = ?", (lid, g.user["id"]), one=True)
    if not ok or lst["status"] != "open":
        abort(403)
    return lst


def survey_payload(survey_id):
    if not survey_id:
        return None
    s = query("SELECT * FROM surveys WHERE id = ?", (survey_id,), one=True)
    if not s:
        return None
    qs = query("SELECT * FROM survey_questions WHERE survey_id = ? ORDER BY position, id", (survey_id,))
    return {"id": s["id"], "name": s["name"], "script": s["script"], "sms_template": s["sms_template"],
            "questions": [{"id": q["id"], "prompt": q["prompt"], "kind": q["kind"],
                           "options": json.loads(q["options"] or "[]")} for q in qs]}


def fill_script(text, voter, user):
    return (text or "").replace("{first_name}", voter["first_name"] or "there") \
        .replace("{last_name}", voter["last_name"] or "") \
        .replace("{volunteer}", user["name"].split()[0]) \
        .replace("{chapter}", current_app.config["CHAPTER_NAME"])


def record_attempt(db, a, user, list_row):
    """Insert one contact attempt (idempotent on client_uuid). Returns True if new."""
    vid = int(a["voter_id"])
    on_list = db.execute("SELECT 1 FROM list_members WHERE list_id = ? AND voter_id = ?",
                         (list_row["id"], vid)).fetchone()
    if not on_list:
        return False
    method = {"canvass": "door", "phone": "phone", "text": "text"}[list_row["kind"]]
    cur = db.execute(
        """INSERT OR IGNORE INTO contact_attempts
           (client_uuid, voter_id, user_id, list_id, method, result, notes, contacted_at)
           VALUES (?,?,?,?,?,?,?, COALESCE(?, datetime('now')))""",
        (a.get("client_uuid"), vid, user["id"], list_row["id"], method, a["result"][:40],
         (a.get("notes") or "")[:2000] or None, a.get("contacted_at")))
    if cur.rowcount == 0:
        return False  # already synced
    attempt_id = cur.lastrowid
    for qid, ans in (a.get("answers") or {}).items():
        if ans not in (None, ""):
            db.execute("INSERT INTO survey_responses (attempt_id, question_id, answer) VALUES (?,?,?)",
                       (attempt_id, int(qid), str(ans)[:500]))
    done = 0 if a["result"] in RETRY_RESULTS else 1
    db.execute("UPDATE list_members SET done = ?, claimed_by = NULL WHERE list_id = ? AND voter_id = ?",
               (done, list_row["id"], vid))
    if a["result"] == "opted_out" or a.get("do_not_contact"):
        db.execute("UPDATE voters SET do_not_contact = 1 WHERE id = ?", (vid,))
    if a["result"] in ("wrong_number", "disconnected"):
        db.execute("UPDATE voters SET phone = NULL WHERE id = ?", (vid,))
    if a.get("phone"):
        digits = "".join(c for c in a["phone"] if c.isdigit())[-10:]
        if len(digits) == 10:
            db.execute("UPDATE voters SET phone = ? WHERE id = ?", (digits, vid))
    return True


@bp.route("/canvass/<int:lid>")
@login_required
def walk(lid):
    lst = user_can_work_list(lid)
    if lst["kind"] != "canvass":
        from flask import redirect, url_for
        return redirect(url_for("phone.work", lid=lid))
    return render_template("canvass/walk.html", lst=lst)


@bp.route("/api/lists/<int:lid>/packet")
@login_required
def packet(lid):
    lst = user_can_work_list(lid)
    rows = query("""SELECT v.*, m.done, m.position,
                      (SELECT a.result FROM contact_attempts a WHERE a.voter_id = v.id
                         ORDER BY a.contacted_at DESC LIMIT 1) AS last_result
                    FROM list_members m JOIN voters v ON v.id = m.voter_id
                    WHERE m.list_id = ? ORDER BY m.position""", (lid,))
    households, index = [], {}
    for r in rows:
        key = r["household_key"] or f"v{r['id']}"
        if key not in index:
            index[key] = len(households)
            addr = " ".join(p for p in [r["street_number"], r["street_name"]] if p)
            households.append({"key": key, "address": addr, "city": r["city"], "lat": r["lat"],
                               "lng": r["lng"], "voters": []})
        households[index[key]]["voters"].append({
            "id": r["id"], "name": " ".join(p for p in [r["first_name"], r["last_name"]] if p),
            "first_name": r["first_name"], "unit": r["unit"], "party": r["party"],
            "age": age_from_birth_year(r["birth_year"]), "done": bool(r["done"]),
            "last_result": r["last_result"], "has_phone": bool(r["phone"]),
        })
    return jsonify({"list": {"id": lst["id"], "name": lst["name"], "kind": lst["kind"]},
                    "volunteer": g.user["name"].split()[0],
                    "chapter": current_app.config["CHAPTER_NAME"],
                    "survey": survey_payload(lst["survey_id"]), "households": households})


@bp.route("/api/sync", methods=["POST"])
@login_required
def sync():
    """Body: {"attempts": [{client_uuid, list_id, voter_id, result, notes, contacted_at, answers}]}"""
    data = request.get_json(force=True, silent=True) or {}
    db = get_db()
    accepted, lists = [], {}
    for a in data.get("attempts", [])[:500]:
        try:
            lid = int(a["list_id"])
            if lid not in lists:
                lists[lid] = user_can_work_list(lid)
            record_attempt(db, a, g.user, lists[lid])
            accepted.append(a.get("client_uuid"))
        except (KeyError, ValueError, TypeError):
            continue
    db.commit()
    return jsonify({"accepted": accepted})
