"""Services, products, stock and suppliers."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import db
from helpers import (UserError, audit, login_required, money, now, number,
                     required)

bp = Blueprint("catalogue", __name__)
MANAGERS = ("admin", "manager")


def item_form():
    form = request.form
    return (required(form, "name"), required(form, "category"),
            number(form.get("price"), "Price"), number(form.get("cost"), "Cost"),
            number(form.get("reorder_level"), "Reorder level"),
            int(number(form.get("duration_minutes"), "Duration")))


@bp.route("/items", methods=["GET", "POST"])
@login_required(*MANAGERS)
def items():
    if request.method == "POST":
        kind = request.form.get("kind")
        if kind not in ("service", "product"):
            raise UserError("Choose service or product.")
        name, category, price, cost, reorder, minutes = item_form()
        db.execute(
            "INSERT INTO items (kind, name, category, price, cost, reorder_level, "
            "duration_minutes) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (kind, name, category, price, cost, reorder, minutes))
        audit(f"Added {kind} {name}")
        db.commit()
        flash("Item saved. Add opening stock from the Stock page.", "success")
        return redirect(url_for("catalogue.items"))
    rows = db.query("SELECT * FROM items ORDER BY active DESC, kind, category, name")
    return render_template("items.html", items=rows)


@bp.route("/items/<int:item_id>", methods=["GET", "POST"])
@login_required(*MANAGERS)
def edit_item(item_id):
    item = db.one("SELECT * FROM items WHERE id=%s", (item_id,))
    if not item:
        abort(404)
    if request.method == "POST":
        name, category, price, cost, reorder, minutes = item_form()
        db.execute(
            "UPDATE items SET name=%s, category=%s, price=%s, cost=%s, reorder_level=%s, "
            "duration_minutes=%s, active=%s WHERE id=%s",
            (name, category, price, cost, reorder, minutes,
             1 if request.form.get("active") else 0, item_id))
        audit(f"Edited item #{item_id}: price {item['price']} to {price}")
        db.commit()
        flash("Item updated.", "success")
        return redirect(url_for("catalogue.items"))
    return render_template("item_edit.html", item=item)


@bp.route("/stock", methods=["GET", "POST"])
@login_required(*MANAGERS)
def stock():
    if request.method == "POST":
        item = db.one("SELECT * FROM items WHERE id=%s AND kind='product' FOR UPDATE",
                      (request.form.get("item_id", type=int),))
        if not item:
            raise UserError("Choose a product.")
        reason = request.form.get("reason")
        if reason not in ("purchase", "damage", "used", "count"):
            raise UserError("Choose a reason.")
        quantity = number(request.form.get("quantity"), "Quantity",
                          allow_zero=reason == "count")
        unit_cost, supplier_id = None, None
        if reason == "purchase":
            change = quantity
            supplier_id = request.form.get("supplier_id", type=int) or None
            unit_cost = number(request.form.get("unit_cost") or item["cost"], "Unit cost")
            # weighted average cost keeps profit reports honest
            have = max(item["stock"], 0)
            average = money((have * item["cost"] + quantity * unit_cost) / (have + quantity))
            db.execute("UPDATE items SET cost=%s WHERE id=%s", (average, item["id"]))
        elif reason == "count":
            change = quantity - item["stock"]
        else:
            change = -quantity
        if item["stock"] + change < 0:
            raise UserError("Stock cannot go below zero.")
        db.execute("UPDATE items SET stock=stock+%s WHERE id=%s", (change, item["id"]))
        db.execute(
            "INSERT INTO stock_moves (item_id, quantity, reason, reference, supplier_id, "
            "unit_cost, user_id, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (item["id"], change, reason, request.form.get("reference", "").strip()[:100],
             supplier_id, unit_cost, g.user["id"], now()))
        audit(f"Stock {reason}: {item['name']} {change}")
        db.commit()
        flash("Stock updated.", "success")
        return redirect(url_for("catalogue.stock"))
    products = db.query("SELECT * FROM items WHERE kind='product' AND active=1 ORDER BY name")
    moves = db.query(
        "SELECT m.*, i.name AS item, u.full_name AS who, s.name AS supplier FROM stock_moves m "
        "JOIN items i ON i.id=m.item_id JOIN users u ON u.id=m.user_id "
        "LEFT JOIN suppliers s ON s.id=m.supplier_id ORDER BY m.id DESC LIMIT 100")
    value = sum((p["stock"] * p["cost"] for p in products), money(0))
    return render_template("stock.html", products=products, moves=moves, value=value,
                           suppliers=db.query("SELECT * FROM suppliers ORDER BY name"))


@bp.route("/suppliers", methods=["GET", "POST"])
@login_required(*MANAGERS)
def suppliers():
    if request.method == "POST":
        form = request.form
        phone = form.get("phone", "").strip()[:20]
        db.execute("INSERT INTO suppliers (name, phone, email, kra_pin) VALUES (%s,%s,%s,%s)",
                   (required(form, "name"), phone, form.get("email", "").strip(),
                    form.get("kra_pin", "").strip().upper()))
        audit(f"Added supplier {form['name']}")
        db.commit()
        flash("Supplier saved.", "success")
        return redirect(url_for("catalogue.suppliers"))
    return render_template("suppliers.html",
                           suppliers=db.query("SELECT * FROM suppliers ORDER BY name"))
