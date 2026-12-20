"""Analytics & reporting: pandas on top of SQL (orders) + document store (behaviour)."""
from collections import Counter
from datetime import timedelta

import pandas as pd

from .docstore import docs, utcnow
from .models import Order, OrderItem, Product, User

ACTIVITY_COLS = ["ts", "type", "user_id", "sid", "path", "product_id", "query", "duration"]


# --------------------------------------------------------------------------- #
#  Data loading
# --------------------------------------------------------------------------- #
def orders_df():
    rows = [(o.id, o.number, o.user_id, o.user.name if o.user else "", o.total,
             o.status, o.created_at, o.item_count) for o in Order.query.all()]
    df = pd.DataFrame(rows, columns=["id", "number", "user_id", "customer", "total",
                                     "status", "created_at", "items"])
    df["created_at"] = pd.to_datetime(df["created_at"])
    df["date"] = df["created_at"].dt.normalize()
    return df


def items_df():
    rows = []
    for i in OrderItem.query.all():
        if i.order and i.product:
            rows.append((i.order.id, i.order.status, i.order.created_at, i.product_id,
                         i.name, i.product.category.name, i.quantity, i.price * i.quantity))
    df = pd.DataFrame(rows, columns=["order_id", "status", "created_at", "product_id",
                                     "name", "category", "qty", "revenue"])
    df["created_at"] = pd.to_datetime(df["created_at"])
    return df


def activity_df(days=60):
    data = docs().find("activity", since=utcnow() - timedelta(days=days))
    df = pd.DataFrame(data).reindex(columns=ACTIVITY_COLS)
    df["ts"] = pd.to_datetime(df["ts"])
    df["date"] = df["ts"].dt.normalize()
    return df


def _valid(df):
    return df[df["status"] != "Cancelled"] if len(df) else df


def _pct_change(now, before):
    if not before:
        return 100.0 if now else 0.0
    return float(round(100 * (now - before) / before, 1))


# --------------------------------------------------------------------------- #
#  Dashboard numbers
# --------------------------------------------------------------------------- #
def kpis():
    orders, act = orders_df(), activity_df(30)
    valid = _valid(orders)
    now = pd.Timestamp(utcnow())
    last30 = valid[valid["created_at"] >= now - pd.Timedelta(days=30)]
    prev30 = valid[(valid["created_at"] < now - pd.Timedelta(days=30))
                   & (valid["created_at"] >= now - pd.Timedelta(days=60))]
    sessions = act["sid"].nunique() if len(act) else 0
    purchases = len(last30)
    return {
        "revenue": int(valid["total"].sum()),
        "revenue_30": int(last30["total"].sum()),
        "revenue_growth": _pct_change(last30["total"].sum(), prev30["total"].sum()),
        "orders": len(orders),
        "orders_growth": _pct_change(len(last30), len(prev30)),
        "pending": int((orders["status"] == "Pending").sum()),
        "customers": User.query.filter_by(role="customer").count(),
        "aov": int(valid["total"].mean()) if len(valid) else 0,
        "sessions": sessions,
        "conversion": round(100 * purchases / sessions, 1) if sessions else 0,
        "products": Product.query.filter_by(is_active=True).count(),
        "low_stock": Product.query.filter(Product.is_active.is_(True), Product.stock <= 5).count(),
    }


def sales_series(days=30):
    valid = _valid(orders_df())
    idx = pd.date_range(end=pd.Timestamp(utcnow()).normalize(), periods=days)
    daily = valid.groupby("date").agg(revenue=("total", "sum"), orders=("id", "count"))
    daily = daily.reindex(idx, fill_value=0)
    return {"labels": [d.strftime("%d %b") for d in idx],
            "revenue": [int(v) for v in daily["revenue"]],
            "orders": [int(v) for v in daily["orders"]]}


def revenue_by_category(df=None):
    items = _valid(items_df() if df is None else df)
    if not len(items):
        return {"labels": [], "values": []}
    g = items.groupby("category")["revenue"].sum().sort_values(ascending=False)
    return {"labels": list(g.index), "values": [int(v) for v in g.values]}


def top_products(n=5):
    items = _valid(items_df())
    if not len(items):
        return []
    g = (items.groupby("name").agg(units=("qty", "sum"), revenue=("revenue", "sum"))
         .sort_values("revenue", ascending=False).head(n).reset_index())
    return g.to_dict("records")


