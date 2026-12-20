"""Admin control panel: dashboard, catalogue, users, orders, reports, settings, system."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime

from flask import (Blueprint, Response, current_app, flash, g, redirect,
                   render_template, request, url_for)

from .. import analytics, monitor, recommender
from ..decorators import admin_required
from ..docstore import docs
from ..extensions import db
from ..models import (ORDER_STATUSES, CartItem, Category, Notification, Order,
                      Product, User, WishlistItem)
from ..services import (DEFAULT_SETTINGS, all_settings, notify, notify_admins,
                        set_setting, slugify, unique_slug)
from ..tracking import log_event

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@admin_required
def _guard():
    """Every admin route requires an admin session."""


# --------------------------------------------------------------------------- #
#  Dashboard
# --------------------------------------------------------------------------- #
@bp.route("/")
def dashboard():
    charts = {
        "sales": analytics.sales_series(30),
        "category": analytics.revenue_by_category(),
        "status": analytics.status_counts(),
        "activity": analytics.activity_summary(14),
    }
    return render_template(
        "admin/dashboard.html", k=analytics.kpis(), charts=charts,
        top_products=analytics.top_products(5), searches=analytics.top_searches(6),
        recent_orders=Order.query.order_by(Order.created_at.desc()).limit(6).all(),
        low_stock=(Product.query.filter(Product.is_active.is_(True), Product.stock <= 5)
                   .order_by(Product.stock).limit(6).all()),
        health=monitor.snapshot(), uptime=monitor.format_uptime)


# --------------------------------------------------------------------------- #
#  Products & categories
# --------------------------------------------------------------------------- #
@bp.route("/products")
def products():
    q = request.args.get("q", "").strip()
    cat = request.args.get("category", type=int)
    query = Product.query.filter_by(is_active=True)
    if q:
        query = query.filter(Product.name.ilike(f"%{q}%") | Product.brand.ilike(f"%{q}%"))
    if cat:
        query = query.filter_by(category_id=cat)
    page = max(request.args.get("page", 1, type=int), 1)
    pagination = query.order_by(Product.id.desc()).paginate(page=page, per_page=15, error_out=False)
    return render_template("admin/products.html", pagination=pagination, q=q, cat=cat,
                           categories=Category.query.order_by(Category.name).all())


def _parse_specs(text):
    specs = {}
    for line in text.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            if key.strip() and value.strip():
                specs[key.strip()] = value.strip()
    return specs


def _fill_product(p, f):
    """Validate the product form and copy it onto `p`. Returns an error string or None."""
    name, brand = f.get("name", "").strip(), f.get("brand", "").strip()
    price, stock = f.get("price", type=int), f.get("stock", type=int)
    old_price = f.get("old_price", type=int)
    category = db.session.get(Category, f.get("category_id", type=int) or 0)
    if not name or not brand:
        return "Name and brand are required."
    if not category:
        return "Please choose a category."
    if price is None or price <= 0:
        return "Enter a valid price."
    if stock is None or stock < 0:
        return "Enter a valid stock quantity."
    if old_price and old_price <= price:
        return "The old price must be higher than the current price (or leave it blank)."
    p.name, p.brand, p.category_id = name, brand, category.id
    p.price, p.old_price, p.stock = price, old_price or None, stock
    p.badge = f.get("badge", "").strip()[:30]
    p.featured = bool(f.get("featured"))
    p.image_url = f.get("image_url", "").strip()[:500]
    p.description = f.get("description", "").strip()
    p.specs_json = json.dumps(_parse_specs(f.get("specs", "")))
    return None


@bp.route("/products/new", methods=["GET", "POST"])
def product_new():
    p = Product()
    if request.method == "POST":
        error = _fill_product(p, request.form)
        if error:
            flash(error, "error")
        else:
            p.slug = unique_slug(p.name)
            db.session.add(p)
            db.session.commit()
            recommender.invalidate()
            log_event("info", "admin", f"Product created: {p.name}")
            flash(f"“{p.name}” was added to the catalogue.", "success")
            return redirect(url_for("admin.products"))
    return render_template("admin/product_form.html", product=p, form=request.form,
                           categories=Category.query.order_by(Category.name).all(), is_new=True)


@bp.route("/products/<int:pid>/edit", methods=["GET", "POST"])
def product_edit(pid):
    p = db.get_or_404(Product, pid)
    if request.method == "POST":
        error = _fill_product(p, request.form)
        if error:
            flash(error, "error")
            db.session.rollback()
        else:
            p.slug = unique_slug(p.name, ignore_id=p.id)
            db.session.commit()
            recommender.invalidate()
            log_event("info", "admin", f"Product updated: {p.name}")
            flash("Product updated.", "success")
            return redirect(url_for("admin.products"))
    return render_template("admin/product_form.html", product=p, form=request.form,
                           categories=Category.query.order_by(Category.name).all(), is_new=False)


@bp.route("/products/<int:pid>/delete", methods=["POST"])
def product_delete(pid):
    """Soft delete: hides the product but keeps order history intact."""
    p = db.get_or_404(Product, pid)
    p.is_active = False
    CartItem.query.filter_by(product_id=p.id).delete()
    WishlistItem.query.filter_by(product_id=p.id).delete()
    db.session.commit()
    recommender.invalidate()
    log_event("warning", "admin", f"Product deleted: {p.name}")
    flash(f"“{p.name}” was removed from the store.", "info")
    return redirect(url_for("admin.products"))


@bp.route("/categories", methods=["GET", "POST"])
def categories():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        slug = slugify(name)
        if not name:
            flash("Give the category a name.", "error")
        elif Category.query.filter_by(slug=slug).first():
            flash("That category already exists.", "error")
        else:
            icon = request.form.get("icon", "").strip() or "fa-microchip"
            db.session.add(Category(name=name, slug=slug, icon=icon if icon.startswith("fa-") else "fa-" + icon,
                                    tagline=request.form.get("tagline", "").strip()[:160]))
            db.session.commit()
            flash("Category added.", "success")
        return redirect(url_for("admin.categories"))
    return render_template("admin/categories.html", categories=Category.query.order_by(Category.id).all())


@bp.route("/categories/<int:cid>/delete", methods=["POST"])
def category_delete(cid):
    c = db.get_or_404(Category, cid)
    if c.products:
        flash("Move or delete the products in this category first.", "error")
    else:
        db.session.delete(c)
        db.session.commit()
        flash("Category deleted.", "info")
    return redirect(url_for("admin.categories"))


# --------------------------------------------------------------------------- #
#  Users
# --------------------------------------------------------------------------- #
@bp.route("/users")
def users():
    q = request.args.get("q", "").strip()
    query = User.query
    if q:
        query = query.filter(User.name.ilike(f"%{q}%") | User.email.ilike(f"%{q}%"))
    rows = query.order_by(User.created_at.desc()).all()
    spend = {r.user_id: r.total for r in db.session.query(
        Order.user_id.label("user_id"), db.func.sum(Order.total).label("total"))
        .filter(Order.status != "Cancelled").group_by(Order.user_id)}
    return render_template("admin/users.html", users=rows, spend=spend, q=q)


@bp.route("/users/<int:uid>/update", methods=["POST"])
def user_update(uid):
    user = db.get_or_404(User, uid)
    action = request.form.get("action")
    if user.id == g.user.id:
        flash("You can't change your own role or status.", "error")
    elif action == "toggle":
        user.is_active = not user.is_active
        flash(f"{user.name} is now {'active' if user.is_active else 'deactivated'}.", "success")
    elif action == "role":
        user.role = "admin" if user.role == "customer" else "customer"
        flash(f"{user.name} is now {'an admin' if user.is_admin else 'a customer'}.", "success")
    db.session.commit()
    log_event("warning", "admin", f"User {user.email} updated ({action}) by {g.user.email}")
    return redirect(url_for("admin.users"))


# --------------------------------------------------------------------------- #
#  Orders
# --------------------------------------------------------------------------- #
@bp.route("/orders")
def orders():
    status = request.args.get("status", "")
    query = Order.query
    if status in ORDER_STATUSES:
        query = query.filter_by(status=status)
    page = max(request.args.get("page", 1, type=int), 1)
    pagination = query.order_by(Order.created_at.desc()).paginate(page=page, per_page=15, error_out=False)
    return render_template("admin/orders.html", pagination=pagination, status=status,
                           statuses=ORDER_STATUSES)


@bp.route("/orders/<int:oid>", methods=["GET", "POST"])
def order_detail(oid):
    order = db.get_or_404(Order, oid)
    if request.method == "POST":
        new = request.form.get("status")
        if new in ORDER_STATUSES and new != order.status:
            if new == "Cancelled" and order.status != "Cancelled":
                for item in order.items:
                    if item.product:
                        item.product.stock += item.quantity
            order.status = new
            db.session.commit()
            recommender.invalidate()
            notify(order.user_id, f"Order {order.number} is now {new}",
                   "Tap to see the latest on your order.", "order", f"/orders/{order.number}")
            log_event("info", "admin", f"Order {order.number} -> {new}")
            flash(f"Order marked as {new} and the customer was notified.", "success")
        return redirect(url_for("admin.order_detail", oid=oid))
    return render_template("admin/order_detail.html", order=order, statuses=ORDER_STATUSES)


# --------------------------------------------------------------------------- #
#  Reports
# --------------------------------------------------------------------------- #
@bp.route("/reports")
def reports():
    kind = request.args.get("kind", "sales")
    if kind not in analytics.REPORTS:
        kind = "sales"
    df = analytics.REPORTS[kind]()
    extra = {}
    if kind == "sales":
        extra["chart"] = analytics.sales_series(30)
    elif kind == "products":
        extra["chart"] = analytics.revenue_by_category()
    else:
        extra["time_on_pages"] = analytics.time_on_pages()
        extra["chart"] = analytics.activity_summary(14)
    return render_template("admin/reports.html", kind=kind, columns=list(df.columns),
                           rows=df.to_dict("records"), extra=extra,
                           searches=analytics.top_searches(8))


@bp.route("/reports/<kind>.csv")
def report_csv(kind):
    if kind not in analytics.REPORTS:
        return redirect(url_for("admin.reports"))
    csv = analytics.REPORTS[kind]().to_csv(index=False)
    stamp = datetime.utcnow().strftime("%Y%m%d")
    return Response(csv, mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=nexora-{kind}-{stamp}.csv"})


# --------------------------------------------------------------------------- #
#  Settings & broadcast notifications
# --------------------------------------------------------------------------- #
@bp.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        f = request.form
        try:
            weights = [float(f[k]) for k in ("rec_w_collab", "rec_w_content", "rec_w_trending")]
            if min(weights) < 0 or sum(weights) <= 0:
                raise ValueError
            for key in ("coupon_percent", "free_shipping_threshold", "shipping_fee"):
                if int(f[key]) < 0:
                    raise ValueError
        except (KeyError, ValueError):
            flash("Please enter valid, non-negative numbers (weights must not all be zero).", "error")
            return redirect(url_for("admin.settings"))
        for key in DEFAULT_SETTINGS:
            if key in f:
                set_setting(key, f[key].strip())
        db.session.commit()
        recommender.invalidate()
        log_event("info", "admin", "Settings updated")
        flash("Settings saved. Recommendations will refresh immediately.", "success")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", s=all_settings(),
                           customers=User.query.filter_by(role="customer").count())


@bp.route("/broadcast", methods=["POST"])
def broadcast():
    title = request.form.get("title", "").strip()[:160]
    message = request.form.get("message", "").strip()[:400]
    if not title:
        flash("A notification needs a title.", "error")
    else:
        customers = User.query.filter_by(role="customer", is_active=True).all()
        for u in customers:
            db.session.add(Notification(user_id=u.id, kind="offer", title=title,
                                        message=message, link=request.form.get("link", "/shop?deals=1")))
        db.session.commit()
        log_event("info", "admin", f"Broadcast sent to {len(customers)} customers: {title}")
        flash(f"Notification sent to {len(customers)} customers.", "success")
    return redirect(url_for("admin.settings") + "#broadcast")


# --------------------------------------------------------------------------- #
#  System: monitoring, logs, backups
# --------------------------------------------------------------------------- #
@bp.route("/system")
def system():
    level, kind = request.args.get("level", ""), request.args.get("kind", "")
    filters = {k: v for k, v in (("level", level), ("kind", kind)) if v}
    logs = docs().find("logs", filters, limit=80)
    backups_dir = os.path.join(current_app.instance_path, "backups")
    backups = sorted(os.listdir(backups_dir), reverse=True)[:6] if os.path.isdir(backups_dir) else []
    counts = {name: docs().count(name) for name in ("activity", "reviews", "logs", "messages", "subscribers")}
    return render_template("admin/system.html", health=monitor.snapshot(),
                           timeline=monitor.timeline(), uptime=monitor.format_uptime,
                           logs=logs, level=level, kind=kind, backups=backups, counts=counts,
                           docstore_name=docs().name,
                           db_name=db.engine.dialect.name)


@bp.route("/system/rebuild", methods=["POST"])
def rebuild_model():
    recommender.invalidate()
    recommender.trending(1)                      # forces a rebuild now
    log_event("info", "admin", "Recommendation model rebuilt")
    flash("Recommendation model rebuilt.", "success")
    return redirect(url_for("admin.system"))


@bp.route("/system/backup", methods=["POST"])
def backup():
    """Online backup of the SQLite files using SQLite's own backup API."""
    if db.engine.dialect.name != "sqlite":
        flash("Use SQL Server's native BACKUP DATABASE for this database.", "info")
        return redirect(url_for("admin.system"))
    target = os.path.join(current_app.instance_path, "backups", datetime.utcnow().strftime("%Y%m%d-%H%M%S"))
    os.makedirs(target, exist_ok=True)
    sources = {"nexora.db": db.engine.url.database}
    if hasattr(docs(), "path"):
        sources["documents.db"] = docs().path
    for name, path in sources.items():
        with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(os.path.join(target, name))) as dst:
            src.backup(dst)
    log_event("info", "backup", f"Backup created in {os.path.basename(target)}")
    flash("Backup created.", "success")
    return redirect(url_for("admin.system"))


@bp.route("/messages")
def messages():
    return render_template("admin/messages.html", messages=docs().find("messages", limit=100),
                           subscribers=docs().find("subscribers", limit=200))
