"""Server-side role and per-application creator permissions."""
from functools import wraps

from flask import abort, g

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
    """Return all Editor Content modules to every authenticated user."""
    return CONTENT_MODULE_KEYS if user is not None else frozenset()


def user_can_edit(user, module_key=None):
    """True for authenticated users; a supplied module must be one of the Editor modules."""
    if user is None:
        return False
    return module_key is None or module_key in CONTENT_MODULE_KEYS


def access_role(user):
    """Expose Editor access role without changing stored member/admin identities."""
    if user is None:
        return "visitor"
    if user["role"] == "admin":
        return "admin"
    return "creator"


def editor_required(view_or_module=None):
    """Require authentication and, when supplied, a valid Editor module.

    Module permissions are not required for Editor Content; ownership checks remain in the
    route handlers.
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
