"""Authentication, customer dashboard, profile and notifications."""
import re
from collections import defaultdict
from datetime import timedelta

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)

from .. import recommender
from ..config import Config
from ..decorators import login_required
from ..docstore import docs, utcnow
from ..extensions import db
from ..models import Category, Notification, Order, Product, WishlistItem
from ..models import User, utcnow as now
from ..services import notify, notify_admins, safe_next, setting_int
from ..tracking import log_event, recently_viewed

bp = Blueprint("account", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _password_error(pw):
    if len(pw) < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        return "Password needs at least one letter and one number."
    return None


def _sign_in(user):
    session.clear()                         # new session id = no session fixation
    session["uid"] = user.id
    session.permanent = True
    user.last_login = now()
    db.session.commit()


# --------------------------------------------------------------------------- #
#  Register / login / logout
# --------------------------------------------------------------------------- #
@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("account.dashboard"))
    categories = Category.query.order_by(Category.id).all()
    if request.method == "POST":
        f = request.form
        name, email = f.get("name", "").strip(), f.get("email", "").strip().lower()
        pw, confirm = f.get("password", ""), f.get("confirm", "")
        prefs = [s for s in f.getlist("preferences") if Category.query.filter_by(slug=s).first()]
        error = None
        if len(name) < 2:
            error = "Please enter your full name."
        elif not EMAIL_RE.match(email):
            error = "Please enter a valid e-mail address."
        elif _password_error(pw):
            error = _password_error(pw)
        elif pw != confirm:
            error = "Passwords don't match."
        elif User.query.filter_by(email=email).first():
            error = "An account with that e-mail already exists."
        if error:
            flash(error, "error")
            return render_template("account/register.html", categories=categories, form=f), 400
        user = User(name=name, email=email, preferences=",".join(prefs), role="customer")
        user.set_password(pw)
        db.session.add(user)
        db.session.commit()
        _sign_in(user)
        notify(user.id, f"Welcome to NEXORA, {user.first_name}!",
               "Use code NEXORA10 for 10% off your first order.", "offer", "/shop?deals=1")
        log_event("info", "auth", f"New account: {email}")
        flash("Account created - welcome aboard!", "success")
        return redirect(url_for("account.dashboard"))
    return render_template("account/register.html", categories=categories, form=request.form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("account.dashboard"))
    nxt = safe_next(request.values.get("next"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        window = utcnow() - timedelta(minutes=15)
        failures = docs().count("logs", {"kind": "auth_failed", "email": email}, since=window)
        if failures >= Config.MAX_FAILED_LOGINS:
            flash("Too many failed attempts. Please wait 15 minutes and try again.", "error")
            return render_template("account/login.html", next=nxt), 429
        user = User.query.filter_by(email=email).first()
        if user and user.is_active and user.check_password(password):
            _sign_in(user)
            log_event("info", "auth", f"Login: {email}")
            flash(f"Welcome back, {user.first_name}!", "success")
            if user.is_admin and not nxt:
                return redirect(url_for("admin.dashboard"))
            return redirect(nxt or url_for("main.home"))
        log_event("warning", "auth_failed", f"Failed login for {email or '(blank)'}", email=email)
        if failures + 1 == Config.MAX_FAILED_LOGINS:
            notify_admins("Anomaly: repeated failed logins",
                          f"{Config.MAX_FAILED_LOGINS} failed sign-ins for {email} in 15 minutes.",
                          "/admin/system")
        flash("Incorrect e-mail or password.", "error")
        return render_template("account/login.html", next=nxt, email=email), 401
    return render_template("account/login.html", next=nxt)


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user:
        log_event("info", "auth", f"Logout: {g.user.email}")
    session.clear()
    flash("You've been signed out. See you soon!", "info")
    return redirect(url_for("main.home"))


# --------------------------------------------------------------------------- #
#  Customer dashboard & profile
# --------------------------------------------------------------------------- #
@bp.route("/account")
@login_required
def dashboard():
    orders = Order.query.filter_by(user_id=g.user.id).order_by(Order.created_at.desc()).all()
    valid = [o for o in orders if o.status != "Cancelled"]
    spend = defaultdict(int)
    for o in valid:
        for item in o.items:
            if item.product:
                spend[item.product.category.name] += item.price * item.quantity
    recent_ids = recently_viewed(8)
    recent = {p.id: p for p in Product.query.filter(Product.id.in_(recent_ids)).all()} if recent_ids else {}
    return render_template(
        "account/dashboard.html",
        orders=orders[:4], total_orders=len(orders),
        total_spent=sum(o.total for o in valid),
        wishlist_count=WishlistItem.query.filter_by(user_id=g.user.id).count(),
        recs=recommender.recommend_for_user(g.user, 8),
        interests=recommender.interest_profile(g.user),
        recent=[recent[i] for i in recent_ids if i in recent],
        spend={"labels": list(spend.keys()), "values": list(spend.values())},
        purchased=sorted({i.product for o in valid for i in o.items if i.product},
                         key=lambda p: p.name)[:6])


@bp.route("/account/profile", methods=["GET", "POST"])
@login_required
def profile():
    categories = Category.query.order_by(Category.id).all()
    if request.method == "POST":
        f = request.form
        name = f.get("name", "").strip()
        if len(name) < 2:
            flash("Please enter your name.", "error")
        else:
            g.user.name = name
            g.user.phone = f.get("phone", "").strip()[:30]
            g.user.address = f.get("address", "").strip()[:255]
            g.user.city = f.get("city", "").strip()[:80]
            g.user.preferences = ",".join(
                s for s in f.getlist("preferences") if Category.query.filter_by(slug=s).first())
            db.session.commit()
            recommender.invalidate()
            flash("Profile updated.", "success")
            return redirect(url_for("account.profile"))
    return render_template("account/profile.html", categories=categories)


@bp.route("/account/password", methods=["POST"])
@login_required
def change_password():
    f = request.form
    if not g.user.check_password(f.get("current", "")):
        flash("Your current password is incorrect.", "error")
    elif _password_error(f.get("new", "")):
        flash(_password_error(f.get("new", "")), "error")
    elif f.get("new") != f.get("confirm"):
        flash("The new passwords don't match.", "error")
    else:
        g.user.set_password(f["new"])
        db.session.commit()
        log_event("info", "auth", f"Password changed: {g.user.email}")
        flash("Password updated.", "success")
    return redirect(url_for("account.profile") + "#security")


# --------------------------------------------------------------------------- #
#  Notifications
# --------------------------------------------------------------------------- #
@bp.route("/notifications")
@login_required
def notifications():
    items = (Notification.query.filter_by(user_id=g.user.id)
             .order_by(Notification.created_at.desc()).limit(60).all())
    return render_template("account/notifications.html", items=items)


@bp.route("/notifications/read", methods=["POST"])
@login_required
def mark_read():
    Notification.query.filter_by(user_id=g.user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(url_for("account.notifications"))
