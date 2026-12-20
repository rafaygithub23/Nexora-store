"""NEXORA - electronics store (Flask application factory)."""
import logging
import os
import secrets
import time

import click
from flask import Flask, abort, g, render_template, request, session

from . import monitor
from .config import Config
from .docstore import init_docstore
from .extensions import db


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    os.makedirs(app.instance_path, exist_ok=True)
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(app.instance_path, "nexora.db")
    app.config["DOCSTORE_PATH"] = os.path.join(app.instance_path, "documents.db")
    if test_config:
        app.config.update(test_config)

    logging.basicConfig(level=logging.INFO)
    handler = logging.FileHandler(os.path.join(app.instance_path, "nexora.log"))
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger("nexora").addHandler(handler)

    db.init_app(app)
    init_docstore(app)

    from .blueprints import account, admin, api, cart, main, shop
    for module in (main, shop, account, cart, api, admin):
        app.register_blueprint(module.bp)

    register_hooks(app)
    register_filters(app)
    register_errors(app)
    register_cli(app)

    with app.app_context():
        from .models import User
        db.create_all()
        if app.config["SEED_ON_FIRST_RUN"] and User.query.count() == 0:
            from .seed import seed_all
            stats = seed_all()
            app.logger.info("Seeded demo data: %s", stats)
    return app


# --------------------------------------------------------------------------- #
def register_hooks(app):
    from .models import Notification, User
    from .services import all_settings, cart_summary
    from .tracking import log_event

    @app.before_request
    def load_request_state():
        g.start = time.perf_counter()
        uid = session.get("uid")
        g.user = db.session.get(User, uid) if uid else None
        if g.user and not g.user.is_active:
            session.clear()
            g.user = None
        if "sid" not in session:
            session["sid"] = secrets.token_hex(8)
        # CSRF protection for every state-changing request
        if request.method == "POST":
            sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
            if not sent or sent != session.get("_csrf"):
                abort(400, "Your session expired - please go back, refresh the page and try again.")

    @app.after_request
    def record_timing(response):
        if request.endpoint and request.endpoint != "static" and hasattr(g, "start"):
            ms = (time.perf_counter() - g.start) * 1000
            monitor.record(request.path, ms, response.status_code)
            if ms > 1500 and not request.path.startswith("/admin/system"):
                log_event("warning", "performance", f"Slow request {request.path} took {ms:.0f} ms")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    @app.context_processor
    def inject_globals():
        from .models import Category
        user = getattr(g, "user", None)
        cart_count = unread = 0
        wishlist_ids = set()
        if user:
            from .models import CartItem, WishlistItem
            wishlist_ids = {w.product_id for w in WishlistItem.query.filter_by(user_id=user.id).all()}
            cart_count = sum(i.quantity for i in CartItem.query.filter_by(user_id=user.id).all())
            unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_hex(16)
        return {
            "current_user": user,
            "cart_count": cart_count,
            "unread_count": unread,
            "wishlist_ids": wishlist_ids,
            "nav_categories": Category.query.order_by(Category.id).all(),
            "site": all_settings(),
            "csrf_token": lambda: session["_csrf"],
        }


def register_filters(app):
    @app.template_filter("money")
    def money(value):
        return "Rs. {:,}".format(int(value or 0))

    @app.template_filter("dt")
    def dt(value, fmt="%d %b %Y"):
        return value.strftime(fmt) if value else ""

    @app.template_filter("ago")
    def ago(value):
        if not value:
            return ""
        from .models import utcnow
        s = int((utcnow() - value).total_seconds())
        for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
            if s >= size:
                return f"{s // size}{unit} ago"
        return "just now"


def register_errors(app):
    from .tracking import log_event

    @app.errorhandler(404)
    def not_found(_):
        return render_template("error.html", code=404, title="Page not found",
                               message="The page you're looking for has moved or never existed."), 404

    @app.errorhandler(403)
    def forbidden(_):
        return render_template("error.html", code=403, title="Access denied",
                               message="You don't have permission to view this page."), 403

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400, title="Something went wrong",
                               message=getattr(err, "description", "Bad request.")), 400

    @app.errorhandler(500)
    def server_error(err):
        db.session.rollback()
        try:
            log_event("error", "exception", f"{request.method} {request.path}: {err}")
        except Exception:                                          # noqa: BLE001
            pass
        return render_template("error.html", code=500, title="We hit a snag",
                               message="Something went wrong on our side. It has been logged."), 500


def register_cli(app):
    @app.cli.command("seed")
    @click.option("--reset", is_flag=True, help="Wipe existing data first.")
    def seed_command(reset):
        """Fill the database with demo data."""
        from .seed import seed_all
        click.echo(seed_all(reset=reset))
