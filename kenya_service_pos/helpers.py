"""Shared helpers: money, time, login rules, validation and audit trail."""
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

import db

EAT = timezone(timedelta(hours=3))  # East Africa Time
ROLES = ("admin", "manager", "cashier", "attendant")
DEFAULT_SETTINGS = {
    "business_name": "My Service Business",
    "address": "Moi Avenue, Nairobi",
    "phone": "0700 000 000",
    "kra_pin": "",
    "vat_registered": "0",
    "vat_rate": "16",
    "till_number": "",
    "max_cashier_discount": "10",
    "points_per_kes": "100",
    "receipt_footer": "Asante! Karibu tena.",
}


class UserError(Exception):
    """A problem the user can fix; its message is shown on screen."""


def now():
    return datetime.now(EAT).replace(tzinfo=None, microsecond=0)


def today():
    return now().date()


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def number(value, label="Amount", minimum=0, allow_zero=True):
    """Parse a decimal from user input, rejecting bad or negative values."""
    try:
        parsed = Decimal(str("" if value is None else value).strip() or "0")
    except InvalidOperation:
        raise UserError(f"{label} must be a number.")
    if not parsed.is_finite() or parsed > Decimal("100000000"):
        raise UserError(f"{label} is out of range.")
    if parsed < minimum or (not allow_zero and parsed == 0):
        raise UserError(f"{label} is too small.")
    return money(parsed)


def required(form, name, label=None):
    value = (form.get(name) or "").strip()
    if not value:
        raise UserError(f"{label or name.replace('_', ' ').title()} is required.")
    return value


def kenyan_phone(value):
    """Return a phone number as 2547XXXXXXXX or 2541XXXXXXXX."""
    digits = re.sub(r"[\s\-+()]", "", value or "")
    if digits.startswith("0"):
        digits = "254" + digits[1:]
    elif len(digits) == 9:
        digits = "254" + digits
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise UserError("Enter a valid Kenyan phone number, e.g. 0712 345 678.")
    return digits


def parse_datetime(value, label="Date and time"):
    try:
        return datetime.fromisoformat((value or "").strip()).replace(tzinfo=None)
    except ValueError:
        raise UserError(f"{label} is not valid.")


def date_range():
    """Read ?from=&to= and return (start_date, end_date, start_dt, end_dt)."""
    def parse(name, fallback):
        try:
            return date.fromisoformat(request.args.get(name, ""))
        except ValueError:
            return fallback

    start = parse("from", today().replace(day=1))
    end = parse("to", today())
    if end < start:
        start, end = end, start
    start_dt = datetime.combine(start, datetime.min.time())
    end_dt = datetime.combine(end + timedelta(days=1), datetime.min.time())
    return start, end, start_dt, end_dt


def settings():
    if "settings" not in g:
        values = dict(DEFAULT_SETTINGS)
        values.update({r["name"]: r["value"] for r in db.query("SELECT * FROM settings")})
        g.settings = values
    return g.settings


def audit(action):
    db.execute(
        "INSERT INTO audit_log (user_id, action, created_at) VALUES (%s, %s, %s)",
        (session.get("user_id"), action[:255], now()),
    )


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
    expected = session.get("csrf", "")
    if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
        abort(400, "Your session expired. Refresh the page and try again.")


def login_required(*roles):
    """Require a logged in user; optionally limit to certain roles."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if roles and g.user["role"] not in roles:
                flash("You do not have permission to open that page.", "error")
                return redirect(url_for("main.dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


def open_shift(user_id):
    return db.one("SELECT * FROM shifts WHERE user_id=%s AND closed_at IS NULL", (user_id,))


def cash_move(shift_id, amount, reason):
    db.execute(
        "INSERT INTO cash_moves (shift_id, amount, reason, created_at) VALUES (%s,%s,%s,%s)",
        (shift_id, amount, reason[:150], now()),
    )


def staff_list():
    return db.query("SELECT id, full_name, role FROM users WHERE active=1 ORDER BY full_name")


def customer_list():
    return db.query("SELECT id, name, phone FROM customers ORDER BY name")


def service_list():
    return db.query("SELECT * FROM items WHERE kind='service' AND active=1 ORDER BY name")
