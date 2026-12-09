"""Tiny SQLite helper. One connection per request, WAL mode for concurrent volunteers."""
import sqlite3
from pathlib import Path

import click
from flask import current_app, g


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"], timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur


def init_db():
    schema = (Path(__file__).parent / "schema.sql").read_text()
    db = get_db()
    db.executescript(schema)
    db.commit()


def audit(action, detail=""):
    from flask import request, session
    try:
        ip = request.headers.get("CF-Connecting-IP") or request.remote_addr
    except RuntimeError:
        ip = None
    execute(
        "INSERT INTO audit_log (user_id, action, detail, ip) VALUES (?,?,?,?)",
        (session.get("uid"), action, str(detail)[:1000], ip),
    )


def register(app):
    app.teardown_appcontext(close_db)

    @app.cli.command("init-db")
    def init_db_command():
        """Create tables (safe to re-run)."""
        Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
        init_db()
        click.echo(f"Initialized database at {app.config['DATABASE']}")

    @app.cli.command("create-admin")
    @click.option("--name", prompt=True)
    @click.option("--email", prompt=True)
    @click.password_option()
    def create_admin(name, email, password):
        """Create an admin account."""
        from werkzeug.security import generate_password_hash
        init_db()
        execute(
            "INSERT INTO users (name, email, password_hash, role, signed_agreement_at) "
            "VALUES (?,?,?, 'admin', datetime('now'))",
            (name, email, generate_password_hash(password)),
        )
        click.echo(f"Admin {email} created.")

    @app.cli.command("import-voters")
    @click.argument("csv_path")
    def import_voters_cmd(csv_path):
        """Import a voter CSV from the command line (auto-detects columns)."""
        from .importer import guess_mapping, import_csv
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            header = f.readline()
        mapping = guess_mapping(header)
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            stats = import_csv(f, mapping)
        click.echo(stats)
