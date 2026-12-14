"""Appointments and job orders (car wash queue, laundry, repairs and so on)."""
from datetime import datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for

import db
from helpers import (UserError, audit, customer_list, login_required, now, number,
                     parse_datetime, required, service_list, staff_list, today)

bp = Blueprint("operations", __name__)

JOB_FLOW = {"received": ("in_progress", "cancelled"),
            "in_progress": ("ready", "cancelled"),
            "ready": ("in_progress",)}


def chosen_ids():
    """Validate the customer, service and staff picked on a form."""
    customer = db.one("SELECT id FROM customers WHERE id=%s",
                      (request.form.get("customer_id", type=int),))
    service = db.one("SELECT * FROM items WHERE id=%s AND kind='service' AND active=1",
                     (request.form.get("item_id", type=int),))
    if not customer or not service:
        raise UserError("Choose a customer and a service.")
    staff_id = request.form.get("staff_id", type=int)
    return customer["id"], service, staff_id or None


@bp.route("/bookings", methods=["GET", "POST"])
@login_required()
def bookings():
    if request.method == "POST":
        customer_id, service, staff_id = chosen_ids()
        starts = parse_datetime(request.form.get("starts_at"))
        if starts < now() - timedelta(minutes=5):
            raise UserError("You cannot book a time in the past.")
        ends = starts + timedelta(minutes=service["duration_minutes"] or 30)
        if staff_id:
            db.one("SELECT id FROM users WHERE id=%s FOR UPDATE", (staff_id,))
            clash = db.one(
                "SELECT id FROM bookings WHERE staff_id=%s AND status='booked' "
                "AND starts_at<%s AND ends_at>%s", (staff_id, ends, starts))
            if clash:
                raise UserError("That staff member is already booked at this time.")
        db.execute("INSERT INTO bookings (customer_id, item_id, staff_id, starts_at, ends_at, "
                   "notes) VALUES (%s,%s,%s,%s,%s,%s)",
                   (customer_id, service["id"], staff_id, starts, ends,
                    request.form.get("notes", "").strip()[:255]))
        audit(f"New booking for customer #{customer_id}")
        db.commit()
        flash("Booking saved.", "success")
        return redirect(url_for("operations.bookings"))
    since = datetime.combine(today(), datetime.min.time())
    rows = db.query(
        "SELECT b.*, c.name AS customer, c.phone, i.name AS service, u.full_name AS staff "
        "FROM bookings b JOIN customers c ON c.id=b.customer_id JOIN items i ON i.id=b.item_id "
        "LEFT JOIN users u ON u.id=b.staff_id WHERE b.starts_at>=%s OR b.status='booked' "
        "ORDER BY b.starts_at", (since,))
    return render_template("bookings.html", bookings=rows, customers=customer_list(),
                           services=service_list(), staff=staff_list())


@bp.post("/bookings/<int:booking_id>/status")
@login_required()
def booking_status(booking_id):
    status = request.form.get("status")
    if status not in ("cancelled", "no_show"):
        raise UserError("Invalid status.")
    db.execute("UPDATE bookings SET status=%s WHERE id=%s AND status='booked'",
               (status, booking_id))
    audit(f"Booking #{booking_id} marked {status}")
    db.commit()
    return redirect(url_for("operations.bookings"))


@bp.route("/jobs", methods=["GET", "POST"])
@login_required()
def jobs():
    if request.method == "POST":
        customer_id, service, staff_id = chosen_ids()
        due = request.form.get("due_at", "").strip()
        job_id = db.execute(
            "INSERT INTO jobs (customer_id, item_id, staff_id, description, quantity, due_at, "
            "created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (customer_id, service["id"], staff_id,
             required(request.form, "description")[:255],
             number(request.form.get("quantity") or 1, "Quantity", allow_zero=False),
             parse_datetime(due) if due else None, now()))
        audit(f"Opened job #{job_id}")
        db.commit()
        flash(f"Job #{job_id} opened.", "success")
        return redirect(url_for("operations.jobs"))
    show_all = request.args.get("all") == "1"
    where = "" if show_all else "WHERE j.status IN ('received','in_progress','ready')"
    rows = db.query(
        "SELECT j.*, c.name AS customer, c.phone, i.name AS service, u.full_name AS staff "
        "FROM jobs j JOIN customers c ON c.id=j.customer_id JOIN items i ON i.id=j.item_id "
        f"LEFT JOIN users u ON u.id=j.staff_id {where} ORDER BY j.id DESC LIMIT 300")
    return render_template("jobs.html", jobs=rows, flow=JOB_FLOW, show_all=show_all,
                           customers=customer_list(), services=service_list(),
                           staff=staff_list())


@bp.post("/jobs/<int:job_id>/status")
@login_required()
def job_status(job_id):
    job = db.one("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (job_id,))
    status = request.form.get("status")
    if not job or status not in JOB_FLOW.get(job["status"], ()):
        raise UserError("That job cannot move to that status.")
    db.execute("UPDATE jobs SET status=%s WHERE id=%s", (status, job_id))
    audit(f"Job #{job_id} is now {status}")
    db.commit()
    return redirect(url_for("operations.jobs"))
