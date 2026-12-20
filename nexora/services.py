"""Business logic shared by several blueprints: settings, cart maths, orders, notifications."""
import random
import re

from flask import g, has_request_context

from .docstore import docs
from .extensions import db
from .models import (CartItem, Notification, Order, OrderItem, Product, Setting,
                     User, utcnow)

# --------------------------------------------------------------------------- #
#  Settings (editable from the admin panel)
# --------------------------------------------------------------------------- #
DEFAULT_SETTINGS = {
    "announcement": "Free delivery over Rs. 50,000  •  Use code NEXORA10 for 10% off your first order",
    "coupon_code": "NEXORA10",
    "coupon_percent": "10",
    "free_shipping_threshold": "50000",
    "shipping_fee": "500",
    "rec_w_collab": "0.45",      # collaborative filtering weight
    "rec_w_content": "0.35",     # content-based weight
    "rec_w_trending": "0.20",    # trending weight
}


def all_settings():
    """All settings merged with defaults (cached for the length of a request)."""
    if has_request_context() and hasattr(g, "_settings"):
        return g._settings
    data = dict(DEFAULT_SETTINGS)
    data.update({s.key: s.value for s in Setting.query.all()})
    if has_request_context():
        g._settings = data
    return data


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row:
        row.value = str(value)
    else:
        db.session.add(Setting(key=key, value=str(value)))
    if has_request_context() and hasattr(g, "_settings"):
        del g._settings


def setting_int(key):
    try:
        return int(float(all_settings()[key]))
    except (TypeError, ValueError):
        return int(DEFAULT_SETTINGS[key])


# --------------------------------------------------------------------------- #
#  Small helpers
# --------------------------------------------------------------------------- #
def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def unique_slug(name, ignore_id=None):
    base = slugify(name) or "product"
    slug, n = base, 2
    while True:
        existing = Product.query.filter_by(slug=slug).first()
        if not existing or existing.id == ignore_id:
            return slug
        slug, n = f"{base}-{n}", n + 1


def safe_next(url):
    """Only allow redirects to local paths."""
    if url and url.startswith("/") and not url.startswith("//"):
        return url
    return None


# --------------------------------------------------------------------------- #
#  Notifications
# --------------------------------------------------------------------------- #
def notify(user_id, title, message="", kind="system", link="", commit=True):
    db.session.add(Notification(user_id=user_id, title=title, message=message,
                                kind=kind, link=link))
    if commit:
        db.session.commit()


def notify_admins(title, message="", link="", kind="alert"):
    for admin in User.query.filter_by(role="admin", is_active=True).all():
        db.session.add(Notification(user_id=admin.id, title=title, message=message,
                                    kind=kind, link=link))
    db.session.commit()


# --------------------------------------------------------------------------- #
#  Cart & orders
# --------------------------------------------------------------------------- #
def cart_summary(user, coupon_code=None):
    items = (CartItem.query.filter_by(user_id=user.id).join(Product)
             .filter(Product.is_active.is_(True)).order_by(CartItem.added_at).all())
    lines = [{"item": i, "product": i.product, "qty": i.quantity,
              "total": i.product.price * i.quantity} for i in items]
    subtotal = sum(l["total"] for l in lines)

    settings = all_settings()
    discount, applied = 0, None
    if coupon_code and coupon_code.strip().upper() == settings["coupon_code"].upper():
        discount = subtotal * setting_int("coupon_percent") // 100
        applied = settings["coupon_code"].upper()

    after = subtotal - discount
    threshold = setting_int("free_shipping_threshold")
    shipping = 0 if (after == 0 or after >= threshold) else setting_int("shipping_fee")
    return {
        "lines": lines, "subtotal": subtotal, "discount": discount,
        "shipping": shipping, "total": after + shipping,
        "count": sum(l["qty"] for l in lines), "coupon": applied,
        "free_ship_gap": max(0, threshold - after), "threshold": threshold,
    }


def _new_order_number():
    while True:
        number = "NX-%06d" % random.randint(0, 999999)
        if not Order.query.filter_by(number=number).first():
            return number


def place_order(user, shipping, payment, coupon_code=None):
    """Turn the user's cart into an order. Raises ValueError with a friendly message."""
    from . import recommender
    from .tracking import track

    summary = cart_summary(user, coupon_code)
    if not summary["lines"]:
        raise ValueError("Your cart is empty.")
    for line in summary["lines"]:
        if line["qty"] > (line["product"].stock or 0):
            raise ValueError(f"Sorry, only {line['product'].stock} left of {line['product'].name}.")

    order = Order(number=_new_order_number(), user_id=user.id, status="Pending",
                  subtotal=summary["subtotal"], discount=summary["discount"],
                  shipping=summary["shipping"], total=summary["total"],
                  coupon_code=summary["coupon"] or "", payment_method=payment,
                  ship_name=shipping["name"], ship_phone=shipping["phone"],
                  ship_address=shipping["address"], ship_city=shipping["city"])
    db.session.add(order)

    low_stock = []
    for line in summary["lines"]:
        p = line["product"]
        order.items.append(OrderItem(product_id=p.id, name=p.name, price=p.price,
                                     quantity=line["qty"]))
        p.stock -= line["qty"]
        p.sales_count = (p.sales_count or 0) + line["qty"]
        if p.stock <= 5:
            low_stock.append(p)
        db.session.delete(line["item"])
    db.session.commit()

    for line in summary["lines"]:
        track("purchase", product_id=line["product"].id, quantity=line["qty"])
    notify(user.id, f"Order {order.number} placed",
           "Thank you! We'll let you know as soon as it ships.", "order",
           f"/orders/{order.number}")
    notify_admins(f"New order {order.number}",
                  f"{user.name} ordered {order.item_count} item(s) — Rs. {order.total:,}",
                  "/admin/orders")
    if order.total >= 500_000:
        notify_admins("Anomaly: high-value order",
                      f"{order.number} is worth Rs. {order.total:,}. Consider verifying it.",
                      "/admin/orders")
    for p in low_stock:
        notify_admins("Low stock", f"{p.name} has only {p.stock} unit(s) left.",
                      f"/admin/products/{p.id}/edit")
    recommender.invalidate()
    return order


def recalc_rating(product_id):
    reviews = docs().find("reviews", {"product_id": product_id})
    product = db.session.get(Product, product_id)
    if not product:
        return
    product.rating_count = len(reviews)
    product.rating_avg = round(sum(r["rating"] for r in reviews) / len(reviews), 2) if reviews else 0.0
    db.session.commit()
