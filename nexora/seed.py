"""Demo data: catalogue, users, orders, behaviour logs and reviews.

Runs automatically on first start (SEED_ON_FIRST_RUN) or with `flask --app app seed --reset`.
The generated behaviour is deliberately persona-driven (gamer, home-maker, audiophile...)
so that the recommender and the dashboards have something meaningful to show.
"""
import random
from datetime import timedelta

from .catalog_data import CATEGORIES, PRODUCTS, REVIEW_SNIPPETS
from .docstore import docs, utcnow
from .extensions import db
from .models import (Category, Notification, Order, OrderItem, Product, User)
from .services import slugify

ADMIN = ("Admin", "admin@nexora.com", "Admin@123")
DEMO_PASSWORD = "Demo@123"

PERSONAS = [
    # name, email, favourite category slugs, city
    ("Ayesha Khan", "ayesha@demo.com", ["air-conditioners", "home-appliances", "led-tvs"], "Karachi"),
    ("Hamza Ali", "hamza@demo.com", ["gaming-consoles", "laptops-pcs", "accessories"], "Lahore"),
    ("Sara Ahmed", "sara@demo.com", ["audio", "smartphones", "wearables"], "Islamabad"),
    ("Bilal Raza", "bilal@demo.com", ["cameras", "laptops-pcs", "smartphones"], "Karachi"),
    ("Fatima Noor", "fatima@demo.com", ["led-tvs", "audio", "home-appliances"], "Faisalabad"),
    ("Usman Tariq", "usman@demo.com", ["smartphones", "wearables", "accessories"], "Rawalpindi"),
]

SEARCHES = ["inverter ac", "1.5 ton", "ps5", "oled tv", "gaming laptop", "iphone", "headphones",
            "xbox", "camera", "speaker", "refrigerator", "smart watch", "samsung", "4k tv",
            "earbuds", "washing machine", "monitor", "keyboard", "nintendo", "power bank"]


def _at(days_ago, rng):
    return (utcnow() - timedelta(days=days_ago)).replace(
        hour=rng.randint(8, 23), minute=rng.randint(0, 59), second=rng.randint(0, 59))


