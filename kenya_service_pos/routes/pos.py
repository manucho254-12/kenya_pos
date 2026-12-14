"""Sales screen, checkout, receipts, voids and M-Pesa."""
import re
from decimal import Decimal

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template,
                   request, url_for)

import config
import db
import mpesa
from helpers import (UserError, audit, cash_move, customer_list, date_range,
                     kenyan_phone, login_required, money, now, number, open_shift,
                     settings, staff_list)

bp = Blueprint("pos", __name__)
SELLERS = ("admin", "manager", "cashier")


@bp.route("/pos")
@login_required(*SELLERS)
def screen():
    if not open_shift(g.user["id"]):
        flash("Open your cash shift before selling.", "error")
        return redirect(url_for("finance.shifts"))
    items = db.query("SELECT * FROM items WHERE active=1 ORDER BY category, name")
    preload = {"lines": [], "customer_id": None, "job_id": None, "booking_id": None}
    for table, key in (("jobs", "job_id"), ("bookings", "booking_id")):
        ref = request.args.get(key, type=int)
        if not ref:
            continue
        row = db.one(f"SELECT * FROM {table} WHERE id=%s", (ref,))
        if row and row["status"] not in ("collected", "done", "cancelled"):
            preload = {"customer_id": row["customer_id"], "job_id": None, "booking_id": None,
                       "lines": [{"id": row["item_id"], "qty": float(row.get("quantity") or 1),
                                  "staff": row["staff_id"]}]}
            preload[key] = ref
    catalogue = [{"id": i["id"], "name": i["name"], "kind": i["kind"],
                  "category": i["category"], "price": float(i["price"]),
                  "stock": float(i["stock"])} for i in items]
    return render_template(
        "pos.html", catalogue=catalogue, preload=preload, customers=customer_list(),
        staff=[{"id": s["id"], "name": s["full_name"]} for s in staff_list()],
        categories=sorted({i["category"] for i in items}), stk=mpesa.is_configured())


def build_lines(raw_lines):
    """Turn the cart into priced lines using database prices (never browser prices)."""
    if not isinstance(raw_lines, list) or not raw_lines:
        raise UserError("The cart is empty.")
    lines, wanted = [], {}
    for raw in raw_lines:
        item = db.one("SELECT * FROM items WHERE id=%s AND active=1 FOR UPDATE",
                      (int(raw.get("id", 0)),))
        if not item:
            raise UserError("An item in the cart no longer exists.")
        quantity = number(raw.get("qty"), "Quantity", allow_zero=False)
        if item["kind"] == "product":
            wanted[item["id"]] = wanted.get(item["id"], Decimal(0)) + quantity
            if wanted[item["id"]] > item["stock"]:
                raise UserError(f"Only {item['stock']} of {item['name']} in stock.")
        staff = None
        if raw.get("staff"):
            staff = db.one("SELECT id, commission_rate FROM users WHERE id=%s AND active=1",
                           (int(raw["staff"]),))
        lines.append({"item": item, "qty": quantity, "staff": staff,
                      "total": money(item["price"] * quantity)})
    return lines


