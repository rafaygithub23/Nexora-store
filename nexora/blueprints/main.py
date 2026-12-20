"""Public marketing pages: home, categories, about, contact, help, newsletter."""
import re

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   url_for)
from sqlalchemy import func

from .. import recommender
from ..docstore import docs
from ..extensions import db
from ..models import Category, Order, Product, User
from ..services import safe_next
from ..tracking import log_event, recently_viewed

bp = Blueprint("main", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.route("/")
def home():
    active = Product.query.filter_by(is_active=True)
    featured = (active.filter_by(featured=True)
                .order_by(Product.sales_count.desc()).limit(8).all())
    deals = [p for p in active.filter(Product.old_price.isnot(None)).all() if p.discount_pct >= 8]
    deals = sorted(deals, key=lambda p: -p.discount_pct)[:4]
    newest = active.order_by(Product.created_at.desc()).limit(4).all()
    recs = recommender.recommend_for_user(g.user, 8) if g.user else []
    recent = (Product.query.filter(Product.id.in_(recently_viewed(4))).all()
              if recently_viewed(4) else [])
    stats = {
        "products": active.count(),
        "customers": User.query.filter_by(role="customer").count(),
        "orders": Order.query.count(),
        "brands": db.session.query(func.count(func.distinct(Product.brand))).scalar(),
    }
    brands = sorted(b for (b,) in db.session.query(Product.brand).filter(
        Product.is_active.is_(True)).distinct())
    names = {p.id: p.name for p in Product.query.all()}
    testimonials = [dict(r, product=names.get(r["product_id"], ""))
                    for r in docs().find("reviews", {"rating": 5}, limit=40)
                    if len(r.get("comment", "")) > 25][:3]
    return render_template("home.html", brands=brands, testimonials=testimonials, featured=featured, deals=deals, newest=newest,
                           recs=recs, trending=recommender.trending(8), recent=recent,
                           stats=stats, categories=Category.query.order_by(Category.id).all())


@bp.route("/categories")
def categories():
    return render_template("categories.html",
                           categories=Category.query.order_by(Category.id).all())


@bp.route("/about")
def about():
    stats = {
        "products": Product.query.filter_by(is_active=True).count(),
        "categories": Category.query.count(),
        "brands": db.session.query(func.count(func.distinct(Product.brand))).scalar(),
        "customers": User.query.filter_by(role="customer").count(),
    }
    return render_template("about.html", stats=stats)


@bp.route("/help")
def help_center():
    return render_template("help.html")


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        data = {k: request.form.get(k, "").strip() for k in ("name", "email", "phone", "subject", "message")}
        if not all([data["name"], data["email"], data["message"]]):
            flash("Please fill in your name, e-mail and message.", "error")
        elif not EMAIL_RE.match(data["email"]):
            flash("That e-mail address doesn't look right.", "error")
        else:
            docs().insert("messages", {**data, "user_id": g.user.id if g.user else None})
            log_event("info", "contact", f"Message from {data['email']}")
            flash(f"Thanks {data['name'].split()[0]}! Your message has been received.", "success")
            return redirect(url_for("main.contact"))
    return render_template("contact.html")


@bp.route("/newsletter", methods=["POST"])
def newsletter():
    email = request.form.get("email", "").strip().lower()
    if not EMAIL_RE.match(email):
        flash("Please enter a valid e-mail address.", "error")
    elif docs().count("subscribers", {"email": email}):
        flash("You're already on the list - thank you!", "info")
    else:
        docs().insert("subscribers", {"email": email})
        flash("Subscribed! Watch your inbox for offers.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("main.home"))
