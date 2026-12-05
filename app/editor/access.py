"""Server-side role and per-application creator permissions."""
from functools import wraps

from flask import abort, g

from ..db import get_db
from ..utils import login_required

CONTENT_MODULES = (
    ("ecommerce", "E-Commerce"),
    ("elearning", "E-Learning"),
    ("etutorial", "E-Tutorial"),
    ("portal", "Portal"),
    ("forum", "Forum"),
)
CONTENT_MODULE_KEYS = frozenset(key for key, _label in CONTENT_MODULES)


def creator_modules(user):
    """Return the content modules a user may manage; admins always receive all modules."""
    if user is None:
        return frozenset()
    if user["role"] == "admin":
        return CONTENT_MODULE_KEYS

    cached = g.get("_creator_modules")
    if cached is None or cached[0] != user["id"]:
        rows = get_db().execute(
            "SELECT module_key FROM creator_permissions WHERE user_id = ?", (user["id"],)
        ).fetchall()
        cached = (user["id"], frozenset(row["module_key"] for row in rows))
        g._creator_modules = cached
    return cached[1]


def user_can_edit(user, module_key=None):
    """True for admins, or creators granted access to the requested module."""
    modules = creator_modules(user)
    if module_key is None:
        return bool(modules)
    return module_key in CONTENT_MODULE_KEYS and module_key in modules


def access_role(user):
    """Expose the effective account role without changing legacy member/admin identities."""
    if user is None:
        return "visitor"
    if user["role"] == "admin":
        return "admin"
    return "creator" if user_can_edit(user) else "member"


def editor_required(view_or_module=None):
    """Require an authenticated creator with access to a module, or an admin.

    Bare ``@editor_required`` remains available for shared editor pages, which accept any
    creator permission. Module CMS routes should use ``@editor_required("etutorial")``.
    """
    if callable(view_or_module):
        view = view_or_module
        module_key = None
    else:
        view = None
        module_key = view_or_module

    def decorate(target):
        @login_required
        @wraps(target)
        def wrapped(*args, **kwargs):
            if not user_can_edit(g.user, module_key):
                abort(403)
            return target(*args, **kwargs)

        return wrapped

    return decorate(view) if view is not None else decorate
