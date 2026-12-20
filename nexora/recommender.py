"""Recommendation engine.

Three signals are blended into a hybrid score:

1. Collaborative filtering (item-item)  - "people who interacted with X also liked Y"
   built from a user x product matrix of views, clicks, carts, purchases and reviews.
2. Content-based filtering (TF-IDF)     - products whose text/specs/category are similar
   to what the user already engaged with.
3. Trending                             - recent, time-decayed popularity.

The blend weights are editable by the admin (Settings -> Recommendation engine).
The model is rebuilt at most every couple of minutes and whenever an order is placed.
"""
import math
import threading
import time
from collections import Counter, defaultdict, namedtuple
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import selectinload

from .docstore import docs, utcnow
from .models import Order, Product
from .services import all_settings

INTERACTION_WEIGHTS = {"view": 1.0, "click": 1.5, "wishlist": 2.5, "add_to_cart": 3.0}
PURCHASE_WEIGHT = 5.0
CACHE_SECONDS = 120

Rec = namedtuple("Rec", "product match reason")

_lock = threading.Lock()
_cache = {"model": None, "built": 0.0}


class _Model:
    pass


def invalidate():
    _cache["built"] = 0.0


def _model():
    if _cache["model"] is None or time.time() - _cache["built"] > CACHE_SECONDS:
        with _lock:
            if _cache["model"] is None or time.time() - _cache["built"] > CACHE_SECONDS:
                _cache["model"] = _build()
                _cache["built"] = time.time()
    return _cache["model"]


# --------------------------------------------------------------------------- #
#  Model building (data science part)
# --------------------------------------------------------------------------- #
def _build():
    m = _Model()
    products = (Product.query.filter_by(is_active=True).order_by(Product.id).all())
    m.ids = [p.id for p in products]
    m.idx = {pid: i for i, pid in enumerate(m.ids)}
    m.n = len(m.ids)
    m.names = {p.id: p.name for p in products}
    m.category = {p.id: p.category.slug for p in products}
    m.category_name = {p.category.slug: p.category.name for p in products}
    m.in_stock = np.array([1.0 if (p.stock or 0) > 0 else 0.0 for p in products])
    m.co = defaultdict(Counter)
    m.purchased = defaultdict(set)
    m.user_index, m.M = {}, np.zeros((0, m.n))
    if m.n == 0:
        m.sim = m.csim = np.zeros((0, 0))
        m.trend = np.zeros(0)
        return m

    now = utcnow()
    rows = []                                   # (user, product, weight)
    trend = np.zeros(m.n)

    # --- behaviour events (document store) -----------------------------------
    for ev in docs().find("activity", since=now - timedelta(days=90)):
        weight, pid = INTERACTION_WEIGHTS.get(ev.get("type")), ev.get("product_id")
        if not weight or pid not in m.idx:
            continue
        age_days = (now - ev["ts"]).total_seconds() / 86400
        if ev.get("user_id"):
            rows.append((ev["user_id"], pid, weight))
        trend[m.idx[pid]] += weight * math.exp(-age_days / 7)

    # --- purchases (SQL) -------------------------------------------------------
    orders = Order.query.options(selectinload(Order.items)).filter(Order.status != "Cancelled").all()
    for order in orders:
        age_days = (now - order.created_at).days
        pids = [i.product_id for i in order.items if i.product_id in m.idx]
        for item in order.items:
            if item.product_id in m.idx:
                rows.append((order.user_id, item.product_id, PURCHASE_WEIGHT))
                m.purchased[order.user_id].add(item.product_id)
                trend[m.idx[item.product_id]] += (PURCHASE_WEIGHT * item.quantity
                                                  * math.exp(-age_days / 10))
        for a in pids:
            for b in pids:
                if a != b:
                    m.co[a][b] += 1

    # --- reviews (document store) ----------------------------------------------
    for rv in docs().find("reviews"):
        if rv.get("user_id") and rv.get("product_id") in m.idx and rv.get("rating", 0) >= 3:
            rows.append((rv["user_id"], rv["product_id"], (rv["rating"] - 2) * 1.5))

    # --- collaborative filtering: item-item cosine similarity ------------------
    if rows:
        df = pd.DataFrame(rows, columns=["u", "p", "w"]).groupby(["u", "p"], as_index=False)["w"].sum()
        mat = df.pivot(index="u", columns="p", values="w").reindex(columns=m.ids).fillna(0.0)
        m.M = np.log1p(mat.values)                          # dampen heavy repeat viewers
        m.user_index = {u: i for i, u in enumerate(mat.index)}
        m.sim = cosine_similarity(m.M.T)
    else:
        m.sim = np.zeros((m.n, m.n))
    np.fill_diagonal(m.sim, 0)

    # --- content-based filtering: TF-IDF on text + specs ------------------------
    texts = []
    for p in products:
        cat = p.category.slug.replace("-", " ")
        texts.append(f"{cat} {cat} {p.brand} {p.brand} {p.name} {p.description} "
                     f"{' '.join(str(v) for v in p.specs.values())}")
    X = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True).fit_transform(texts)
    m.csim = cosine_similarity(X)
    np.fill_diagonal(m.csim, 0)

    # --- trending (decayed events) blended with a quality prior -----------------
    trend = trend / trend.max() if trend.max() > 0 else trend
    prior = np.array([0.6 * (p.rating_avg or 0) / 5 + 0.4 * min(p.sales_count or 0, 40) / 40
                      for p in products])
    m.trend = 0.75 * trend + 0.25 * prior
    return m


