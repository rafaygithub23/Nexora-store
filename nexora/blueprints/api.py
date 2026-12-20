"""Small JSON endpoints used by the front-end JavaScript."""
from flask import Blueprint, jsonify, request, url_for
from sqlalchemy import or_

from ..models import Category, Product
from ..tracking import track

bp = Blueprint("api", __name__, url_prefix="/api")

ALLOWED_EVENTS = {"click", "time_spent"}


@bp.route("/track", methods=["POST"])
def track_event():
    """Receives clicks and time-on-page from the browser (stored in the document store)."""
    data = request.get_json(silent=True) or {}
    kind = data.get("type")
    if kind not in ALLOWED_EVENTS:
        return jsonify(ok=False), 400
    duration = data.get("duration")
    if kind == "time_spent":
        try:
            duration = max(0, min(int(duration), 3600))
        except (TypeError, ValueError):
            return jsonify(ok=False), 400
    track(kind, product_id=data.get("product_id"), path=str(data.get("path", ""))[:200],
          duration=duration)
    return jsonify(ok=True)


@bp.route("/suggest")
def suggest():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify(results=[])
    like = f"%{q}%"
    rows = (Product.query.join(Category).filter(Product.is_active.is_(True))
            .filter(or_(Product.name.ilike(like), Product.brand.ilike(like),
                        Category.name.ilike(like)))
            .order_by(Product.sales_count.desc()).limit(6).all())
    return jsonify(results=[{
        "name": p.name, "price": f"Rs. {p.price:,}", "category": p.category.name,
        "icon": p.category.icon, "image": p.image_url,
        "url": url_for("shop.product", slug=p.slug)} for p in rows])
