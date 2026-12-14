"""Huduma POS - point of sale for Kenyan service businesses."""
from flask import Flask, flash, g, redirect, render_template, request, session, url_for

import config
import db
from helpers import UserError, check_csrf, csrf_token, settings
from routes import admin, auth, catalogue, customers, finance, main, operations, pos


def create_app():
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=512 * 1024,
    )
    for module in (auth, main, pos, customers, operations, catalogue, finance, admin):
        app.register_blueprint(module.bp)
    app.teardown_appcontext(db.close_db)

    @app.before_request
    def load_user():
        g.user = None
        if request.endpoint in ("static", "pos.mpesa_callback"):
            return
        if session.get("user_id"):
            g.user = db.one("SELECT * FROM users WHERE id=%s AND active=1", (session["user_id"],))
        if request.method == "POST":
            check_csrf()

    @app.context_processor
    def inject():
        if request.endpoint == "static":
            return {}
        return {"user": g.get("user"), "biz": settings(), "csrf_token": csrf_token}

    @app.template_filter("kes")
    def kes(value):
        return f"KES {float(value or 0):,.2f}"

    @app.template_filter("qty")
    def qty(value):
        return f"{float(value or 0):g}"

    @app.template_filter("when")
    def when(value):
        if not value:
            return "-"
        return value.strftime("%d %b %Y %H:%M") if hasattr(value, "strftime") else str(value)

    @app.errorhandler(UserError)
    def user_error(error):
        db.rollback()
        flash(str(error), "error")
        return redirect(request.referrer or url_for("main.dashboard"))

    @app.errorhandler(400)
    @app.errorhandler(404)
    def http_error(error):
        return render_template("error.html", error=error), error.code

    return app


db.init_schema()
app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