def _fetch(ids):
    if not ids:
        return []
    found = {p.id: p for p in Product.query.filter(Product.id.in_(ids)).all()}
    return [found[i] for i in ids if i in found]


def _norm(v):
    top = v.max() if len(v) else 0
    return v / top if top > 0 else v


# --------------------------------------------------------------------------- #
#  Public API
# --------------------------------------------------------------------------- #
def trending(n=8, category_slug=None, exclude=()):
    """'Trending Products'."""
    m = _model()
    out = []
    for i in np.argsort(-m.trend):
        pid = m.ids[i]
        if pid in exclude or not m.in_stock[i]:
            continue
        if category_slug and m.category[pid] != category_slug:
            continue
        out.append(pid)
        if len(out) == n:
            break
    return _fetch(out)


def also_bought(product_id, n=4):
    """'Customers also bought' - co-purchase counts, backed up by item-item similarity."""
    m = _model()
    if product_id not in m.idx:
        return []
    ids = [pid for pid, _ in m.co[product_id].most_common(n + 4)
           if m.in_stock[m.idx[pid]]]
    if len(ids) < n:
        sims = m.sim[m.idx[product_id]]
        for j in np.argsort(-sims):
            if sims[j] <= 0 or len(ids) >= n:
                break
            if m.ids[j] not in ids and m.in_stock[j]:
                ids.append(m.ids[j])
    return _fetch(ids[:n])


def similar(product_id, n=4):
    """Content-based 'similar products'."""
    m = _model()
    if product_id not in m.idx:
        return []
    row = m.csim[m.idx[product_id]]
    ids = [m.ids[j] for j in np.argsort(-row) if row[j] > 0][: n]
    return _fetch(ids)


def recommend_for_user(user, n=8):
    """'Recommended for You' - hybrid of collaborative, content and trending scores."""
    m = _model()
    if m.n == 0:
        return []
    s = all_settings()
    wc, wk, wt = (float(s["rec_w_collab"]), float(s["rec_w_content"]), float(s["rec_w_trending"]))
    total = (wc + wk + wt) or 1.0
    wc, wk, wt = wc / total, wk / total, wt / total

    prefs = set(user.pref_list)
    pref_vec = np.array([1.0 if m.category[pid] in prefs else 0.0 for pid in m.ids])
    row = m.user_index.get(user.id)
    vec = m.M[row] if row is not None else np.zeros(m.n)
    has_history = vec.sum() > 0

    if has_history:
        collab, content = _norm(m.sim @ vec), _norm(m.csim @ vec)
    else:                                                  # cold start
        collab, content = np.zeros(m.n), pref_vec
    score = wc * collab + wk * content + wt * m.trend + 0.25 * pref_vec

    owned = m.purchased.get(user.id, set())
    for pid in owned:
        score[m.idx[pid]] = -1
    score = np.where(m.in_stock > 0, score, -1)

    order = [j for j in np.argsort(-score) if score[j] >= 0][:n]
    top = max((score[j] for j in order), default=1) or 1
    interacted = np.nonzero(vec)[0]

    recs = []
    for j in order:
        reason = "Popular with shoppers right now"
        if has_history and len(interacted):
            affinity = (0.5 * m.sim[j, interacted] + 0.5 * m.csim[j, interacted]) * vec[interacted]
            if affinity.max() > 0:
                anchor = m.ids[interacted[int(np.argmax(affinity))]]
                verb = "bought" if anchor in owned else "viewed"
                reason = f"Because you {verb} {m.names[anchor]}"
        elif pref_vec[j]:
            reason = f"Picked from your favourite: {m.category_name[m.category[m.ids[j]]]}"
        recs.append((m.ids[j], int(round(60 + 39 * score[j] / top)), reason))

    products = {p.id: p for p in _fetch([r[0] for r in recs])}
    return [Rec(products[pid], match, reason) for pid, match, reason in recs if pid in products]


def interest_profile(user):
    """Share of the user's engagement per category - used on the profile page."""
    m = _model()
    row = m.user_index.get(user.id)
    if row is None or m.n == 0:
        return []
    totals = Counter()
    for j, weight in enumerate(m.M[row]):
        if weight > 0:
            totals[m.category[m.ids[j]]] += weight
    grand = sum(totals.values()) or 1
    return [{"slug": slug, "name": m.category_name[slug], "pct": round(100 * w / grand)}
            for slug, w in totals.most_common(5)]
