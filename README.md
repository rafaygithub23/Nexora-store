# NEXORA - Electronics Store (Flask)

A modern e-commerce site for electronics (air conditioners, LED/OLED TVs, gaming consoles, laptops,
phones, audio, wearables, appliances, cameras, accessories) with a **hybrid recommendation engine**,
admin panel, analytics and activity tracking.

It is the Flask version of the original `index.html` + `script.js` starter, extended to cover the
"E-commerce Recommendation System" requirements document.

## Run it

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python app.py                   # http://127.0.0.1:5000
```

On first start the database is created and filled with demo data (52 products, 6 customers, orders,
~4,700 behaviour events, reviews). Re-seed any time with `flask --app app seed --reset`.

| Role     | E-mail                                              | Password  |
|----------|-----------------------------------------------------|-----------|
| Admin    | admin@nexora.com                                    | Admin@123 |
| Customer | hamza@demo.com (gamer), ayesha@demo.com (home), sara@demo.com, bilal@demo.com, fatima@demo.com, usman@demo.com | Demo@123 |

The login page has one-click buttons for the demo accounts.

## Project structure

```
app.py                      entry point
requirements.txt
nexora/
  __init__.py               app factory, hooks (CSRF, timing), error pages, CLI
  config.py                 settings (environment-variable driven)
  models.py                 SQL tables: users, products, categories, carts, orders, notifications...
  docstore.py               document store: MongoDB, or built-in SQLite fallback
  recommender.py            collaborative + content-based + trending -> hybrid
  analytics.py              pandas reports and dashboard numbers
  services.py               cart maths, orders, notifications, settings
  tracking.py               activity events + system logs
  monitor.py                response-time / uptime monitor
  seed.py, catalog_data.py  demo data
  blueprints/               one file per area: main, shop, account, cart, api, admin
  templates/                home, shop, product, cart, checkout, orders, about, contact, help,
                            account/*, admin/*, partials/*
  static/css/style.css      storefront design system + animations
  static/css/admin.css      admin panel
  static/js/main.js         storefront behaviour      static/js/admin.js   charts
```

## Requirement coverage

| Requirement | Where |
|---|---|
| Registration, login, sessions, roles (customer / admin) | `blueprints/account.py`, `decorators.py` - hashed passwords, CSRF tokens, session reset on login, lock-out after 5 failed logins |
| Profile, preferences, browsing + purchase history | `/account`, `/account/profile` (taste profile is learned from behaviour) |
| Product management (add / update / delete / categorise) | `/admin/products`, `/admin/categories` |
| Search, filters (price, rating, brand, category), sorting | `/shop` + live search suggestions |
| Activity tracking (views, clicks, searches, time on page) | `tracking.py` + `static/js/main.js` -> document store `activity` |
| Cart and orders, order history, cancel | `blueprints/cart.py` |
| Structured vs unstructured storage | SQL: users / products / orders. Document store: activity, reviews, logs, messages |
| Data processing and integration | `analytics.py`, `recommender.py` (pandas merges SQL + document data) |
| Recommendations: Recommended for You, Customers also bought, Trending | home, product page, `/account` |
| Analytics and reports (sales, user activity, product performance) + CSV | `/admin/reports` |
| Dashboards with charts | `/admin` (Chart.js), `/account` |
| Notifications (offers, orders, admin anomalies) | bell icon; admin alerts for low stock, high-value orders, repeated failed logins |
| Reviews feed back into ranking | reviews -> product rating + recommender |
| Admin panel, recommendation settings | `/admin/settings` (blend weights, coupon, shipping) |
| Logging, monitoring, backups | `/admin/system` (logs, response times, uptime, one-click backup) |

## Using SQL Server (T-SQL) and MongoDB

Both are optional. By default the app runs on SQLite plus a local document store, so nothing needs installing.

```bash
pip install pyodbc
set DATABASE_URL=mssql+pyodbc://USER:PASS@SERVER/nexora?driver=ODBC+Driver+17+for+SQL+Server
set MONGO_URI=mongodb://localhost:27017
python app.py
```

Create an empty `nexora` database in SQL Server first; tables are created automatically. The
System page shows which stores are active. (The SQL Server and MongoDB paths were not exercised
in development - only the SQLite defaults were run and tested.)

## Assumptions (for your ReadMe)

- Payment is simulated (Cash on Delivery / Bank Transfer / demo card); no card data is collected.
- "Delete product" hides it (soft delete) so past orders keep their history.
- Product photos: only the Unsplash images from the original file are used; other products show a
  styled category tile. Paste any image URL in Admin -> Products to add a photo.
- The "% match" on recommendations is a relative ranking score, not a probability.
- Set `SECRET_KEY` in the environment for any real deployment.
