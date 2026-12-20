"""Application configuration.

Everything can be overridden with environment variables, so the same code runs
on a laptop (SQLite + built-in document store) and on a "full" setup
(SQL Server / T-SQL + MongoDB).
"""
import os
from datetime import timedelta


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me-in-production")

    # ---- Structured data (users, products, orders) --------------------------
    # Default: SQLite file inside /instance (set in create_app).
    # For SQL Server (T-SQL) use something like:
    #   mssql+pyodbc://user:password@SERVER/nexora?driver=ODBC+Driver+17+for+SQL+Server
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # ---- Unstructured data (activity logs, reviews, system logs) ------------
    # Set MONGO_URI (e.g. mongodb://localhost:27017) to use MongoDB.
    # If it is empty or unreachable, a local SQLite-backed document store with
    # the same interface is used automatically.
    MONGO_URI = os.environ.get("MONGO_URI", "")
    MONGO_DB = os.environ.get("MONGO_DB", "nexora")

    # ---- Sessions / security ------------------------------------------------
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    MAX_FAILED_LOGINS = 5            # per e-mail, per 15 minutes
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024

    # ---- Store behaviour ----------------------------------------------------
    PRODUCTS_PER_PAGE = 12
    SEED_ON_FIRST_RUN = True
