"""Jalur Belajar lintas aplikasi. Progres hanya menghitung kelas dan tutorial yang selesai."""
from flask import abort, g, render_template, url_for

from ..db import get_db
from ..progress import course_percent, tutorial_progress
from . import bp

_PUBLIC = "publication_status = 'approved' AND moderation_status = 'visible'"
_SOURCES = {
    "article": ("articles", "Artikel", "portal.article", "slug"),
    "course": ("courses", "Kelas", "elearning.course_detail", "id"),
    "tutorial": ("tutorials", "Tutorial", "etutorial.tutorial", "slug"),
}


def _items(path_id):
    """Item yang kontennya masih terbit, lengkap dengan tautan dan persen selesai."""
    db = get_db()
    items = []
    for row in db.execute("SELECT item_type, item_id FROM learning_path_items WHERE path_id = ? ORDER BY position",
                          (path_id,)).fetchall():
        kind = row["item_type"]
        if kind == "forum":
            items.append({"label": "Forum", "title": "Diskusikan di forum",
                          "url": url_for("forum.index"), "percent": None})
            continue
        table, label, endpoint, key = _SOURCES[kind]
        content = db.execute(f"SELECT * FROM {table} WHERE id = ? AND {_PUBLIC}", (row["item_id"],)).fetchone()
        if content is None:
            continue
        arg = {"course_id": content["id"]} if kind == "course" else {"slug": content["slug"]}
        percent = None
        if kind != "article":
            percent = 0
            if g.user is not None:
                percent = (course_percent(g.user["id"], content["id"]) if kind == "course"
                           else tutorial_progress(g.user["id"], content["id"])["percent"])
        items.append({"label": label, "title": content["title"], "url": url_for(endpoint, **arg),
                      "percent": percent})
    return items


def _view(row):
    items = _items(row["id"])
    counted = [i for i in items if i["percent"] is not None]
    done = sum(1 for i in counted if i["percent"] == 100)
    return dict(row, items=items, done=done, total=len(counted),
                percent=done * 100 // len(counted) if counted else 0)


@bp.route("/jalur")
def paths():
    rows = get_db().execute("SELECT * FROM learning_paths ORDER BY id").fetchall()
    return render_template("main/paths.html", page_title="Jalur Belajar", paths=[_view(r) for r in rows])


@bp.route("/jalur/<slug>")
def path_detail(slug):
    row = get_db().execute("SELECT * FROM learning_paths WHERE slug = ?", (slug,)).fetchone()
    if row is None:
        abort(404)
    return render_template("main/path.html", page_title=row["title"], path=_view(row))
