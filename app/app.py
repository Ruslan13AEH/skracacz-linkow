import io
import os
import random
import re
import string

import psycopg2
import qrcode
import qrcode.image.svg
from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__)

RESERVED_CODES = {"health", "shorten", "delete", "qr", "check", "static"}


def get_connection():
    return psycopg2.connect(
        host=os.environ["DB_HOST"],
        port=os.environ["DB_PORT"],
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
    )


def run_query(sql, params=(), fetch=False):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(sql, params)
    rows = cur.fetchall() if fetch else None
    conn.commit()
    cur.close()
    conn.close()
    return rows


def create_table():
    run_query("""
        CREATE TABLE IF NOT EXISTS links (
            id SERIAL PRIMARY KEY,
            code VARCHAR(10) UNIQUE NOT NULL,
            url TEXT NOT NULL,
            clicks INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
    """)


def code_exists(code):
    return bool(run_query("SELECT 1 FROM links WHERE code = %s", (code,), fetch=True))


def generate_code():
    letters = string.ascii_letters + string.digits
    while True:
        code = "".join(random.choice(letters) for _ in range(6))
        if not code_exists(code):
            return code


def alias_error(alias):
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,10}", alias):
        return "Alias musi mieć od 3 do 10 znaków: litery, cyfry, - lub _."
    if alias.lower() in RESERVED_CODES or code_exists(alias):
        return f"Alias „{alias}” jest już zajęty."
    return None


def show_index(error=None, url="", alias=""):
    links = run_query(
        "SELECT code, url, clicks, created_at FROM links ORDER BY id DESC",
        fetch=True,
    )
    return render_template(
        "index.html",
        links=links,
        base_url=request.host_url,
        error=error,
        url=url,
        alias=alias,
    )


@app.route("/health")
def health():
    try:
        run_query("SELECT 1", fetch=True)
        return {"status": "ok"}, 200
    except psycopg2.Error:
        return {"status": "error"}, 503


@app.route("/")
def index():
    return show_index()


@app.route("/shorten", methods=["POST"])
def shorten():
    url = request.form.get("url", "").strip()
    alias = request.form.get("alias", "").strip()
    if not url:
        return redirect(url_for("index"))
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    if alias:
        error = alias_error(alias)
        if error:
            return show_index(error, url, alias)
        code = alias
    else:
        code = generate_code()

    run_query("INSERT INTO links (code, url) VALUES (%s, %s)", (code, url))
    return redirect(url_for("index"))


@app.route("/check")
def check():
    alias = request.args.get("alias", "").strip()
    error = alias_error(alias)
    return {"available": error is None, "message": error or f"Alias „{alias}” jest wolny."}


@app.route("/delete/<code>", methods=["POST"])
def delete(code):
    run_query("DELETE FROM links WHERE code = %s", (code,))
    return redirect(url_for("index"))


@app.route("/qr/<code>")
def qr(code):
    if not code_exists(code):
        abort(404)
    image = qrcode.make(request.host_url + code, image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    image.save(buffer)
    return Response(buffer.getvalue(), mimetype="image/svg+xml")


@app.route("/<code>")
def follow(code):
    rows = run_query(
        "UPDATE links SET clicks = clicks + 1 WHERE code = %s RETURNING url",
        (code,),
        fetch=True,
    )
    if not rows:
        abort(404)
    return redirect(rows[0][0])


create_table()
