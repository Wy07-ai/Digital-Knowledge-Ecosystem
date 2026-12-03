"""Blueprint Editor Konten (url_prefix /konten, diatur di app/__init__.py).

Bukan salah satu dari 6 aplikasi (tidak masuk MODULES): ini fondasi bersama untuk menulis konten
E-Learning, E-Commerce, E-Tutorial, Portal, dan Forum tanpa mengubah kode program.
"""
from flask import Blueprint

bp = Blueprint("editor", __name__)

from . import routes  # noqa: E402,F401
