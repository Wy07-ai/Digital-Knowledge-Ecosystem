"""Banner singkat di Beranda untuk pengguna baru yang belum beraktivitas."""
from flask import g, request

from ..db import get_db
from ..module_settings import get_setting

COOKIE = "dke_onboarding"
SETTING_KEY = "onboarding_dismissed"
# Masuk dan daftar bukan aktivitas belajar, jadi banner tetap muncul setelah akun baru dibuat.
AUTH_ACTIONS = ("register", "login", "logout", "login_failed")


def dismissed(user):
    if user is not None:
        return get_setting(user["id"], "infosys", SETTING_KEY, default="0", db=get_db()) == "1"
    return request.cookies.get(COOKIE) == "1"


def has_activity(user_id):
    marks = ",".join("?" for _ in AUTH_ACTIONS)
    row = get_db().execute(
        "SELECT 1 FROM activity_logs WHERE user_id = ? "
        f"AND action NOT IN ({marks}) LIMIT 1",
        (user_id, *AUTH_ACTIONS),
    ).fetchone()
    return row is not None


def show_onboarding(user=None):
    user = g.get("user") if user is None else user
    if dismissed(user):
        return False
    if user is None:
        return True
    return not has_activity(user["id"])
