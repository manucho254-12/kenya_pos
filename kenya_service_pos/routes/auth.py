"""Login, logout, first-time setup and password change."""
import time

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import db
from helpers import UserError, audit, login_required, now, required

bp = Blueprint("auth", __name__)
FAILED = {}  # username -> (count, last_attempt)


def check_new_password(password):
    if len(password) < 8:
        raise UserError("Password must be at least 8 characters.")
    return generate_password_hash(password)


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    """Create the first administrator. Closed once any user exists."""
    if db.one("SELECT id FROM users LIMIT 1"):
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        form = request.form
        db.execute(
            "INSERT INTO users (full_name, username, password_hash, role, created_at) "
            "VALUES (%s,%s,%s,'admin',%s)",
            (required(form, "full_name"), required(form, "username").lower(),
             check_new_password(form.get("password", "")), now()),
        )
        db.execute("DELETE FROM settings WHERE name='business_name'")
        db.execute("INSERT INTO settings (name, value) VALUES ('business_name', %s)",
                   (required(form, "business_name"),))
        db.commit()
        flash("Account created. Please log in.", "success")
        return redirect(url_for("auth.login"))
    return render_template("setup.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not db.one("SELECT id FROM users LIMIT 1"):
        return redirect(url_for("auth.setup"))
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        count, last = FAILED.get(username, (0, 0))
        if count >= 5 and time.time() - last < 300:
            flash("Too many attempts. Wait 5 minutes.", "error")
            return redirect(url_for("auth.login"))
        user = db.one("SELECT * FROM users WHERE username=%s AND active=1", (username,))
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            FAILED.pop(username, None)
            session.clear()
            session["user_id"] = user["id"]
            audit("Logged in")
            db.commit()
            return redirect(url_for("main.dashboard"))
        FAILED[username] = (count + 1, time.time())
        flash("Wrong username or password.", "error")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/password", methods=["GET", "POST"])
@login_required()
def password():
    if request.method == "POST":
        if not check_password_hash(g.user["password_hash"], request.form.get("current", "")):
            raise UserError("Current password is wrong.")
        db.execute("UPDATE users SET password_hash=%s WHERE id=%s",
                   (check_new_password(request.form.get("new", "")), g.user["id"]))
        audit("Changed own password")
        db.commit()
        flash("Password changed.", "success")
        return redirect(url_for("main.dashboard"))
    return render_template("password.html")
