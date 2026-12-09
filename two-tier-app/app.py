import os
import time
from datetime import date

import MySQLdb
from flask import Flask, jsonify, redirect, render_template, request, url_for

app = Flask(__name__)

DB_HOST = os.environ.get("MYSQL_HOST", "mysql-service.mysql-db.svc.cluster.local")
DB_PORT = int(os.environ.get("MYSQL_PORT", "3306"))
DB_USER = os.environ.get("MYSQL_USER", "expense_user")
DB_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
DB_NAME = os.environ.get("MYSQL_DATABASE", "expenses_db")

CATEGORIES = ["Food", "Transport", "Rent", "Utilities", "Shopping", "Health", "Entertainment", "Other"]


def get_conn():
    return MySQLdb.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        passwd=DB_PASSWORD,
        db=DB_NAME,
        charset="utf8mb4",
        connect_timeout=5,
    )


def init_db(retries=30, delay=3):
    """Create the table, retrying while MySQL is still starting up."""
    for attempt in range(1, retries + 1):
        try:
            conn = get_conn()
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    title VARCHAR(120) NOT NULL,
                    category VARCHAR(40) NOT NULL,
                    amount DECIMAL(12,2) NOT NULL,
                    tx_date DATE NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()
            conn.close()
            print("Database initialised", flush=True)
            return
        except Exception as exc:  # noqa: BLE001
            print(f"DB not ready (attempt {attempt}/{retries}): {exc}", flush=True)
            time.sleep(delay)
    print("Could not initialise database; continuing anyway", flush=True)


@app.route("/")
def index():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, title, category, amount, tx_date FROM transactions ORDER BY tx_date DESC, id DESC")
    rows = cur.fetchall()
    cur.execute("SELECT category, SUM(amount) FROM transactions GROUP BY category ORDER BY SUM(amount) DESC")
    by_cat = cur.fetchall()
    cur.execute("SELECT COALESCE(SUM(amount), 0) FROM transactions")
    total = cur.fetchone()[0]
    conn.close()
    return render_template(
        "index.html",
        rows=rows,
        by_cat=by_cat,
        total=total,
        categories=CATEGORIES,
        today=date.today().isoformat(),
        hostname=os.environ.get("HOSTNAME", "local"),
    )


@app.route("/add", methods=["POST"])
def add():
    title = request.form.get("title", "").strip()
    category = request.form.get("category", "Other")
    tx_date = request.form.get("tx_date") or date.today().isoformat()
    try:
        amount = float(request.form.get("amount", "0"))
    except ValueError:
        return "Invalid amount", 400
    if not title or amount <= 0:
        return "Title and positive amount required", 400
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO transactions (title, category, amount, tx_date) VALUES (%s, %s, %s, %s)",
        (title, category, amount, tx_date),
    )
    conn.commit()
    conn.close()
    return redirect(url_for("index"))


@app.route("/delete/<int:tx_id>", methods=["POST"])
def delete(tx_id):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM transactions WHERE id = %s", (tx_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("index"))


@app.route("/api/transactions")
def api_transactions():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, title, category, amount, tx_date FROM transactions ORDER BY tx_date DESC, id DESC")
    data = [
        {"id": r[0], "title": r[1], "category": r[2], "amount": float(r[3]), "date": r[4].isoformat()}
        for r in cur.fetchall()
    ]
    conn.close()
    return jsonify(data)


@app.route("/healthz")
def healthz():
    """Liveness: app process is up (does not touch the DB)."""
    return jsonify(status="alive"), 200


@app.route("/ready")
def ready():
    """Readiness: app can reach MySQL."""
    try:
        conn = get_conn()
        conn.cursor().execute("SELECT 1")
        conn.close()
        return jsonify(status="ready"), 200
    except Exception as exc:  # noqa: BLE001
        return jsonify(status="not ready", error=str(exc)), 503


@app.route("/burn")
def burn():
    """Optional CPU load generator to demo HPA: /burn?seconds=5"""
    seconds = min(int(request.args.get("seconds", "3")), 30)
    end = time.time() + seconds
    while time.time() < end:
        sum(i * i for i in range(10000))
    return jsonify(burned=seconds)


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
