# app.py — minimal Flask app to prove DB connectivity
import os
from flask import Flask, jsonify
import psycopg2

app = Flask(__name__)

# DB config comes from env vars — never hard-code creds
DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "host.docker.internal"),
    "port":     os.getenv("DB_PORT", "5432"),
    "dbname":   os.getenv("DB_NAME", "demodb"),
    "user":     os.getenv("DB_USER", "demo"),
    "password": os.getenv("DB_PASSWORD", "demo123"),
}

def get_conn():
    return psycopg2.connect(**DB_CONFIG, connect_timeout=5)

@app.route("/health")
def health():
    # Liveness probe — does NOT touch the DB
    return jsonify(status="ok"), 200

@app.route("/db-check")
def db_check():
    # Readiness probe — proves DB is reachable
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT version();")
            version = cur.fetchone()[0]
        return jsonify(connected=True, db_host=DB_CONFIG["host"], db_version=version)
    except Exception as e:
        return jsonify(connected=False, error=str(e)), 500

@app.route("/users")
def users():
    # Real query against the DB
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, name, email FROM users ORDER BY id;")
            rows = cur.fetchall()
        return jsonify(users=[{"id": r[0], "name": r[1], "email": r[2]} for r in rows])
    except Exception as e:
        return jsonify(error=str(e)), 500

if __name__ == "__main__":
    # 0.0.0.0 so the container's port 5000 is reachable from the host
    app.run(host="0.0.0.0", port=5000)