def check_payments(raw_payments, total):
    """Validate split payments. Only cash may exceed the balance (change)."""
    payments, cash, other = [], Decimal(0), Decimal(0)
    seen_codes = set()
    for raw in raw_payments or []:
        method = raw.get("method")
        if method not in ("cash", "mpesa", "card", "credit"):
            raise UserError("Unknown payment method.")
        amount = number(raw.get("amount"), "Payment", allow_zero=False)
        reference = str(raw.get("reference") or "").strip().upper()[:60]
        stk_id = None
        if method == "mpesa":
            if raw.get("stk_id"):
                stk = db.one("SELECT * FROM mpesa_requests WHERE id=%s FOR UPDATE",
                             (int(raw["stk_id"]),))
                if not stk or stk["status"] != "paid" or stk["sale_id"]:
                    raise UserError("That M-Pesa prompt is not paid or was already used.")
                if money(stk["amount"]) != amount:
                    raise UserError("M-Pesa amount does not match the prompt.")
                reference, stk_id = stk["receipt"], stk["id"]
            if not re.fullmatch(r"[A-Z0-9]{10}", reference or ""):
                raise UserError("Enter the 10-character M-Pesa code.")
            used = db.one(
                "SELECT p.id FROM sale_payments p JOIN sales s ON s.id=p.sale_id "
                "WHERE p.method='mpesa' AND p.reference=%s AND s.status='paid'", (reference,))
            if used or reference in seen_codes:
                raise UserError(f"M-Pesa code {reference} has already been used.")
            seen_codes.add(reference)
        if method == "cash":
            cash += amount
        else:
            other += amount
        payments.append({"method": method, "amount": amount,
                         "reference": reference, "stk_id": stk_id})
    if other > total:
        raise UserError("Non-cash payments are more than the total.")
    if cash + other < total:
        raise UserError(f"Payment is short by KES {total - cash - other:,.2f}.")
    change = cash + other - total
    if change and change >= cash:
        raise UserError("Remove the extra cash payment.")
    # store cash net of change so reports add up
    remaining = change
    for p in payments:
        if p["method"] == "cash" and remaining:
            used = min(p["amount"], remaining)
            p["amount"] -= used
            remaining -= used
    return [p for p in payments if p["amount"] > 0], change


@bp.post("/pos/checkout")
@login_required(*SELLERS)
def checkout():
    data = request.get_json(silent=True) or {}
    try:
        sale_id = save_sale(data)
        db.commit()
    except UserError as error:
        db.rollback()
        return jsonify(ok=False, error=str(error)), 400
    except (TypeError, ValueError, AttributeError):
        db.rollback()
        return jsonify(ok=False, error="Invalid sale data."), 400
    return jsonify(ok=True, url=url_for("pos.receipt", sale_id=sale_id))


def save_sale(data):
    shift = open_shift(g.user["id"])
    if not shift:
        raise UserError("Your shift is closed.")
    cfg = settings()
    lines = build_lines(data.get("lines"))
    subtotal = sum(line["total"] for line in lines)
    discount = number(data.get("discount"), "Discount")
    if discount > subtotal:
        raise UserError("Discount is more than the subtotal.")
    limit = money(subtotal * Decimal(cfg["max_cashier_discount"]) / 100)
    if g.user["role"] == "cashier" and discount > limit:
        raise UserError(f"Your discount limit on this sale is KES {limit:,.2f}.")
    total = subtotal - discount
    # Kenyan shelf prices normally include VAT, so VAT is taken out of the total
    vat = Decimal("0.00")
    if cfg["vat_registered"] == "1":
        rate = Decimal(cfg["vat_rate"])
        vat = money(total * rate / (100 + rate))

    customer = None
    if data.get("customer_id"):
        customer = db.one("SELECT * FROM customers WHERE id=%s FOR UPDATE",
                          (int(data["customer_id"]),))
    payments, change = check_payments(data.get("payments"), total)
    credit = sum((p["amount"] for p in payments if p["method"] == "credit"), Decimal(0))
    if credit and not customer:
        raise UserError("Choose a customer for a credit (pay later) sale.")

    points = 0
    if customer:
        per = max(int(Decimal(cfg["points_per_kes"])), 1)
        points = int((total - credit) // per)

    stamp = now()
    sale_id = db.execute(
        "INSERT INTO sales (customer_id, cashier_id, shift_id, subtotal, discount, vat, "
        "total, change_given, points, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (customer["id"] if customer else None, g.user["id"], shift["id"], subtotal,
         discount, vat, total, change, points, stamp))

    share = total / subtotal if subtotal else Decimal(0)
    for line in lines:
        item, staff = line["item"], line["staff"]
        commission = Decimal("0.00")
        if staff and item["kind"] == "service":
            net = line["total"] * share * (total - vat) / total if total else Decimal(0)
            commission = money(net * staff["commission_rate"] / 100)
        db.execute(
            "INSERT INTO sale_lines (sale_id, item_id, staff_id, name, quantity, price, "
            "cost, line_total, commission) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (sale_id, item["id"], staff["id"] if staff else None, item["name"], line["qty"],
             item["price"], item["cost"], line["total"], commission))
        if item["kind"] == "product":
            db.execute("UPDATE items SET stock=stock-%s WHERE id=%s", (line["qty"], item["id"]))
            db.execute(
                "INSERT INTO stock_moves (item_id, quantity, reason, reference, user_id, "
                "created_at) VALUES (%s,%s,'sale',%s,%s,%s)",
                (item["id"], -line["qty"], f"Sale #{sale_id}", g.user["id"], stamp))

    for p in payments:
        db.execute("INSERT INTO sale_payments (sale_id, method, amount, reference) "
                   "VALUES (%s,%s,%s,%s)", (sale_id, p["method"], p["amount"], p["reference"]))
        if p["method"] == "cash":
            cash_move(shift["id"], p["amount"], f"Sale #{sale_id}")
        if p["stk_id"]:
            db.execute("UPDATE mpesa_requests SET sale_id=%s WHERE id=%s", (sale_id, p["stk_id"]))
    if customer:
        db.execute("UPDATE customers SET points=points+%s, balance=balance+%s WHERE id=%s",
                   (points, credit, customer["id"]))
        if data.get("job_id"):
            db.execute("UPDATE jobs SET status='collected' WHERE id=%s AND customer_id=%s",
                       (int(data["job_id"]), customer["id"]))
        if data.get("booking_id"):
            db.execute("UPDATE bookings SET status='done' WHERE id=%s AND customer_id=%s",
                       (int(data["booking_id"]), customer["id"]))
    audit(f"Sale #{sale_id} for KES {total}")
    return sale_id


