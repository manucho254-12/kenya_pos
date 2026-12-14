"""Cash shifts, expenses, reports and CSV export."""
import csv
import io
from decimal import Decimal

from flask import (Blueprint, Response, flash, g, redirect, render_template, request,
                   url_for)

import db
from helpers import (UserError, audit, cash_move, date_range, login_required, money, now,
                     number, open_shift, required)

bp = Blueprint("finance", __name__)
MANAGERS = ("admin", "manager")
CATEGORIES = ("Rent", "Electricity (KPLC)", "Water", "Internet & airtime", "Salaries",
              "Supplies", "Transport", "County licence", "Repairs", "Other")


def expected_cash(shift):
    row = db.one("SELECT COALESCE(SUM(amount),0) AS total FROM cash_moves WHERE shift_id=%s",
                 (shift["id"],))
    return money(shift["opening_cash"] + money(row["total"]))


@bp.route("/shifts", methods=["GET", "POST"])
@login_required("admin", "manager", "cashier")
def shifts():
    current = open_shift(g.user["id"])
    if request.method == "POST":
        if request.form.get("action") == "open":
            db.one("SELECT id FROM users WHERE id=%s FOR UPDATE", (g.user["id"],))
            if open_shift(g.user["id"]):
                raise UserError("You already have an open shift.")
            opening = number(request.form.get("opening_cash"), "Opening cash")
            db.execute("INSERT INTO shifts (user_id, opening_cash, opened_at) VALUES (%s,%s,%s)",
                       (g.user["id"], opening, now()))
            audit(f"Opened shift with KES {opening}")
            flash("Shift opened.", "success")
        else:
            if not current:
                raise UserError("No open shift.")
            counted = number(request.form.get("counted_cash"), "Counted cash")
            expected = expected_cash(current)
            db.execute("UPDATE shifts SET counted_cash=%s, expected_cash=%s, note=%s, "
                       "closed_at=%s WHERE id=%s",
                       (counted, expected, request.form.get("note", "").strip()[:255],
                        now(), current["id"]))
            audit(f"Closed shift. Difference KES {counted - expected}")
            flash(f"Shift closed. Difference: KES {counted - expected:,.2f}", "success")
        db.commit()
        return redirect(url_for("finance.shifts"))
    where, args = "", ()
    if g.user["role"] == "cashier":
        where, args = "WHERE s.user_id=%s", (g.user["id"],)
    history = db.query(
        "SELECT s.*, u.full_name FROM shifts s JOIN users u ON u.id=s.user_id "
        f"{where} ORDER BY s.id DESC LIMIT 50", args)
    moves = []
    if current:
        moves = db.query("SELECT * FROM cash_moves WHERE shift_id=%s ORDER BY id DESC",
                         (current["id"],))
    return render_template("shifts.html", current=current, history=history, moves=moves,
                           expected=expected_cash(current) if current else None)