def seed_all(reset=False, seed=42):
    if reset:
        docs().clear()
        for model in (Notification, OrderItem, Order, Product, Category, User):
            model.query.delete()
        db.session.commit()

    rng = random.Random(seed)

    # ---- categories & products -------------------------------------------------
    cats = {}
    for slug, name, icon, tagline in CATEGORIES:
        c = Category(slug=slug, name=name, icon=icon, tagline=tagline)
        db.session.add(c)
        cats[slug] = c
    db.session.flush()

    products = []
    for i, (name, brand, cat, price, old, badge, featured, stock, image, desc, specs) in enumerate(PRODUCTS):
        import json

        p = Product(name=name, slug=slugify(name), brand=brand, category_id=cats[cat].id,
                    price=price, old_price=old, badge=badge, featured=featured, stock=stock,
                    image_url=image, description=desc, specs_json=json.dumps(specs),
                    created_at=_at(rng.randint(1, 120), rng))
        db.session.add(p)
        products.append(p)
    db.session.flush()
    by_cat = {}
    for p in products:
        by_cat.setdefault(p.category.slug, []).append(p)

    # ---- users -------------------------------------------------------------------
    admin = User(name=ADMIN[0], email=ADMIN[1], role="admin", city="Karachi",
                 created_at=_at(150, rng))
    admin.set_password(ADMIN[2])
    db.session.add(admin)
    customers = []
    for name, email, prefs, city in PERSONAS:
        u = User(name=name, email=email, role="customer", city=city, preferences=",".join(prefs[:2]),
                 phone="+92 3%02d %07d" % (rng.randint(0, 49), rng.randint(0, 9999999)),
                 address="House %d, Block %s" % (rng.randint(1, 300), rng.choice("ABCDEFG")),
                 created_at=_at(rng.randint(40, 100), rng))
        u.set_password(DEMO_PASSWORD)
        db.session.add(u)
        customers.append((u, prefs))
    db.session.flush()

    def pick(prefs):
        pool = by_cat[rng.choice(prefs)] if rng.random() < 0.8 else products
        return rng.choice(pool)

    activity, reviews = [], []

    # ---- orders, reviews and purchase events ---------------------------------------
    for u, prefs in customers:
        for n_order in range(rng.randint(6, 10)):
            days_ago = rng.randint(0, 2) if n_order == 0 else rng.randint(1, 58)
            chosen = {pick(prefs) for _ in range(rng.randint(1, 3))}
            if days_ago > 10:
                status = rng.choices(["Delivered", "Cancelled", "Shipped"], [86, 6, 8])[0]
            elif days_ago > 3:
                status = rng.choice(["Shipped", "Processing", "Delivered"])
            else:
                status = rng.choice(["Pending", "Processing"])
            created = _at(days_ago, rng)
            subtotal = sum(p.price for p in chosen)
            code = "NEXORA10" if rng.random() < 0.25 else ""
            discount = subtotal // 10 if code else 0
            shipping = 0 if subtotal - discount >= 50000 else 500
            order = Order(number="NX-%06d" % rng.randint(100000, 999999), user_id=u.id,
                          status=status, subtotal=subtotal, discount=discount, shipping=shipping,
                          total=subtotal - discount + shipping, coupon_code=code,
                          payment_method=rng.choice(["Cash on Delivery", "Card (demo)"]),
                          ship_name=u.name, ship_phone=u.phone, ship_address=u.address,
                          ship_city=u.city, created_at=created)
            for p in chosen:
                order.items.append(OrderItem(product_id=p.id, name=p.name, price=p.price, quantity=1))
                activity.append({"type": "purchase", "user_id": u.id, "sid": f"seed-{u.id}",
                                 "path": "/checkout", "product_id": p.id, "quantity": 1,
                                 "ts": created})
                if status == "Delivered" and rng.random() < 0.8:
                    rating = rng.choices([5, 4, 3, 2], [55, 30, 10, 5])[0]
                    reviews.append({"product_id": p.id, "user_id": u.id, "user_name": u.name,
                                    "rating": rating, "title": ["Loved it", "Solid choice", "Good", "Meh"][5 - rating if rating > 2 else 3],
                                    "comment": rng.choice(REVIEW_SNIPPETS[rating]),
                                    "ts": created + timedelta(days=rng.randint(3, 8))})
            db.session.add(order)

    # ---- behaviour events (logged-in personas) ---------------------------------------
    for u, prefs in customers:
        sid = f"seed-{u.id}"
        for day in range(60):
            if rng.random() > 0.35:
                continue
            for _ in range(rng.randint(2, 6)):
                p = pick(prefs)
                ts = _at(day, rng)
                if rng.random() < 0.6:
                    activity.append({"type": "click", "user_id": u.id, "sid": sid, "path": "/",
                                     "product_id": p.id, "ts": ts})
                activity.append({"type": "view", "user_id": u.id, "sid": sid,
                                 "path": f"/product/{p.slug}", "product_id": p.id, "ts": ts})
                activity.append({"type": "time_spent", "user_id": u.id, "sid": sid,
                                 "path": f"/product/{p.slug}", "product_id": p.id,
                                 "duration": rng.randint(12, 240), "ts": ts})
                if rng.random() < 0.22:
                    activity.append({"type": "add_to_cart", "user_id": u.id, "sid": sid,
                                     "path": f"/product/{p.slug}", "product_id": p.id, "ts": ts})
            if rng.random() < 0.4:
                activity.append({"type": "search", "user_id": u.id, "sid": sid, "path": "/shop",
                                 "query": rng.choice(SEARCHES), "ts": _at(day, rng)})

    # ---- anonymous traffic ------------------------------------------------------------
    for n in range(420):
        sid, day = f"anon-{n}", rng.randint(0, 30)
        for _ in range(rng.randint(1, 5)):
            p = rng.choice(products)
            ts = _at(day, rng)
            if rng.random() < 0.5:
                activity.append({"type": "click", "user_id": None, "sid": sid, "path": "/",
                                 "product_id": p.id, "ts": ts})
            activity.append({"type": "view", "user_id": None, "sid": sid,
                             "path": f"/product/{p.slug}", "product_id": p.id, "ts": ts})
            activity.append({"type": "time_spent", "user_id": None, "sid": sid,
                             "path": rng.choice(["/", "/shop", f"/product/{p.slug}"]),
                             "duration": rng.randint(5, 150), "ts": ts})
        if rng.random() < 0.35:
            activity.append({"type": "search", "user_id": None, "sid": sid, "path": "/shop",
                             "query": rng.choice(SEARCHES), "ts": _at(day, rng)})

    db.session.commit()
    docs().insert_many("activity", activity)
    docs().insert_many("reviews", reviews)
    docs().insert_many("logs", [
        {"level": "info", "kind": "system", "message": "Database seeded with demo data", "user_id": None},
    ])

    # ---- denormalised counters ---------------------------------------------------------
    views = {}
    for ev in activity:
        if ev["type"] == "view":
            views[ev["product_id"]] = views.get(ev["product_id"], 0) + 1
    sold = {}
    for o in Order.query.filter(Order.status != "Cancelled").all():
        for i in o.items:
            sold[i.product_id] = sold.get(i.product_id, 0) + i.quantity
    ratings = {}
    for rv in reviews:
        ratings.setdefault(rv["product_id"], []).append(rv["rating"])
    for p in products:
        p.view_count = views.get(p.id, 0)
        p.sales_count = sold.get(p.id, 0)
        rs = ratings.get(p.id, [])
        p.rating_count = len(rs)
        p.rating_avg = round(sum(rs) / len(rs), 2) if rs else 0.0

    # ---- a few notifications ---------------------------------------------------------------
    for u, _ in customers:
        db.session.add(Notification(user_id=u.id, kind="offer", title="Weekend offer: 10% off",
                                    message="Use code NEXORA10 at checkout.", link="/shop?deals=1"))
        db.session.add(Notification(user_id=u.id, kind="recommendation",
                                    title="New picks are waiting for you",
                                    message="We refreshed your recommendations.", link="/account"))
    for p in products:
        if p.stock <= 5:
            db.session.add(Notification(user_id=admin.id, kind="alert", title="Low stock",
                                        message=f"{p.name} has only {p.stock} unit(s) left.",
                                        link=f"/admin/products/{p.id}/edit"))
    db.session.commit()
    return {"products": len(products), "users": len(customers) + 1, "events": len(activity),
            "reviews": len(reviews)}