def get_sale(sale_id):
    sale = db.one(
        "SELECT s.*, u.full_name AS cashier, c.name AS customer, c.phone AS customer_phone, "
        "c.kra_pin AS customer_pin FROM sales s JOIN users u ON u.id=s.cashier_id "
        "LEFT JOIN customers c ON c.id=s.customer_id WHERE s.id=%s", (sale_id,))
    if not sale:
        abort(404)
    return sale


@bp.route("/receipt/<int:sale_id>")
@login_required(*SELLERS)
def receipt(sale_id):
    return render_template(
        "receipt.html", sale=get_sale(sale_id),
        lines=db.query("SELECT * FROM sale_lines WHERE sale_id=%s", (sale_id,)),
        payments=db.query("SELECT * FROM sale_payments WHERE sale_id=%s", (sale_id,)))


@bp.route("/sales")
@login_required(*SELLERS)
def history():
    start, end, start_dt, end_dt = date_range()
    rows = db.query(
        "SELECT s.*, u.full_name AS cashier, c.name AS customer FROM sales s "
        "JOIN users u ON u.id=s.cashier_id LEFT JOIN customers c ON c.id=s.customer_id "
        "WHERE s.created_at>=%s AND s.created_at<%s ORDER BY s.id DESC", (start_dt, end_dt))
    return render_template("sales.html", sales=rows, start=start, end=end)


