"""Catalogue: search, filtering, sorting, product pages, reviews, wishlist."""
from collections import Counter

from flask import (Blueprint, current_app, flash, g, jsonify, redirect,
                   render_template, request, url_for)
from sqlalchemy import func, or_

from .. import recommender
from ..decorators import login_required
from ..docstore import docs
from ..extensions import db
from ..models import (Category, Order, OrderItem, Product, WishlistItem)
from ..services import recalc_rating
from ..tracking import log_event, recently_viewed, track

bp = Blueprint("shop", __name__)

SORTS = {
    "popular": (Product.sales_count.desc(), Product.view_count.desc()),
    "latest": (Product.created_at.desc(),),
    "price_asc": (Product.price.asc(),),
    "price_desc": (Product.price.desc(),),
    "rating": (Product.rating_avg.desc(), Product.rating_count.desc()),
}


@bp.route("/shop")
def shop():
    a = request.args
    q = a.get("q", "").strip()
    category = a.get("category", "")
    brands = [b for b in a.getlist("brand") if b]
    min_price, max_price = a.get("min_price", type=int), a.get("max_price", type=int)
    min_rating = a.get("rating", type=float)
    sort = a.get("sort", "popular")
    sort = sort if sort in SORTS else "popular"
    page = max(a.get("page", 1, type=int), 1)

    query = Product.query.join(Category).filter(Product.is_active.is_(True))
    for term in q.split():                           # every word must match something
        like = f"%{term}%"
        query = query.filter(or_(Product.name.ilike(like), Product.brand.ilike(like),
                                 Product.description.ilike(like), Category.name.ilike(like)))
    if category:
        query = query.filter(Category.slug == category)
    if brands:
        query = query.filter(Product.brand.in_(brands))
    if min_price is not None:
        query = query.filter(Product.price >= min_price)
    if max_price is not None:
        query = query.filter(Product.price <= max_price)
    if min_rating:
        query = query.filter(Product.rating_avg >= min_rating)
    if a.get("deals"):
        query = query.filter(Product.old_price.isnot(None), Product.old_price > Product.price)
    if a.get("in_stock"):
        query = query.filter(Product.stock > 0)

    pagination = (query.order_by(*SORTS[sort], Product.id)
                  .paginate(page=page, per_page=current_app.config["PRODUCTS_PER_PAGE"],
                            error_out=False))

    if q and page == 1:
        track("search", query=q.lower()[:80], results=pagination.total)

    # Facets for the sidebar (brands within the chosen category)
    facet = (db.session.query(Product.brand, func.count(Product.id))
             .join(Category).filter(Product.is_active.is_(True)))
    if category:
        facet = facet.filter(Category.slug == category)
    brand_facets = facet.group_by(Product.brand).order_by(Product.brand).all()
    bounds = db.session.query(func.min(Product.price), func.max(Product.price)).filter(
        Product.is_active.is_(True)).one()

    active_category = Category.query.filter_by(slug=category).first() if category else None
    return render_template("shop.html", pagination=pagination, products=pagination.items,
                           q=q, category=category, active_category=active_category,
                           brands=brands, brand_facets=brand_facets, sort=sort,
                           min_price=min_price, max_price=max_price, min_rating=min_rating,
                           bounds=bounds, deals=bool(a.get("deals")),
                           in_stock=bool(a.get("in_stock")),
                           categories=Category.query.order_by(Category.id).all())


@bp.route("/product/<slug>")
def product(slug):
    p = Product.query.filter_by(slug=slug, is_active=True).first_or_404()
    track("view", p.id)
    p.view_count = (p.view_count or 0) + 1
    db.session.commit()

    reviews = docs().find("reviews", {"product_id": p.id}, limit=40)
    distribution = Counter(r["rating"] for r in reviews)
    buyers = {row[0] for row in db.session.query(Order.user_id).join(OrderItem).filter(
        OrderItem.product_id == p.id, Order.status != "Cancelled").all()}
    my_review = next((r for r in reviews if g.user and r.get("user_id") == g.user.id), None)
    in_wishlist = bool(g.user and WishlistItem.query.filter_by(
        user_id=g.user.id, product_id=p.id).first())
    recent_ids = [i for i in recently_viewed(5) if i != p.id][:4]
    recent = Product.query.filter(Product.id.in_(recent_ids)).all() if recent_ids else []

    return render_template("product.html", product=p, reviews=reviews, buyers=buyers,
                           distribution=distribution, my_review=my_review,
                           in_wishlist=in_wishlist, also_bought=recommender.also_bought(p.id, 4),
                           similar=recommender.similar(p.id, 4), recent=recent)


@bp.route("/product/<slug>/review", methods=["POST"])
@login_required
def review(slug):
    p = Product.query.filter_by(slug=slug, is_active=True).first_or_404()
    rating = request.form.get("rating", type=int)
    title = request.form.get("title", "").strip()[:80]
    comment = request.form.get("comment", "").strip()[:800]
    if rating not in (1, 2, 3, 4, 5) or len(comment) < 5:
        flash("Please pick a star rating and write a short review.", "error")
        return redirect(url_for("shop.product", slug=slug) + "#reviews")
    docs().delete("reviews", {"product_id": p.id, "user_id": g.user.id})
    docs().insert("reviews", {"product_id": p.id, "user_id": g.user.id, "user_name": g.user.name,
                              "rating": rating, "title": title, "comment": comment})
    recalc_rating(p.id)
    recommender.invalidate()
    log_event("info", "review", f"{g.user.email} rated {p.name} {rating}/5")
    flash("Thanks for your review!", "success")
    return redirect(url_for("shop.product", slug=slug) + "#reviews")


# --------------------------------------------------------------------------- #
#  Wishlist
# --------------------------------------------------------------------------- #
@bp.route("/wishlist")
@login_required
def wishlist():
    items = (WishlistItem.query.filter_by(user_id=g.user.id)
             .order_by(WishlistItem.added_at.desc()).all())
    return render_template("wishlist.html", products=[i.product for i in items if i.product.is_active])


@bp.route("/wishlist/toggle/<int:product_id>", methods=["POST"])
@login_required
def toggle_wishlist(product_id):
    p = db.get_or_404(Product, product_id)
    row = WishlistItem.query.filter_by(user_id=g.user.id, product_id=p.id).first()
    if row:
        db.session.delete(row)
        active = False
    else:
        db.session.add(WishlistItem(user_id=g.user.id, product_id=p.id))
        track("wishlist", p.id)
        active = True
    db.session.commit()
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True, active=active,
                       message="Saved to your wishlist" if active else "Removed from wishlist")
    return redirect(request.referrer or url_for("shop.wishlist"))
