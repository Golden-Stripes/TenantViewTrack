import os
import secrets
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import check_password_hash
from dotenv import load_dotenv
from database import get_conn, init_db, seed_users

load_dotenv()

def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY", "dev-secret-override-this")
    os.makedirs(app.instance_path, exist_ok=True)

    init_db()
    seed_users([
        (os.getenv("USER1_USERNAME", "juan"), os.getenv("USER1_PASSWORD", "changeme1")),
        (os.getenv("USER2_USERNAME", "flatmate"), os.getenv("USER2_PASSWORD", "changeme2")),
    ])

    def get_csrf():
        token = session.get("csrf_token")
        if not token:
            token = secrets.token_hex(16)
            session["csrf_token"] = token
        return token

    def verify_csrf():
        token_form = request.form.get("csrf_token", "")
        token_sess = session.get("csrf_token", "")
        if not token_form or token_form != token_sess:
            abort(400, description="Invalid CSRF token")

    def login_required(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return redirect(url_for("login"))
            return f(*args, **kwargs)
        return wrapper

    @app.context_processor
    def inject_globals():
        return {
            "csrf_token": get_csrf(),
            "STATUSES": ["Scheduled", "Viewed", "Pending", "Approved", "Rejected", "Follow Up"]
        }

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            verify_csrf()
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()
            conn = get_conn()
            cur = conn.cursor()
            cur.execute("SELECT id, password_hash FROM users WHERE username = ?", (username,))
            row = cur.fetchone()
            conn.close()
            if row and check_password_hash(row["password_hash"], password):
                session.clear()
                session["user_id"] = row["id"]
                session["username"] = username
                get_csrf()
                return redirect(url_for("index"))
            flash("Invalid username or password", "error")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def index():
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""        SELECT id, full_name, email, phone, viewing_date, viewing_time, status, created_at
        FROM candidates
        ORDER BY 
          CASE WHEN viewing_date IS NULL THEN 1 ELSE 0 END,
          viewing_date ASC,
          viewing_time ASC
        """)
        candidates = cur.fetchall()
        conn.close()
        return render_template("index.html", candidates=candidates)

    @app.route("/candidate/new", methods=["GET", "POST"])
    @login_required
    def candidate_new():
        if request.method == "POST":
            verify_csrf()
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            viewing_date = request.form.get("viewing_date") or None
            viewing_time = request.form.get("viewing_time") or None
            status = request.form.get("status") or "Scheduled"
            if not full_name:
                flash("Full Name is required.", "error")
                return redirect(url_for("candidate_new"))
            conn = get_conn()
            cur = conn.cursor()
            cur.execute("""                INSERT INTO candidates (full_name, email, phone, viewing_date, viewing_time, status)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (full_name, email, phone, viewing_date, viewing_time, status))
            conn.commit()
            conn.close()
            return redirect(url_for("index"))
        return render_template("candidate_form.html", mode="new")

    @app.route("/candidate/<int:candidate_id>/edit", methods=["GET", "POST"])
    @login_required
    def candidate_edit(candidate_id):
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,))
        candidate = cur.fetchone()
        if not candidate:
            conn.close()
            abort(404)
        if request.method == "POST":
            verify_csrf()
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            viewing_date = request.form.get("viewing_date") or None
            viewing_time = request.form.get("viewing_time") or None
            status = request.form.get("status") or candidate["status"]
            if not full_name:
                flash("Full Name is required.", "error")
                return redirect(url_for("candidate_edit", candidate_id=candidate_id))
            cur.execute("""                UPDATE candidates
                SET full_name=?, email=?, phone=?, viewing_date=?, viewing_time=?, status=?
                WHERE id=?
            """, (full_name, email, phone, viewing_date, viewing_time, status, candidate_id))
            conn.commit()
            conn.close()
            return redirect(url_for("index"))
        conn.close()
        return render_template("candidate_form.html", mode="edit", candidate=candidate)

    @app.route("/candidate/<int:candidate_id>/delete", methods=["POST"])
    @login_required
    def candidate_delete(candidate_id):
        verify_csrf()
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
        conn.commit()
        conn.close()
        flash("Candidate deleted.", "info")
        return redirect(url_for("index"))

    @app.route("/candidate/<int:candidate_id>")
    @login_required
    def candidate_detail(candidate_id):
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,))
        candidate = cur.fetchone()
        if not candidate:
            conn.close()
            abort(404)
        cur.execute("""            SELECT n.id, n.content, n.created_at, u.username
            FROM notes n
            JOIN users u ON u.id = n.user_id
            WHERE n.candidate_id = ?
            ORDER BY n.created_at DESC
        """, (candidate_id,))
        notes = cur.fetchall()
        conn.close()
        return render_template("candidate_detail.html", candidate=candidate, notes=notes)

    @app.route("/candidate/<int:candidate_id>/status", methods=["POST"])
    @login_required
    def candidate_update_status(candidate_id):
        verify_csrf()
        status = request.form.get("status")
        if status not in ["Scheduled", "Viewed", "Pending", "Approved", "Rejected", "Follow Up"]:
            abort(400, description="Invalid status")
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("UPDATE candidates SET status=? WHERE id=?", (status, candidate_id))
        conn.commit()
        conn.close()
        return redirect(url_for("candidate_detail", candidate_id=candidate_id))

    @app.route("/candidate/<int:candidate_id>/notes/new", methods=["POST"])
    @login_required
    def note_create(candidate_id):
        verify_csrf()
        content = request.form.get("content", "").strip()
        if not content:
            flash("Note cannot be empty.", "error")
            return redirect(url_for("candidate_detail", candidate_id=candidate_id))
        user_id = session["user_id"]
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT id FROM candidates WHERE id = ?", (candidate_id,))
        if not cur.fetchone():
            conn.close()
            abort(404)
        cur.execute("INSERT INTO notes (candidate_id, user_id, content) VALUES (?, ?, ?)", (candidate_id, user_id, content))
        conn.commit()
        conn.close()
        return redirect(url_for("candidate_detail", candidate_id=candidate_id))

    @app.route("/notes/<int:note_id>/delete", methods=["POST"])
    @login_required
    def note_delete(note_id):
        verify_csrf()
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT candidate_id FROM notes WHERE id = ?", (note_id,))
        row = cur.fetchone()
        if not row:
            conn.close()
            abort(404)
        candidate_id = row["candidate_id"]
        cur.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        conn.commit()
        conn.close()
        return redirect(url_for("candidate_detail", candidate_id=candidate_id))

    return app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
