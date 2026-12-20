"""Document store for *unstructured* data (activity logs, reviews, system logs).

Two interchangeable back-ends with the same tiny interface:

* MongoStore   - real MongoDB through pymongo (used when MONGO_URI works)
* SQLiteStore  - zero-setup fallback that keeps JSON documents in a local file

Every document is a plain dict and always carries a `ts` (UTC datetime).
"""
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

from flask import current_app

_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def utcnow():
    return datetime.utcnow().replace(microsecond=0)


# --------------------------------------------------------------------------- #
#  SQLite fallback
# --------------------------------------------------------------------------- #
class SQLiteStore:
    name = "Local document store (SQLite fallback)"

    def __init__(self, path):
        self.path = path
        with closing(self._conn()) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS documents ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " collection TEXT NOT NULL, ts TEXT NOT NULL, data TEXT NOT NULL)"
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS ix_documents_coll_ts "
                "ON documents(collection, ts)"
            )
            c.commit()

    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    @staticmethod
    def _row(doc):
        doc = dict(doc)
        doc.setdefault("ts", utcnow())
        ts = doc["ts"]
        return ts.isoformat(), json.dumps(doc, default=lambda o: o.isoformat()
                                          if hasattr(o, "isoformat") else str(o))

    def insert_many(self, collection, docs):
        rows = [(collection, *self._row(d)) for d in docs]
        if not rows:
            return
        with closing(self._conn()) as c:
            c.executemany(
                "INSERT INTO documents (collection, ts, data) VALUES (?, ?, ?)", rows
            )
            c.commit()

    def insert(self, collection, doc):
        self.insert_many(collection, [doc])

    @staticmethod
    def _where(collection, filters, since):
        sql, params = " WHERE collection = ?", [collection]
        for key, value in (filters or {}).items():
            if not _KEY.match(key):
                raise ValueError("bad field name")
            if value is None:
                sql += f" AND json_extract(data, '$.{key}') IS NULL"
            else:
                sql += f" AND json_extract(data, '$.{key}') = ?"
                params.append(value)
        if since:
            sql += " AND ts >= ?"
            params.append(since.isoformat())
        return sql, params

    def find(self, collection, filters=None, limit=0, newest_first=True, since=None):
        where, params = self._where(collection, filters, since)
        sql = "SELECT ts, data FROM documents" + where
        sql += " ORDER BY ts {0}, id {0}".format("DESC" if newest_first else "ASC")
        if limit:
            sql += " LIMIT %d" % int(limit)
        with closing(self._conn()) as c:
            rows = c.execute(sql, params).fetchall()
        out = []
        for ts, data in rows:
            doc = json.loads(data)
            doc["ts"] = datetime.fromisoformat(ts)
            out.append(doc)
        return out

    def count(self, collection, filters=None, since=None):
        where, params = self._where(collection, filters, since)
        with closing(self._conn()) as c:
            return c.execute("SELECT COUNT(*) FROM documents" + where, params).fetchone()[0]

    def delete(self, collection, filters):
        where, params = self._where(collection, filters, None)
        with closing(self._conn()) as c:
            c.execute("DELETE FROM documents" + where, params)
            c.commit()

    def clear(self):
        with closing(self._conn()) as c:
            c.execute("DELETE FROM documents")
            c.commit()


# --------------------------------------------------------------------------- #
#  MongoDB
# --------------------------------------------------------------------------- #
class MongoStore:
    name = "MongoDB"

    def __init__(self, uri, db_name):
        from pymongo import MongoClient

        self.client = MongoClient(uri, serverSelectionTimeoutMS=2000)
        self.client.admin.command("ping")          # fail fast if unreachable
        self.db = self.client[db_name]
        for coll in ("activity", "logs", "reviews"):
            self.db[coll].create_index([("ts", -1)])

    def insert_many(self, collection, docs):
        docs = [dict(d, ts=d.get("ts", utcnow())) for d in docs]
        if docs:
            self.db[collection].insert_many(docs)

    def insert(self, collection, doc):
        self.insert_many(collection, [doc])

    def _query(self, filters, since):
        q = dict(filters or {})
        if since:
            q["ts"] = {"$gte": since}
        return q

    def find(self, collection, filters=None, limit=0, newest_first=True, since=None):
        cur = self.db[collection].find(self._query(filters, since), {"_id": 0})
        cur = cur.sort("ts", -1 if newest_first else 1)
        if limit:
            cur = cur.limit(int(limit))
        return list(cur)

    def count(self, collection, filters=None, since=None):
        return self.db[collection].count_documents(self._query(filters, since))

    def delete(self, collection, filters):
        self.db[collection].delete_many(filters)

    def clear(self):
        for coll in self.db.list_collection_names():
            self.db[coll].delete_many({})


# --------------------------------------------------------------------------- #
def init_docstore(app):
    store = None
    uri = app.config.get("MONGO_URI")
    if uri:
        try:
            store = MongoStore(uri, app.config["MONGO_DB"])
            app.logger.info("Document store: MongoDB connected")
        except Exception as exc:                                   # noqa: BLE001
            app.logger.warning("MongoDB unavailable (%s) - using local fallback", exc)
    if store is None:
        store = SQLiteStore(app.config["DOCSTORE_PATH"])
    app.extensions["docstore"] = store
    return store


def docs():
    """Return the active document store (inside a request / app context)."""
    return current_app.extensions["docstore"]
