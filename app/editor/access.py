"""Izin Editor Konten. Pemeriksaan selalu di server; menyembunyikan tautan hanya kenyamanan.

Boleh membuat/mengubah konten: admin, atau Member yang `users.can_edit_content = 1` (diberikan admin
lewat Admin > Akun). Penulis hanya bisa mengubah konten miliknya; admin bisa mengubah semuanya.
"""
from functools import wraps

from flask import abort, g

from ..utils import login_required


def user_can_edit(user):
    if user is None:
        return False
    if user["role"] == "admin":
        return True
    try:
        return bool(user["can_edit_content"])
    except (IndexError, KeyError):   # database belum dimigrasi ke versi 6: tidak ada izin
        return False


def editor_required(view):
    """Guest -> halaman masuk; Member tanpa izin -> 403."""

    @login_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not user_can_edit(g.user):
            abort(403)
        return view(*args, **kwargs)

    return wrapped
