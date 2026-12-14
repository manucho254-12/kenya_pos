"""Customers, loyalty points and credit (deni) repayments."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import db
from helpers import (UserError, audit, cash_move, kenyan_phone, login_required, now,
                     number, open_shift, required)

bp = Blueprint("customers", __name__, url_prefix="/customers")


def read_form():
    form = request.form
    return (required(form, "name"), kenyan_phone(form.get("phone")),
            form.get("email", "").strip() or None,
            form.get("kra_pin", "").strip().upper() or None,
            form.get("notes", "").strip()[:255] or None)


def ensure_unique_phone(phone, ignore_id=0):
    if db.one("SELECT id FROM customers WHERE phone=%s AND id<>%s", (phone, ignore_id)):
        raise UserError("A customer with that phone number already exists.")


@bp.route("/", methods=["GET", "POST"])
@login_required()
def index():
    if request.method == "POST":
        values = read_form()
        ensure_unique_phone(values[1])
        db.execute("INSERT INTO customers (name, phone, email, kra_pin, notes, created_at) "
                   "VALUES (%s,%s,%s,%s,%s,%s)", values + (now(),))
        audit(f"Added customer {values[0]}")
        db.commit()
        flash("Customer saved.", "success")
        return redirect(url_for("customers.index"))
    search = request.args.get("q", "").strip()
    like = f"%{search}%"
    rows = db.query("SELECT * FROM customers WHERE name LIKE %s OR phone LIKE %s "
                    "ORDER BY name LIMIT 200", (like, like))
    return render_template("customers.html", customers=rows, search=search)


@bp.route("/<int:customer_id>", methods=["GET", "POST"])
@login_required()
def profile(customer_id):
    customer = db.one("SELECT * FROM customers WHERE id=%s", (customer_id,))
    if not customer:
        abort(404)
    if request.method == "POST":
        values = read_form()
        ensure_unique_phone(values[1], customer_id)
        db.execute("UPDATE customers SET name=%s, phone=%s, email=%s, kra_pin=%s, notes=%s "
                   "WHERE id=%s", values + (customer_id,))
        audit(f"Edited customer #{customer_id}")
        db.commit()
        flash("Customer updated.", "success")
        return redirect(url_for("customers.profile", customer_id=customer_id))
    sales = db.query("SELECT * FROM sales WHERE customer_id=%s ORDER BY id DESC LIMIT 50",
                     (customer_id,))
    repayments = db.query("SELECT * FROM debt_payments WHERE customer_id=%s ORDER BY id DESC",
                          (customer_id,))
    return render_template("customer.html", customer=customer, sales=sales,
                           repayments=repayments)


@bp.post("/<int:customer_id>/pay")
@login_required("admin", "manager", "cashier")
def pay_debt(customer_id):
    customer = db.one("SELECT * FROM customers WHERE id=%s FOR UPDATE", (customer_id,))
    if not customer:
        abort(404)
    amount = number(request.form.get("amount"), allow_zero=False)
    method = request.form.get("method")
    if method not in ("cash", "mpesa", "card"):
        raise UserError("Choose how the customer paid.")
    if amount > customer["balance"]:
        raise UserError("That is more than the customer owes.")
    reference = request.form.get("reference", "").strip().upper()[:60]
    if method == "mpesa" and len(reference) != 10:
        raise UserError("Enter the 10-character M-Pesa code.")
    if method == "cash":
        shift = open_shift(g.user["id"])
        if not shift:
            raise UserError("Open a shift before receiving cash.")
        cash_move(shift["id"], amount, f"Debt payment from {customer['name']}")
    db.execute("INSERT INTO debt_payments (customer_id, amount, method, reference, user_id, "
               "created_at) VALUES (%s,%s,%s,%s,%s,%s)",
               (customer_id, amount, method, reference, g.user["id"], now()))
    db.execute("UPDATE customers SET balance=balance-%s WHERE id=%s", (amount, customer_id))
    audit(f"Debt payment KES {amount} from customer #{customer_id}")
    db.commit()
    flash("Payment recorded.", "success")
    return redirect(url_for("customers.profile", customer_id=customer_id))