def status_counts():
    orders = orders_df()
    counts = orders["status"].value_counts().to_dict() if len(orders) else {}
    return {"labels": list(counts.keys()), "values": [int(v) for v in counts.values()]}


def activity_summary(days=14):
    act = activity_df(days)
    types = ["view", "click", "search", "add_to_cart", "wishlist", "purchase"]
    counts = act["type"].value_counts().to_dict() if len(act) else {}
    idx = pd.date_range(end=pd.Timestamp(utcnow()).normalize(), periods=days)
    series = {}
    for t in ("view", "click", "search"):
        s = act[act["type"] == t].groupby("date").size() if len(act) else pd.Series(dtype=int)
        series[t] = [int(v) for v in s.reindex(idx, fill_value=0)]
    return {"labels": [d.strftime("%d %b") for d in idx],
            "series": series,
            "type_counts": {t: int(counts.get(t, 0)) for t in types}}


def top_searches(n=8):
    act = activity_df(60)
    if not len(act):
        return []
    q = act[act["type"] == "search"]["query"].dropna().str.lower().str.strip()
    return [{"query": k, "count": v} for k, v in Counter(q).most_common(n)]


def time_on_pages():
    act = activity_df(30)
    t = act[act["type"] == "time_spent"].dropna(subset=["duration"]) if len(act) else act
    if not len(t):
        return {"avg": 0, "rows": []}
    t = t.assign(page=t["path"].fillna("/").map(
        lambda p: "Product pages" if p.startswith("/product") else
        "Shop / search" if p.startswith("/shop") else
        "Home" if p == "/" else "Other pages"))
    g = t.groupby("page")["duration"].mean().round(1).sort_values(ascending=False)
    return {"avg": round(float(t["duration"].mean()), 1),
            "rows": [{"page": k, "seconds": float(v)} for k, v in g.items()]}


# --------------------------------------------------------------------------- #
#  Reports (DataFrames -> HTML table or CSV)
# --------------------------------------------------------------------------- #
def sales_report(days=90):
    df = orders_df()
    df = df[df["created_at"] >= pd.Timestamp(utcnow()) - pd.Timedelta(days=days)]
    out = df.sort_values("created_at", ascending=False)[
        ["number", "created_at", "customer", "items", "status", "total"]].copy()
    out["created_at"] = out["created_at"].dt.strftime("%Y-%m-%d %H:%M")
    return out.rename(columns={"number": "Order", "created_at": "Date", "customer": "Customer",
                               "items": "Items", "status": "Status", "total": "Total (Rs.)"})


def user_report():
    act = activity_df(90)
    orders = _valid(orders_df())
    rows = []
    for u in User.query.filter_by(role="customer").order_by(User.id).all():
        a = act[act["user_id"] == u.id] if len(act) else act
        o = orders[orders["user_id"] == u.id] if len(orders) else orders
        counts = a["type"].value_counts().to_dict() if len(a) else {}
        rows.append({"Customer": u.name, "Email": u.email,
                     "Joined": u.created_at.strftime("%Y-%m-%d"),
                     "Views": int(counts.get("view", 0)), "Clicks": int(counts.get("click", 0)),
                     "Searches": int(counts.get("search", 0)),
                     "Cart adds": int(counts.get("add_to_cart", 0)),
                     "Orders": len(o), "Spent (Rs.)": int(o["total"].sum()) if len(o) else 0})
    return pd.DataFrame(rows)


def product_report():
    act, items = activity_df(90), _valid(items_df())
    rows = []
    for p in Product.query.filter_by(is_active=True).order_by(Product.id).all():
        a = act[act["product_id"] == p.id] if len(act) else act
        counts = a["type"].value_counts().to_dict() if len(a) else {}
        sold = items[items["product_id"] == p.id] if len(items) else items
        units = int(sold["qty"].sum()) if len(sold) else 0
        views = int(counts.get("view", 0))
        rows.append({"Product": p.name, "Category": p.category.name, "Price (Rs.)": p.price,
                     "Stock": p.stock, "Views": views, "Clicks": int(counts.get("click", 0)),
                     "Cart adds": int(counts.get("add_to_cart", 0)), "Units sold": units,
                     "Revenue (Rs.)": int(sold["revenue"].sum()) if len(sold) else 0,
                     "View→Buy %": round(100 * units / views, 1) if views else 0,
                     "Rating": p.rating_avg, "Reviews": p.rating_count})
    return pd.DataFrame(rows).sort_values("Revenue (Rs.)", ascending=False)


REPORTS = {"sales": sales_report, "users": user_report, "products": product_report}
