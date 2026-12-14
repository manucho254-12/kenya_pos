"""Staff accounts, business settings and the audit log."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import db
from helpers import (DEFAULT_SETTINGS, ROLES, UserError, audit, login_required, now,
                     number, required, settings)
from routes.auth import check_new_password

bp = Blueprint("admin", __name__, url_prefix="/admin")


def staff_fields():
    role = request.form.get("role")
    if role not in ROLES:
        raise UserError("Choose a valid role.")
    rate = number(request.form.get("commission_rate"), "Commission")
    if rate > 100:
        raise UserError("Commission cannot be over 100%.")
    return required(request.form, "full_name"), role, \
        request.form.get("phone", "").strip()[:20], rate


@bp.route("/staff", methods=["GET", "POST"])
@login_required("admin")
def staff():
    if request.method == "POST":
        full_name, role, phone, rate = staff_fields()
        username = required(request.form, "username").lower()
        if db.one("SELECT id FROM users WHERE username=%s", (username,)):
            raise UserError("That username is taken.")
        db.execute(
            "INSERT INTO users (full_name, username, password_hash, role, phone, "
            "commission_rate, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (full_name, username, check_new_password(request.form.get("password", "")),
             role, phone, rate, now()))
        audit(f"Added staff {username} ({role})")
        db.commit()
        flash("Staff account created.", "success")
        return redirect(url_for("admin.staff"))
    return render_template("staff.html", roles=ROLES,
                           people=db.query("SELECT * FROM users ORDER BY active DESC, full_name"))


@bp.route("/staff/<int:user_id>", methods=["GET", "POST"])
@login_required("admin")
def edit_staff(user_id):
    person = db.one("SELECT * FROM users WHERE id=%s", (user_id,))
    if not person:
        abort(404)
    if request.method == "POST":
        full_name, role, phone, rate = staff_fields()
        active = 1 if request.form.get("active") else 0
        if user_id == g.user["id"] and (role != "admin" or not active):
            raise UserError("You cannot remove your own admin access.")
        db.execute("UPDATE users SET full_name=%s, role=%s, phone=%s, commission_rate=%s, "
                   "active=%s WHERE id=%s", (full_name, role, phone, rate, active, user_id))
        if request.form.get("password"):
            db.execute("UPDATE users SET password_hash=%s WHERE id=%s",
                       (check_new_password(request.form["password"]), user_id))
        audit(f"Edited staff #{user_id}")
        db.commit()
        flash("Staff updated.", "success")
        return redirect(url_for("admin.staff"))
    return render_template("staff_edit.html", person=person, roles=ROLES)


@bp.route("/settings", methods=["GET", "POST"])
@login_required("admin")
def business_settings():
    if request.method == "POST":
        values = {k: request.form.get(k, "").strip()[:255] for k in DEFAULT_SETTINGS}
        values["vat_registered"] = "1" if request.form.get("vat_registered") else "0"
        for key in ("vat_rate", "max_cashier_discount"):
            if number(values[key], key.replace("_", " ")) > 100:
                raise UserError("Percentages cannot be over 100.")
        if number(values["points_per_kes"], "Points rule") < 1:
            raise UserError("Points rule must be at least 1.")
        for name, value in values.items():
            db.execute("DELETE FROM settings WHERE name=%s", (name,))
            db.execute("INSERT INTO settings (name, value) VALUES (%s,%s)", (name, value))
        audit("Changed business settings")
        db.commit()
        flash("Settings saved.", "success")
        return redirect(url_for("admin.business_settings"))
    return render_template("settings.html", values=settings())


@bp.route("/audit")
@login_required("admin")
def audit_log():
    rows = db.query("SELECT a.*, u.full_name FROM audit_log a LEFT JOIN users u "
                    "ON u.id=a.user_id ORDER BY a.id DESC LIMIT 500")
    return render_template("audit.html", rows=rows)
