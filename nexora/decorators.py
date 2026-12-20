from functools import wraps

from flask import abort, flash, g, jsonify, redirect, request, url_for


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.user:
            if request.is_json or request.headers.get("X-Requested-With") == "fetch":
                return jsonify(ok=False, login=url_for("account.login", next=request.referrer or "/")), 401
            flash("Please sign in to continue.", "info")
            return redirect(url_for("account.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.user:
            return redirect(url_for("account.login", next=request.path))
        if not g.user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped
