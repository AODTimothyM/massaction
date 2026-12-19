"""Login, sessions, roles and volunteer accounts."""
import secrets
import time
from functools import wraps

from flask import (Blueprint, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import audit, execute, query

bp = Blueprint("auth", __name__)

ROLES = ("volunteer", "organizer", "admin")
_failed = {}  # ip -> [timestamps]; simple brute-force brake


def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        user = query("SELECT * FROM users WHERE id = ? AND active = 1", (uid,), one=True)
        if user is None:
            session.clear()
        else:
            g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            if request.path.startswith("/api/"):
                abort(401)
            return redirect(url_for("auth.login", next=request.path))
        if not g.user["signed_agreement_at"] and request.endpoint not in ("auth.agreement", "auth.logout"):
            return redirect(url_for("auth.agreement"))
        return view(*a, **kw)
    return wrapped


def role_required(min_role):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if ROLES.index(g.user["role"]) < ROLES.index(min_role):
                abort(403)
            return view(*a, **kw)
        return wrapped
    return deco


def is_organizer():
    return g.user is not None and g.user["role"] in ("organizer", "admin")


@bp.app_context_processor
def roles_ctx():
    return {"is_organizer": is_organizer(), "is_admin": g.get("user") is not None and g.user["role"] == "admin"}


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.headers.get("CF-Connecting-IP") or request.remote_addr
        now = time.time()
        recent = [t for t in _failed.get(ip, []) if now - t < 900]
        if len(recent) >= 10:
            flash("Too many failed attempts. Wait 15 minutes.", "error")
            return render_template("auth/login.html"), 429
        user = query("SELECT * FROM users WHERE email = ? AND active = 1",
                     (request.form.get("email", "").strip(),), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            _failed.pop(ip, None)
            csrf = session.get("_csrf")
            session.clear()
            session["uid"] = user["id"]
            session["_csrf"] = csrf or secrets.token_urlsafe(24)
            session.permanent = True
            execute("UPDATE users SET last_login_at = datetime('now') WHERE id = ?", (user["id"],))
            g.user = user
            audit("login")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("auth.home"))
        _failed[ip] = recent + [now]
        flash("Wrong email or password.", "error")
    return render_template("auth/login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/agreement", methods=["GET", "POST"])
def agreement():
    if g.user is None:
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        if request.form.get("agree") != "yes":
            flash("You need to agree before using voter data.", "error")
        else:
            execute("UPDATE users SET signed_agreement_at = datetime('now') WHERE id = ?", (g.user["id"],))
            audit("signed_agreement")
            return redirect(url_for("auth.home"))
    return render_template("auth/agreement.html")


@bp.route("/")
@login_required
def home():
    uid = g.user["id"]
    my_lists = query(
        """SELECT l.*, (SELECT COUNT(*) FROM list_members m WHERE m.list_id = l.id) AS total,
                  (SELECT COUNT(*) FROM list_members m WHERE m.list_id = l.id AND m.done = 1) AS done
           FROM lists l JOIN list_assignments a ON a.list_id = l.id
           WHERE a.user_id = ? AND l.status = 'open' ORDER BY l.created_at DESC""", (uid,))
    my_events = query(
        """SELECT e.* FROM events e JOIN event_signups s ON s.event_id = e.id
           WHERE s.user_id = ? AND s.status = 'signed_up' AND e.ends_at >= datetime('now', 'localtime')
           ORDER BY e.starts_at LIMIT 5""", (uid,))
    stats = setup = None
    if is_organizer():
        setup = query("""SELECT
            (SELECT COUNT(*) FROM voters) AS voters,
            (SELECT COUNT(*) FROM voters WHERE is_demo = 1) AS demo,
            (SELECT COUNT(*) FROM voters WHERE lat IS NOT NULL) AS mapped,
            (SELECT COUNT(*) FROM surveys) AS surveys,
            (SELECT COUNT(*) FROM turfs) AS turfs,
            (SELECT COUNT(*) FROM lists) AS lists,
            (SELECT COUNT(*) FROM events) AS events,
            (SELECT COUNT(*) FROM users WHERE active = 1) AS people""", one=True)
        stats = query(
            """SELECT
                 (SELECT COUNT(*) FROM voters) AS voters,
                 (SELECT COUNT(*) FROM contact_attempts WHERE date(contacted_at) = date('now')) AS today,
                 (SELECT COUNT(*) FROM contact_attempts WHERE contacted_at >= datetime('now','-7 days')) AS week,
                 (SELECT COUNT(*) FROM contact_attempts WHERE result = 'contacted'
                    AND contacted_at >= datetime('now','-7 days')) AS convos_week,
                 (SELECT COUNT(*) FROM users WHERE active = 1) AS volunteers""", one=True)
    mine = query(
        """SELECT COUNT(*) AS n, SUM(result = 'contacted') AS convos FROM contact_attempts
           WHERE user_id = ?""", (uid,), one=True)
    return render_template("home.html", my_lists=my_lists, my_events=my_events, stats=stats, mine=mine,
                           setup=setup)


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST" and request.form.get("action") == "display":
        theme = request.form.get("theme") if request.form.get("theme") in ("system", "light", "dark") else "system"
        size = "large" if request.form.get("text_size") == "large" else "normal"
        execute("UPDATE users SET theme = ?, text_size = ? WHERE id = ?", (theme, size, g.user["id"]))
        resp = redirect(url_for("auth.account"))
        # remembered on this device too, so the sign-in page matches
        resp.set_cookie("ma_theme", theme, max_age=31536000, samesite="Lax")
        flash("Display settings saved.", "ok")
        return resp
    if request.method == "POST":
        cur, new = request.form.get("current", ""), request.form.get("new", "")
        if not check_password_hash(g.user["password_hash"], cur):
            flash("Current password is wrong.", "error")
        elif len(new) < 10:
            flash("New password must be at least 10 characters.", "error")
        else:
            execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.user["id"]))
            audit("changed_password")
            flash("Password updated.", "ok")
    return render_template("auth/account.html")


@bp.route("/account")
def old_account():
    return redirect(url_for("auth.account"))
