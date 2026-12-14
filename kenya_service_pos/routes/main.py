"""Dashboard."""
from datetime import datetime, timedelta

from flask import Blueprint, render_template

import db
from helpers import login_required, money, open_shift, today
from flask import g

bp = Blueprint("main", __name__)


@bp.route("/")
@login_required()
def dashboard():
    start = datetime.combine(today(), datetime.min.time())
    end = start + timedelta(days=1)
    totals = db.one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(total),0) AS total FROM sales "
        "WHERE status='paid' AND created_at>=%s AND created_at<%s", (start, end))
    by_method = db.query(
        "SELECT p.method, SUM(p.amount) AS total FROM sale_payments p "
        "JOIN sales s ON s.id=p.sale_id WHERE s.status='paid' AND s.created_at>=%s "
        "AND s.created_at<%s GROUP BY p.method ORDER BY p.method", (start, end))
    week = []
    for back in range(6, -1, -1):
        day_start = start - timedelta(days=back)
        row = db.one(
            "SELECT COALESCE(SUM(total),0) AS total FROM sales WHERE status='paid' "
            "AND created_at>=%s AND created_at<%s", (day_start, day_start + timedelta(days=1)))
        week.append({"label": day_start.strftime("%a"), "total": money(row["total"])})
    peak = max([d["total"] for d in week] + [money(1)])
    low_stock = db.query(
        "SELECT name, stock, reorder_level FROM items WHERE kind='product' AND active=1 "
        "AND stock<=reorder_level ORDER BY stock LIMIT 10")
    bookings = db.query(
        "SELECT b.starts_at, c.name AS customer, i.name AS service FROM bookings b "
        "JOIN customers c ON c.id=b.customer_id JOIN items i ON i.id=b.item_id "
        "WHERE b.status='booked' AND b.starts_at>=%s AND b.starts_at<%s ORDER BY b.starts_at",
        (start, end))
    open_jobs = db.one("SELECT COUNT(*) AS n FROM jobs WHERE status IN "
                       "('received','in_progress','ready')")
    debt = db.one("SELECT COALESCE(SUM(balance),0) AS total FROM customers")
    return render_template(
        "dashboard.html", totals=totals, by_method=by_method, week=week, peak=peak,
        low_stock=low_stock, bookings=bookings, open_jobs=open_jobs["n"],
        debt=debt["total"], shift=open_shift(g.user["id"]))
