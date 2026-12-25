"""Blueprint Beranda (Dashboard Launcher) di url "/"."""
from flask import Blueprint

bp = Blueprint("main", __name__)

from . import api, routes, settings_hub  # noqa: E402,F401
