"""MassAction — a self-hosted voter contact tool for organizing campaigns."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, request, send_from_directory, session


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)

    app.config.update(
        SECRET_KEY=os.environ.get("MASSACTION_SECRET_KEY") or _load_or_make_secret(instance),
        DATABASE=os.environ.get("MASSACTION_DB", str(instance / "massaction.sqlite3")),
        CHAPTER_NAME=os.environ.get("MASSACTION_CHAPTER", "Central Mass DSA"),
        MAX_CONTENT_LENGTH=200 * 1024 * 1024,  # voter file uploads
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("MASSACTION_INSECURE_COOKIES") != "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        CLAIM_MINUTES=20,  # phone/text claim timeout
        # Map tiles. Default is OpenStreetMap's free volunteer servers; point this at
        # another provider (or your own tile server) if your chapter outgrows them.
        TILE_URL=os.environ.get("MASSACTION_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
        TILE_ATTRIBUTION=os.environ.get("MASSACTION_TILE_ATTRIBUTION",
                                        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'),
    )
    if test_config:
        app.config.update(test_config)

    from . import db
    db.register(app)

    from .auth import bp as auth_bp, load_user
    from .voters import bp as voters_bp
    from .lists import bp as lists_bp
    from .canvass import bp as canvass_bp
    from .phonebank import bp as phone_bp
    from .events import bp as events_bp
    from .admin import bp as admin_bp
    for bp in (auth_bp, voters_bp, lists_bp, canvass_bp, phone_bp, events_bp, admin_bp):
        app.register_blueprint(bp)

    app.before_request(load_user)

    @app.before_request
    def csrf_protect():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
            if not sent or sent != session.get("_csrf"):
                abort(400, "Form expired — go back, reload the page and try again.")

    @app.context_processor
    def inject():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(24)
        from flask import g
        user = g.get("user")
        theme = (user["theme"] if user else request.cookies.get("ma_theme")) or "system"
        return {"csrf_token": session["_csrf"], "chapter": app.config["CHAPTER_NAME"],
                "theme": theme if theme in ("system", "light", "dark") else "system",
                "tiles": {"url": app.config["TILE_URL"], "attribution": app.config["TILE_ATTRIBUTION"]},
                "text_size": (user["text_size"] if user else "normal") or "normal"}

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        # Other sites (map tiles) see only our site address, never page paths or IDs.
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.path.startswith("/api/") or "text/html" in resp.content_type:
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    # Service worker must be served from the site root to control every page.
    @app.route("/sw.js")
    def service_worker():
        resp = send_from_directory(app.static_folder, "js/sw.js", mimetype="application/javascript")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.route("/manifest.webmanifest")
    def manifest():
        return send_from_directory(app.static_folder, "manifest.webmanifest",
                                   mimetype="application/manifest+json")

    @app.template_filter("fromjson")
    def fromjson(s):
        import json
        return json.loads(s or "[]")

    from datetime import date
    app.jinja_env.globals["this_year"] = date.today().year

    @app.template_filter("fullname")
    def fullname(v):
        parts = [v["first_name"], v["middle_name"], v["last_name"], v["suffix"]]
        return " ".join(p for p in parts if p)

    @app.template_filter("address")
    def address(v):
        line = " ".join(p for p in [v["street_number"], v["street_name"]] if p)
        if v["unit"]:
            line += f" #{v['unit']}"
        return line

    return app


def _load_or_make_secret(instance: Path) -> str:
    path = instance / "secret_key"
    if path.exists():
        return path.read_text().strip()
    key = secrets.token_hex(32)
    path.write_text(key)
    os.chmod(path, 0o600)
    return key
