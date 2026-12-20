"""Shopping cart, checkout and order history."""
from flask import (Blueprint, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)

from .. import recommender
from ..decorators import login_required
from ..extensions import db
from ..models import CartItem, Order, Product
from ..services import cart_summary, notify, place_order
from ..tracking import log_event, track

bp = Blueprint("cart", __name__)
PAYMENTS = ["Cash on Delivery", "Card (demo)", "Bank Transfer"]


def _payload():
    return request.get_json(silent=True) or request.form


def _respond(ok, message, **extra):
    """JSON for the fetch() calls, redirect + flash for plain form posts."""
    if request.is_json:
        return jsonify(ok=ok, message=message, **extra), (200 if ok else 400)
    flash(message, "success" if ok else "error")
    return redirect(request.referrer or url_for("cart.view"))


def _count():
    return sum(i.quantity for i in CartItem.query.filter_by(user_id=g.user.id).all())


@bp.route("/cart")
@login_required
def view():
    summary = cart_summary(g.user, session.get("coupon"))
    ids = [l["product"].id for l in summary["lines"]]
    suggestions = [p for p in recommender.trending(8) if p.id not in ids][:4]
    return render_template("cart.html", s=summary, suggestions=suggestions)


@bp.route("/cart/add", methods=["POST"])
@login_required
def add():
    data = _payload()
    try:
        pid, qty = int(data.get("product_id")), max(1, min(int(data.get("qty", 1)), 10))
    except (TypeError, ValueError):
        return _respond(False, "Invalid product.")
    p = db.session.get(Product, pid)
    if not p or not p.is_active:
        return _respond(False, "That product is no longer available.")
    if not p.in_stock:
        return _respond(False, f"Sorry, {p.name} is out of stock.")
    item = CartItem.query.filter_by(user_id=g.user.id, product_id=pid).first()
    if item:
        item.quantity = min(item.quantity + qty, p.stock)
    else:
        db.session.add(CartItem(user_id=g.user.id, product_id=pid, quantity=min(qty, p.stock)))
    db.session.commit()
    track("add_to_cart", pid)
    return _respond(True, f"Added {p.name} to your cart", count=_count())


@bp.route("/cart/update", methods=["POST"])
@login_required
def update():
    pid = request.form.get("product_id", type=int)
    qty = request.form.get("qty", type=int)
    item = CartItem.query.filter_by(user_id=g.user.id, product_id=pid).first()
    if not item or qty is None:
        flash("Item not found in your cart.", "error")
        return redirect(url_for("cart.view"))
    if qty <= 0:
        db.session.delete(item)
    else:
        item.quantity = min(qty, item.product.stock or 1, 10)
    db.session.commit()
    return redirect(url_for("cart.view"))


@bp.route("/cart/remove", methods=["POST"])
@login_required
def remove():
    pid = request.form.get("product_id", type=int)
    item = CartItem.query.filter_by(user_id=g.user.id, product_id=pid).first()
    if item:
        db.session.delete(item)
        db.session.commit()
        flash("Item removed from your cart.", "info")
    return redirect(url_for("cart.view"))


@bp.route("/cart/coupon", methods=["POST"])
@login_required
def coupon():
    code = request.form.get("code", "").strip()
    if request.form.get("remove"):
        session.pop("coupon", None)
        flash("Coupon removed.", "info")
    elif cart_summary(g.user, code)["coupon"]:
        session["coupon"] = code
        flash("Coupon applied - enjoy the saving!", "success")
    else:
        flash("Sorry, that coupon code isn't valid.", "error")
    return redirect(request.referrer or url_for("cart.view"))


@bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    summary = cart_summary(g.user, session.get("coupon"))
    if not summary["lines"]:
        flash("Your cart is empty.", "info")
        return redirect(url_for("shop.shop"))
    form = {"name": g.user.name, "phone": g.user.phone, "address": g.user.address,
            "city": g.user.city, "payment": PAYMENTS[0]}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("name", "phone", "address", "city", "payment")}
        if not all(form[k] for k in ("name", "phone", "address", "city")):
            flash("Please complete all delivery details.", "error")
        elif form["payment"] not in PAYMENTS:
            flash("Please choose a payment method.", "error")
        else:
            try:
                order = place_order(g.user, form, form["payment"], session.get("coupon"))
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(url_for("cart.view"))
            session.pop("coupon", None)
            log_event("info", "order", f"Order {order.number} placed by {g.user.email}")
            return redirect(url_for("cart.order_detail", number=order.number, placed=1))
    return render_template("checkout.html", s=summary, form=form, payments=PAYMENTS)


# --------------------------------------------------------------------------- #
#  Orders
# --------------------------------------------------------------------------- #
@bp.route("/orders")
@login_required
def orders():
    rows = Order.query.filter_by(user_id=g.user.id).order_by(Order.created_at.desc()).all()
    return render_template("orders.html", orders=rows)


def _own_order(number):
    order = Order.query.filter_by(number=number).first_or_404()
    if order.user_id != g.user.id and not g.user.is_admin:
        abort(404)
    return order


@bp.route("/orders/<number>")
@login_required
def order_detail(number):
    return render_template("order_detail.html", order=_own_order(number),
                           placed=bool(request.args.get("placed")))


@bp.route("/orders/<number>/cancel", methods=["POST"])
@login_required
def cancel(number):
    order = _own_order(number)
    if order.status not in ("Pending", "Processing"):
        flash("This order can no longer be cancelled.", "error")
    else:
        order.status = "Cancelled"
        for item in order.items:                      # put stock back
            if item.product:
                item.product.stock += item.quantity
                item.product.sales_count = max(0, (item.product.sales_count or 0) - item.quantity)
        db.session.commit()
        recommender.invalidate()
        notify(order.user_id, f"Order {order.number} cancelled",
               "Your order was cancelled as requested.", "order", f"/orders/{order.number}")
        log_event("info", "order", f"Order {order.number} cancelled by {g.user.email}")
        flash("Your order has been cancelled.", "info")
    return redirect(url_for("cart.order_detail", number=number))