@bp.post("/sales/<int:sale_id>/void")
@login_required("admin", "manager")
def void(sale_id):
    reason = request.form.get("reason", "").strip()[:255]
    if not reason:
        raise UserError("Give a reason for voiding.")
    sale = db.one("SELECT * FROM sales WHERE id=%s FOR UPDATE", (sale_id,))
    if not sale or sale["status"] != "paid":
        raise UserError("Sale not found or already voided.")
    payments = db.query("SELECT * FROM sale_payments WHERE sale_id=%s", (sale_id,))
    cash = sum((p["amount"] for p in payments if p["method"] == "cash"), Decimal(0))
    credit = sum((p["amount"] for p in payments if p["method"] == "credit"), Decimal(0))
    if cash:
        shift = open_shift(g.user["id"])
        if not shift:
            raise UserError("Open a shift first: the cash refund comes from your drawer.")
        cash_move(shift["id"], -cash, f"Refund of void sale #{sale_id}")
    if sale["customer_id"]:
        customer = db.one("SELECT * FROM customers WHERE id=%s FOR UPDATE", (sale["customer_id"],))
        if customer["balance"] < credit:
            raise UserError("This credit sale has already been partly repaid. Settle it first.")
        db.execute("UPDATE customers SET balance=balance-%s, points=%s WHERE id=%s",
                   (credit, max(customer["points"] - sale["points"], 0), customer["id"]))
    for line in db.query(
            "SELECT l.*, i.kind FROM sale_lines l JOIN items i ON i.id=l.item_id "
            "WHERE l.sale_id=%s", (sale_id,)):
        if line["kind"] == "product":
            db.execute("UPDATE items SET stock=stock+%s WHERE id=%s",
                       (line["quantity"], line["item_id"]))
            db.execute(
                "INSERT INTO stock_moves (item_id, quantity, reason, reference, user_id, "
                "created_at) VALUES (%s,%s,'void',%s,%s,%s)",
                (line["item_id"], line["quantity"], f"Sale #{sale_id}", g.user["id"], now()))
    db.execute("UPDATE sales SET status='void', void_reason=%s WHERE id=%s", (reason, sale_id))
    audit(f"Voided sale #{sale_id}: {reason}")
    db.commit()
    flash("Sale voided. Return any M-Pesa or card money to the customer yourself.", "success")
    return redirect(url_for("pos.receipt", sale_id=sale_id))


@bp.post("/mpesa/stk")
@login_required(*SELLERS)
def mpesa_stk():
    data = request.get_json(silent=True) or {}
    try:
        phone = kenyan_phone(str(data.get("phone", "")))
        amount = number(data.get("amount"), "Amount", allow_zero=False)
        checkout_id = mpesa.stk_push(phone, amount, "POS")
    except UserError as error:
        return jsonify(ok=False, error=str(error)), 400
    request_id = db.execute(
        "INSERT INTO mpesa_requests (checkout_id, phone, amount, user_id, created_at) "
        "VALUES (%s,%s,%s,%s,%s)", (checkout_id, phone, amount, g.user["id"], now()))
    db.commit()
    return jsonify(ok=True, id=request_id)


@bp.route("/mpesa/status/<int:request_id>")
@login_required(*SELLERS)
def mpesa_status(request_id):
    row = db.one("SELECT status, receipt, message FROM mpesa_requests WHERE id=%s", (request_id,))
    if not row:
        abort(404)
    return jsonify(row)


@bp.post("/mpesa/callback/<token>")
def mpesa_callback(token):
    """Called by Safaricom. Protected by the secret token in the URL."""
    if not config.MPESA["token"] or token != config.MPESA["token"]:
        abort(404)
    body = ((request.get_json(silent=True) or {}).get("Body") or {}).get("stkCallback") or {}
    row = db.one("SELECT * FROM mpesa_requests WHERE checkout_id=%s FOR UPDATE",
                 (body.get("CheckoutRequestID", ""),))
    if row and row["status"] == "pending":
        meta = {i.get("Name"): i.get("Value")
                for i in (body.get("CallbackMetadata") or {}).get("Item", [])}
        paid = str(body.get("ResultCode")) == "0" and money(meta.get("Amount")) == row["amount"]
        db.execute("UPDATE mpesa_requests SET status=%s, receipt=%s, message=%s WHERE id=%s",
                   ("paid" if paid else "failed", meta.get("MpesaReceiptNumber"),
                    str(body.get("ResultDesc", ""))[:255], row["id"]))
        db.commit()
    return jsonify(ResultCode=0, ResultDesc="Accepted")
