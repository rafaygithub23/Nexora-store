"""Structured data (the "T-SQL" side): users, catalogue, carts, orders, notifications."""
import json
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.utcnow().replace(microsecond=0)


class Category(db.Model):
    __tablename__ = "categories"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    slug = db.Column(db.String(80), unique=True, nullable=False, index=True)
    icon = db.Column(db.String(40), default="fa-microchip")
    tagline = db.Column(db.String(160), default="")

    products = db.relationship("Product", back_populates="category")

    @property
    def active_count(self):
        return sum(1 for p in self.products if p.is_active)


class Product(db.Model):
    __tablename__ = "products"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    slug = db.Column(db.String(180), unique=True, nullable=False, index=True)
    brand = db.Column(db.String(60), nullable=False, index=True)
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False)
    price = db.Column(db.Integer, nullable=False)
    old_price = db.Column(db.Integer)
    description = db.Column(db.Text, default="")
    specs_json = db.Column(db.Text, default="{}")
    image_url = db.Column(db.String(500), default="")
    stock = db.Column(db.Integer, default=0)
    rating_avg = db.Column(db.Float, default=0.0)
    rating_count = db.Column(db.Integer, default=0)
    sales_count = db.Column(db.Integer, default=0)
    view_count = db.Column(db.Integer, default=0)
    featured = db.Column(db.Boolean, default=False)
    badge = db.Column(db.String(30), default="")
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    category = db.relationship("Category", back_populates="products")

    @property
    def specs(self):
        try:
            return json.loads(self.specs_json or "{}")
        except ValueError:
            return {}

    @property
    def discount_pct(self):
        if self.old_price and self.old_price > self.price:
            return round(100 * (self.old_price - self.price) / self.old_price)
        return 0

    @property
    def in_stock(self):
        return (self.stock or 0) > 0


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="customer")          # customer | admin
    phone = db.Column(db.String(30), default="")
    address = db.Column(db.String(255), default="")
    city = db.Column(db.String(80), default="")
    preferences = db.Column(db.String(255), default="")           # comma separated category slugs
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    last_login = db.Column(db.DateTime)

    def set_password(self, raw):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw):
        return check_password_hash(self.password_hash, raw)

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def pref_list(self):
        return [s for s in (self.preferences or "").split(",") if s]

    @property
    def first_name(self):
        return (self.name or "").split(" ")[0]


class CartItem(db.Model):
    __tablename__ = "cart_items"
    __table_args__ = (db.UniqueConstraint("user_id", "product_id"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    quantity = db.Column(db.Integer, default=1)
    added_at = db.Column(db.DateTime, default=utcnow)

    product = db.relationship("Product")


class WishlistItem(db.Model):
    __tablename__ = "wishlist_items"
    __table_args__ = (db.UniqueConstraint("user_id", "product_id"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    added_at = db.Column(db.DateTime, default=utcnow)

    product = db.relationship("Product")


ORDER_STATUSES = ["Pending", "Processing", "Shipped", "Delivered", "Cancelled"]


class Order(db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(20), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    status = db.Column(db.String(20), default="Pending", index=True)
    subtotal = db.Column(db.Integer, default=0)
    discount = db.Column(db.Integer, default=0)
    shipping = db.Column(db.Integer, default=0)
    total = db.Column(db.Integer, default=0)
    coupon_code = db.Column(db.String(30), default="")
    payment_method = db.Column(db.String(30), default="Cash on Delivery")
    ship_name = db.Column(db.String(100))
    ship_phone = db.Column(db.String(30))
    ship_address = db.Column(db.String(255))
    ship_city = db.Column(db.String(80))
    created_at = db.Column(db.DateTime, default=utcnow, index=True)

    user = db.relationship("User")
    items = db.relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")

    @property
    def item_count(self):
        return sum(i.quantity for i in self.items)


class OrderItem(db.Model):
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    name = db.Column(db.String(160))           # snapshot, so history survives edits
    price = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, default=1)

    order = db.relationship("Order", back_populates="items")
    product = db.relationship("Product")

    @property
    def line_total(self):
        return self.price * self.quantity


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(20), default="system")   # order | offer | recommendation | system | alert
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.String(400), default="")
    link = db.Column(db.String(200), default="")
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)


class Setting(db.Model):
    __tablename__ = "settings"
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(400), default="")