@bp.route("/expenses", methods=["GET", "POST"])
@login_required("admin", "manager", "cashier")
def expenses():
    if request.method == "POST":
        category = request.form.get("category")
        method = request.form.get("method")
        if category not in CATEGORIES or method not in ("drawer", "cash", "mpesa", "bank"):
            raise UserError("Choose a category and payment method.")
        amount = number(request.form.get("amount"), allow_zero=False)
        description = required(request.form, "description")[:255]
        if g.user["role"] == "cashier" and method != "drawer":
            raise UserError("Cashiers can only record expenses paid from the drawer.")
        if method == "drawer":
            shift = open_shift(g.user["id"])
            if not shift:
                raise UserError("Open a shift to pay from the drawer.")
            if amount > expected_cash(shift):
                raise UserError("There is not that much cash in the drawer.")
            cash_move(shift["id"], -amount, f"Expense: {description}")
        db.execute("INSERT INTO expenses (category, description, amount, method, user_id, "
                   "created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                   (category, description, amount, method, g.user["id"], now()))
        audit(f"Expense KES {amount}: {description}")
        db.commit()
        flash("Expense recorded.", "success")
        return redirect(url_for("finance.expenses"))
    start, end, start_dt, end_dt = date_range()
    rows = db.query(
        "SELECT e.*, u.full_name FROM expenses e JOIN users u ON u.id=e.user_id "
        "WHERE e.created_at>=%s AND e.created_at<%s ORDER BY e.id DESC", (start_dt, end_dt))
    if g.user["role"] == "cashier":
        rows = [r for r in rows if r["user_id"] == g.user["id"]]
    return render_template("expenses.html", expenses=rows, categories=CATEGORIES,
                           total=sum((r["amount"] for r in rows), Decimal(0)),
                           start=start, end=end)


def report_data(start_dt, end_dt):
    span = (start_dt, end_dt)
    paid = "s.status='paid' AND s.created_at>=%s AND s.created_at<%s"
    head = db.one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(total),0) AS total, COALESCE(SUM(vat),0) AS vat, "
        f"COALESCE(SUM(discount),0) AS discount FROM sales s WHERE {paid}", span)
    costs = db.one(
        "SELECT COALESCE(SUM(l.cost*l.quantity),0) AS cogs, COALESCE(SUM(l.commission),0) "
        f"AS commission FROM sale_lines l JOIN sales s ON s.id=l.sale_id WHERE {paid}", span)
    spent = db.query(
        "SELECT category, SUM(amount) AS total FROM expenses WHERE created_at>=%s AND "
        "created_at<%s GROUP BY category ORDER BY category", span)
    expense_total = sum((money(r["total"]) for r in spent), Decimal(0))
    net = money(head["total"]) - money(head["vat"])
    profit = net - money(costs["cogs"]) - money(costs["commission"]) - expense_total
    methods = db.query(
        "SELECT p.method, SUM(p.amount) AS total FROM sale_payments p JOIN sales s "
        f"ON s.id=p.sale_id WHERE {paid} GROUP BY p.method ORDER BY p.method", span)
    top = db.query(
        "SELECT l.name, SUM(l.quantity) AS qty, SUM(l.line_total) AS total FROM sale_lines l "
        f"JOIN sales s ON s.id=l.sale_id WHERE {paid} GROUP BY l.name "
        "ORDER BY total DESC LIMIT 10", span)
    staff = db.query(
        "SELECT u.full_name, COUNT(*) AS jobs, SUM(l.line_total) AS total, "
        "SUM(l.commission) AS commission FROM sale_lines l JOIN sales s ON s.id=l.sale_id "
        f"JOIN users u ON u.id=l.staff_id WHERE {paid} GROUP BY u.id, u.full_name "
        "ORDER BY total DESC", span)
    return {"head": head, "cogs": costs["cogs"], "commission": costs["commission"],
            "expenses": spent, "expense_total": expense_total, "net": net,
            "profit": profit, "methods": methods, "top": top, "staff": staff}


@bp.route("/reports")
@login_required(*MANAGERS)
def reports():
    start, end, start_dt, end_dt = date_range()
    return render_template("reports.html", start=start, end=end,
                           r=report_data(start_dt, end_dt))


def safe_cell(value):
    """Stop spreadsheet programs treating text as a formula."""
    if isinstance(value, str) and value[:1] in "=+-@" and value:
        return "'" + value
    return value


@bp.route("/reports/sales.csv")
@login_required(*MANAGERS)
def export_csv():
    start, end, start_dt, end_dt = date_range()
    rows = db.query(
        "SELECT s.id, s.created_at, s.status, c.name AS customer, u.full_name AS cashier, "
        "s.subtotal, s.discount, s.vat, s.total FROM sales s JOIN users u ON u.id=s.cashier_id "
        "LEFT JOIN customers c ON c.id=s.customer_id WHERE s.created_at>=%s AND "
        "s.created_at<%s ORDER BY s.id", (start_dt, end_dt))
    output = io.StringIO()
    writer = csv.writer(output)
    columns = ["id", "created_at", "status", "customer", "cashier", "subtotal",
               "discount", "vat", "total"]
    writer.writerow(columns)
    for row in rows:
        writer.writerow([safe_cell(row[c]) for c in columns])
    return Response(output.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": f"attachment; filename=sales_{start}_{end}.csv"})
