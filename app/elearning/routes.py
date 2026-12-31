"""E-Learning: daftar kelas, detail, enroll gratis, Kelas Saya, Ruang Belajar, progres, pengaturan.

Use case (Blueprint 4.x): UC-EL-01 daftar kelas, UC-EL-02 enroll kelas gratis, UC-EL-03 materi
teks/video, UC-EL-04 tandai selesai + progres, UC-EL-05 mengerjakan kuis, UC-EL-06 hasil kuis +
pembahasan, UC-EL-07 kecepatan video dan target belajar.

Aturan penting:
  * progress_percent selalu DIHITUNG dari lesson_progress (tidak ada kolom persen yang disimpan).
  * Kursus hasil checkout masuk lewat tabel enrollments (source='order'), jadi otomatis tampil di
    Kelas Saya tanpa kode khusus di sini.
  * Ruang Belajar, API progres, dan kuis hanya untuk Member yang punya baris enrollments untuk kelas itu.
  * Kuis dinilai di server (scoring.score_quiz). Halaman pengerjaan tidak pernah memuat kunci jawaban.
    Batas waktu, jawaban sementara, dan penutupan percobaan seluruhnya ditentukan server.
"""
import hmac
import json
import os
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit

from flask import (Response, abort, current_app, flash, g, jsonify, make_response, redirect,
                   render_template, request, session, url_for)

from ..db import get_db
from ..editor.access import editor_required
from ..editor import media
from ..editor.media import UploadError
from ..saves import is_saved, toggle_save
from ..search import related_for
from ..module_settings import MSG_SAVE_FAILED, get_setting, set_setting
from ..pagination import build_pager
from ..messages import (
    MSG_ALREADY_ENROLLED, MSG_API_LOGIN_REQUIRED, MSG_CHANGE_FAILED, MSG_DATA_INVALID, MSG_JSON_REQUIRED,
    MSG_NOT_ENROLLED, MSG_PRICE_RANGE, MSG_REQUEST_REJECTED,
)
from ..utils import (CSRF_SESSION_KEY, MSG_CSRF, admin_required, csrf_valid, is_safe_next, log_activity,
                     login_required, notify, now_iso, slugify)
from . import bp, certificate, quiz as quizlib, quiz_flow as quizflow

LEVELS = (("pemula", "Pemula"), ("menengah", "Menengah"), ("lanjut", "Lanjut"))
LEVEL_LABEL = dict(LEVELS)
LIST_PER_PAGE = 9

# Pengaturan E-Learning disimpan di module_settings (module_key = 'elearning').
SPEED_CHOICES = ("0.5", "0.75", "1", "1.25", "1.5", "1.75", "2")
DEFAULT_SPEED = "1"
GOAL_MIN, GOAL_MAX, GOAL_STEP = 5, 480, 5
DEFAULT_GOAL = 30
SETTING_SPEED = "playback_speed"
SETTING_GOAL = "daily_goal_min"

# "Hari ini" untuk target belajar dihitung dalam WIB (UTC+7); stempel waktu disimpan dalam UTC.
LOCAL_OFFSET = "+7 hours"



# --------------------------------------------------------------------------
# Pembantu data
# --------------------------------------------------------------------------
def progress_percent(done, total):
    """Persentase progres 0-100 dari jumlah materi selesai / total materi."""
    if not total:
        return 0
    return max(0, min(100, round(done * 100 / total)))


def format_rupiah(value):
    return f"Rp {int(value):,}".replace(",", ".")


def format_minutes(minutes):
    """75 -> '1 j 15 mnt', 40 -> '40 mnt'."""
    minutes = int(minutes or 0)
    if minutes < 60:
        return f"{minutes} mnt"
    hours, rest = divmod(minutes, 60)
    return f"{hours} j {rest} mnt" if rest else f"{hours} j"


def _course_query(extra_select="", extra_join="", order_by=""):
    """SELECT kursus terbit + jumlah materi, total menit, harga, dan slug produk (bila ada).

    Harga diambil dari products.course_id; kursus tanpa produk atau berharga 0 = gratis.
    Tanpa string dari pengguna: semua parameter fungsi ini konstanta dari kode.
    """
    return f"""
    SELECT c.*, cat.name AS category_name{extra_select},
           (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id
             AND l.moderation_status = 'visible') AS lesson_count,
           (SELECT COALESCE(SUM(l.duration_min), 0) FROM lessons l WHERE l.course_id = c.id
             AND l.moderation_status = 'visible') AS total_minutes,
           (SELECT p.price FROM products p
             WHERE p.course_id = c.id AND p.product_type = 'course' AND p.creator_id IS c.creator_id
             ORDER BY p.id LIMIT 1) AS price,
           (SELECT p.slug FROM products p
             WHERE p.course_id = c.id AND p.product_type = 'course'
               AND p.creator_id IS c.creator_id AND p.is_active = 1 AND p.moderation_status = 'visible'
             ORDER BY p.id LIMIT 1) AS product_slug
      FROM courses c
      LEFT JOIN categories cat ON cat.id = c.category_id{extra_join}
     WHERE c.is_published = 1 AND c.publication_status = 'approved'
       AND c.moderation_status = 'visible' {{where}}
     {order_by}
    """


def _course_view(row):
    """Baris kursus -> dict dengan penanda gratis/berbayar. Tanpa produk = gratis."""
    course = dict(row)
    course["is_free"] = course["price"] is None or course["price"] <= 0
    course["level_label"] = LEVEL_LABEL.get(course["level"], course["level"].title())
    return course


def get_course(course_id):
    row = get_db().execute(_course_query().format(where="AND c.id = ?"), (course_id,)).fetchone()
    return _course_view(row) if row else None


def get_lessons(course_id, include_moderated=False):
    moderation_filter = "" if include_moderated else "AND moderation_status = 'visible'"
    return get_db().execute(
        "SELECT id, order_no, title, content_type, content_body, video_url, duration_min, image_url, "
        "moderation_status, moderation_reason "
        "FROM lessons WHERE course_id = ? " + moderation_filter + " ORDER BY order_no ASC, id ASC",
        (course_id,),
    ).fetchall()


def completed_lesson_ids(user_id, course_id):
    rows = get_db().execute(
        "SELECT lp.lesson_id FROM lesson_progress lp JOIN lessons l ON l.id = lp.lesson_id "
        "WHERE lp.user_id = ? AND l.course_id = ? AND l.moderation_status = 'visible'",
        (user_id, course_id),
    ).fetchall()
    return {r["lesson_id"] for r in rows}


def get_enrollment(user_id, course_id):
    return get_db().execute(
        "SELECT * FROM enrollments WHERE user_id = ? AND course_id = ?", (user_id, course_id)
    ).fetchone()


def course_progress(user_id, course_ids):
    """{course_id: {done, total, percent}} dihitung dari lesson_progress."""
    ids = list(course_ids)
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = get_db().execute(
        f"""
        SELECT l.course_id AS course_id,
               COUNT(*) AS total,
               SUM(CASE WHEN lp.id IS NOT NULL THEN 1 ELSE 0 END) AS done
          FROM lessons l
          LEFT JOIN lesson_progress lp ON lp.lesson_id = l.id AND lp.user_id = ?
         WHERE l.course_id IN ({marks}) AND l.moderation_status = 'visible'
         GROUP BY l.course_id
        """,
        (user_id, *ids),
    ).fetchall()
    result = {cid: {"done": 0, "total": 0, "percent": 0} for cid in ids}
    for r in rows:
        done, total = r["done"] or 0, r["total"] or 0
        result[r["course_id"]] = {"done": done, "total": total, "percent": progress_percent(done, total)}
    return result


def resume_lesson(lessons, done_ids):
    """Materi untuk tombol Lanjutkan: yang belum selesai pertama; semua selesai -> materi pertama."""
    for lesson in lessons:
        if lesson["id"] not in done_ids:
            return lesson
    return lessons[0] if lessons else None


def resume_lessons(user_id, course_ids):
    """{course_id: baris materi untuk tombol Lanjutkan, atau None}, dihitung dengan SATU kueri.

    Aturan sama dengan resume_lesson(): materi pertama (urutan order_no, id) yang belum selesai;
    bila semua selesai -> materi pertama; kursus tanpa materi -> None. Jumlah kueri tidak
    bergantung pada banyaknya kursus (menggantikan get_lessons + completed_lesson_ids per kursus).
    """
    ids = list(course_ids)
    result = {cid: None for cid in ids}
    if not ids:
        return result
    marks = ",".join("?" for _ in ids)
    rows = get_db().execute(
        f"""
        SELECT l.course_id AS course_id, l.id AS id, l.order_no AS order_no,
               MAX(CASE WHEN lp.id IS NOT NULL THEN 1 ELSE 0 END) AS done
          FROM lessons l
          LEFT JOIN lesson_progress lp ON lp.lesson_id = l.id AND lp.user_id = ?
         WHERE l.course_id IN ({marks}) AND l.moderation_status = 'visible'
         GROUP BY l.id
         ORDER BY l.course_id ASC, l.order_no ASC, l.id ASC
        """,
        (user_id, *ids),
    ).fetchall()
    first, pending = {}, {}
    for r in rows:
        cid = r["course_id"]
        first.setdefault(cid, r)
        if not r["done"]:
            pending.setdefault(cid, r)
    for cid in first:
        result[cid] = pending.get(cid, first[cid])
    return result


def minutes_studied_today(user_id):
    """Menit belajar hari ini (WIB) = total durasi materi yang ditandai selesai hari ini."""
    row = get_db().execute(
        "SELECT COALESCE(SUM(l.duration_min), 0) AS minutes "
        "FROM lesson_progress lp JOIN lessons l ON l.id = lp.lesson_id "
        "WHERE lp.user_id = ? AND date(lp.completed_at, ?) = date('now', ?)",
        (user_id, LOCAL_OFFSET, LOCAL_OFFSET),
    ).fetchone()
    return int(row["minutes"] or 0)


# --------------------------------------------------------------------------
# Pengaturan modul (kecepatan video, target belajar)
# --------------------------------------------------------------------------
def get_settings(user_id):
    speed = get_setting(user_id, "elearning", SETTING_SPEED)
    if speed not in SPEED_CHOICES:
        speed = DEFAULT_SPEED
    try:
        goal = int(get_setting(user_id, "elearning", SETTING_GOAL) or DEFAULT_GOAL)
    except (TypeError, ValueError):
        goal = DEFAULT_GOAL
    if not GOAL_MIN <= goal <= GOAL_MAX:
        goal = DEFAULT_GOAL
    return {"speed": speed, "goal": goal}


def save_settings(user_id, speed, goal):
    set_setting(user_id, "elearning", SETTING_SPEED, speed, commit=False)
    set_setting(user_id, "elearning", SETTING_GOAL, goal, commit=False)
    log_activity("elearning", "elearning_settings",
                 f"Kecepatan video {speed_label(speed)}; target belajar {goal} menit/hari", commit=False)
    get_db().commit()


def speed_label(speed):
    return "Normal (1×)" if speed == "1" else f"{speed.replace('.', ',')}×"


# --------------------------------------------------------------------------
# Konten materi: teks -> blok, video -> embed aman
# --------------------------------------------------------------------------
def text_blocks(text):
    """Isi materi (teks biasa) -> [{'type': 'p'|'code', 'text': ...}].

    Paragraf dipisah baris kosong; baris yang menjorok 4 spasi/tab menjadi blok kode.
    Output tetap teks mentah: Jinja yang meng-escape, jadi aman dari XSS.
    """
    blocks, para, code = [], [], []

    def flush_para():
        if para:
            blocks.append({"type": "p", "text": " ".join(s.strip() for s in para)})
            para.clear()

    def flush_code():
        while code and not code[-1].strip():
            code.pop()
        if code:
            blocks.append({"type": "code", "text": "\n".join(code)})
        code.clear()

    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        if raw.startswith(("    ", "\t")) and raw.strip():
            flush_para()
            code.append(raw[4:] if raw.startswith("    ") else raw[1:])
        elif not raw.strip():
            if code:
                code.append("")      # baris kosong di dalam kode, dibuang bila berada di ujung
            else:
                flush_para()
        else:
            flush_code()
            para.append(raw)
    flush_para()
    flush_code()
    return blocks


_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_VIMEO_ID = re.compile(r"^\d{6,12}$")
_FILE_EXT = (".mp4", ".webm", ".ogg")


def video_embed(url):
    """Tautan video -> {'kind', 'src'} untuk iframe/<video>, atau None bila tidak didukung.

    Hanya https dan hanya YouTube, Vimeo, atau berkas langsung (.mp4/.webm/.ogg).
    Tautan lain ditolak agar tidak ada iframe ke situs sembarang.
    """
    if not url:
        return None
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname:
        return None
    host = parts.hostname.lower()
    segments = [s for s in parts.path.split("/") if s]

    video_id = None
    if host in ("youtu.be", "www.youtu.be") and segments:
        video_id = segments[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"):
        if segments[:1] == ["watch"]:
            video_id = (parse_qs(parts.query).get("v") or [""])[0]
        elif segments[:1] in (["embed"], ["shorts"], ["live"]) and len(segments) > 1:
            video_id = segments[1]
    if video_id and _YT_ID.match(video_id):
        return {"kind": "youtube",
                "src": f"https://www.youtube-nocookie.com/embed/{video_id}?enablejsapi=1&rel=0&playsinline=1"}

    candidate = None
    if host in ("vimeo.com", "www.vimeo.com") and segments:
        candidate = segments[0]
    elif host == "player.vimeo.com" and segments[:1] == ["video"] and len(segments) > 1:
        candidate = segments[1]
    if candidate and _VIMEO_ID.match(candidate):
        return {"kind": "vimeo", "src": f"https://player.vimeo.com/video/{candidate}"}

    if parts.path.lower().endswith(_FILE_EXT):
        return {"kind": "file", "src": url.strip()}
    return None


# --------------------------------------------------------------------------
# Daftar kelas (UC-EL-01) dan detail kelas
# --------------------------------------------------------------------------
@bp.route("/")
def index():
    db = get_db()
    requested = (request.args.get("level") or "").strip().lower()
    level = requested if requested in LEVEL_LABEL else None
    unknown_level = bool(requested) and level is None

    rows = db.execute(
        _course_query(order_by="ORDER BY c.created_at DESC, c.id DESC").format(where="")
    ).fetchall()
    all_courses = [_course_view(r) for r in rows]
    counts = {key: 0 for key, _ in LEVELS}
    for c in all_courses:
        counts[c["level"]] = counts.get(c["level"], 0) + 1
    filtered_courses = [c for c in all_courses if level is None or c["level"] == level]
    pager = build_pager(
        len(filtered_courses), request.args.get("halaman"), LIST_PER_PAGE,
        "elearning.index", level=level,
    )
    courses = filtered_courses[pager["offset"]:pager["offset"] + pager["per_page"]]

    progress, enrolled_ids = {}, set()
    if g.user is not None:
        progress = course_progress(g.user["id"], [c["id"] for c in courses])
        enrolled_ids = {
            r["course_id"] for r in db.execute(
                "SELECT course_id FROM enrollments WHERE user_id = ?", (g.user["id"],))
        }
    return render_template(
        "elearning/index.html",
        page_title="Daftar Kelas",
        courses=courses,
        levels=LEVELS,
        level=level,
        unknown_level=unknown_level,
        counts=counts,
        total_count=len(all_courses),
        pager=pager,
        progress=progress,
        enrolled_ids=enrolled_ids,
        format_rupiah=format_rupiah,
        format_minutes=format_minutes,
    )


@bp.route("/kelas/<int:course_id>")
def course_detail(course_id):
    course = get_course(course_id)
    if course is None:
        abort(404)
    lessons = get_lessons(course_id)
    enrolled, done_ids, progress, resume, quizzes = False, set(), None, None, []
    if g.user is not None:
        enrolled = get_enrollment(g.user["id"], course_id) is not None
        if enrolled:
            done_ids = completed_lesson_ids(g.user["id"], course_id)
            progress = course_progress(g.user["id"], [course_id])[course_id]
            resume = resume_lesson(lessons, done_ids)
            _sweep_expired(course_id)
            quizzes = quizlib.quiz_summaries(get_db(), g.user["id"], course_id)
    earned = certificate.award(get_db(), g.user["id"], course_id, course["title"]) if enrolled else None
    return render_template(
        "elearning/course_detail.html",
        page_title=course["title"],
        course=course,
        lessons=lessons,
        can_manage_quiz=g.user is not None and course["creator_id"] == g.user["id"],
        enrolled=enrolled,
        done_ids=done_ids,
        progress=progress,
        resume=resume,
        quizzes=quizzes,
        certificate=earned,
        related_items=related_for("kelas", course_id),
        saved=is_saved(get_db(), g.user["id"] if g.user else None, "course", course_id),
        format_rupiah=format_rupiah,
        format_minutes=format_minutes,
    )


@bp.route("/kelas/<int:course_id>/simpan", methods=["POST"])
@login_required
def save_course(course_id):
    course = get_course(course_id)
    if course is None:
        abort(404)
    back = request.form.get("next", "")
    target = back if is_safe_next(back) else url_for("elearning.course_detail", course_id=course_id)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)
    action = request.form.get("action", "add")
    if action not in ("add", "remove"):
        abort(400)
    db = get_db()
    try:
        changed = toggle_save(db, g.user["id"], "course", course_id, action, now_iso())
        if changed:
            log_activity("elearning", "save_course" if action == "add" else "unsave_course",
                         course["title"], commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan kelas id=%s", course_id)
        flash(MSG_CHANGE_FAILED, "error")
        return redirect(target)
    if action == "add":
        flash("Kelas disimpan." if changed else "Kelas ini sudah tersimpan.",
              "success" if changed else "info")
    else:
        flash("Kelas dihapus dari Tersimpan." if changed else "Kelas ini belum tersimpan.",
              "success" if changed else "info")
    return redirect(target)


def _earned_certificate(course):
    if g.get("user") is None or get_enrollment(g.user["id"], course["id"]) is None:
        return None
    return certificate.award(get_db(), g.user["id"], course["id"], course["title"])


@bp.route("/kelas/<int:course_id>/sertifikat")
@login_required
def certificate_page(course_id):
    course = get_course(course_id)
    if course is None:
        abort(404)
    earned = _earned_certificate(course)
    if earned is None:
        abort(404)
    return render_template(
        "elearning/certificate.html",
        page_title=f"Sertifikat {course['title']}",
        course=course,
        certificate=earned,
    )


@bp.route("/kelas/<int:course_id>/sertifikat.pdf")
@login_required
def certificate_pdf(course_id):
    course = get_course(course_id)
    if course is None:
        abort(404)
    earned = _earned_certificate(course)
    if earned is None:
        abort(404)
    filename = "".join(ch for ch in course["slug"] if ch.isalnum() or ch in "-_") or "kelas"
    resp = Response(certificate.pdf_bytes(earned), mimetype="application/pdf")
    resp.headers["Content-Disposition"] = f'attachment; filename="sertifikat-{filename}.pdf"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


# --------------------------------------------------------------------------
# Enroll kelas gratis (UC-EL-02)
# --------------------------------------------------------------------------
@bp.post("/kelas/<int:course_id>/daftar")
@login_required
def enroll(course_id):
    course = get_course(course_id)
    if course is None:
        abort(404)
    detail = url_for("elearning.course_detail", course_id=course_id)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(detail)

    user_id = g.user["id"]
    lessons = get_lessons(course_id)
    if get_enrollment(user_id, course_id) is not None:
        flash(MSG_ALREADY_ENROLLED, "info")
        target = resume_lesson(lessons, completed_lesson_ids(user_id, course_id))
        return redirect(_lesson_url(course_id, target) if target else detail)

    if not course["is_free"]:
        flash("Kelas ini berbayar. Beli lewat E-Commerce, lalu kelas muncul otomatis di Kelas Saya.", "warning")
        return redirect(detail)
    if not lessons:
        flash("Kelas ini belum punya materi, jadi belum bisa diikuti. Coba lagi nanti.", "warning")
        return redirect(detail)

    db = get_db()
    try:
        db.execute(
            "INSERT INTO enrollments (user_id, course_id, source, enrolled_at) VALUES (?, ?, 'free', ?)",
            (user_id, course_id, now_iso()),
        )
        log_activity("elearning", "enroll", f"Mendaftar kelas gratis: {course['slug']}", commit=False)
        notify(user_id, "Pendaftaran kelas berhasil",
               f"Anda terdaftar di {course['title']}. Selamat belajar!",
               link=url_for("elearning.my_courses"), module="elearning", commit=False)
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()  # permintaan ganda bersamaan: pendaftaran pertama sudah tersimpan
        flash(MSG_ALREADY_ENROLLED, "info")
        return redirect(detail)
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal enroll user_id=%s course_id=%s", user_id, course_id)
        flash("Pendaftaran belum bisa disimpan. Coba lagi sebentar lagi.", "error")
        return redirect(detail)

    flash(f"Berhasil mengikuti kelas {course['title']}. Selamat belajar!", "success")
    return redirect(_lesson_url(course_id, lessons[0]))


def _lesson_url(course_id, lesson):
    return url_for("elearning.lesson", course_id=course_id, order_no=lesson["order_no"])


# --------------------------------------------------------------------------
# Kelas Saya
# --------------------------------------------------------------------------
@bp.route("/kelas-saya")
@login_required
def my_courses():
    db = get_db()
    user_id = g.user["id"]
    _sweep_expired()
    rows = db.execute(
        _course_query(
            extra_select=", e.source AS enroll_source, e.enrolled_at AS enrolled_at, e.completed_at AS completed_at",
            extra_join=" JOIN enrollments e ON e.course_id = c.id AND e.user_id = ?",
            order_by="""ORDER BY COALESCE(
                (SELECT MAX(datetime(lp.completed_at)) FROM lesson_progress lp
                   JOIN lessons l ON l.id = lp.lesson_id
                  WHERE lp.user_id = e.user_id AND l.course_id = c.id),
                datetime(e.enrolled_at)) DESC, e.id DESC""",
        ).format(where=""),
        (user_id,),
    ).fetchall()
    courses = [_course_view(r) for r in rows]
    progress = course_progress(user_id, [c["id"] for c in courses])

    targets = resume_lessons(user_id, [c["id"] for c in courses])
    resume_urls = {cid: (_lesson_url(cid, t) if t else None) for cid, t in targets.items()}

    settings = get_settings(user_id)
    studied = minutes_studied_today(user_id)
    return render_template(
        "elearning/my_courses.html",
        page_title="Kelas Saya",
        courses=courses,
        progress=progress,
        resume_urls=resume_urls,
        goal=settings["goal"],
        studied=studied,
        goal_percent=progress_percent(studied, settings["goal"]),
        format_rupiah=format_rupiah,
        format_minutes=format_minutes,
    )


# --------------------------------------------------------------------------
# Ruang Belajar (UC-EL-03) dan tandai selesai (UC-EL-04)
# --------------------------------------------------------------------------
@bp.route("/kelas/<int:course_id>/materi/<int:order_no>")
@login_required
def lesson(course_id, order_no):
    course = get_course(course_id)
    if course is None:
        abort(404)
    user_id = g.user["id"]

    # Tolak akses bila belum terdaftar: kembali ke detail kelas dengan penjelasan.
    if get_enrollment(user_id, course_id) is None:
        flash(MSG_NOT_ENROLLED, "error")
        return redirect(url_for("elearning.course_detail", course_id=course_id))

    lessons = get_lessons(course_id)
    index_of = next((i for i, l in enumerate(lessons) if l["order_no"] == order_no), None)
    if index_of is None:
        abort(404)
    current = lessons[index_of]
    done_ids = completed_lesson_ids(user_id, course_id)
    progress = course_progress(user_id, [course_id])[course_id]

    embed = video_embed(current["video_url"]) if current["content_type"] == "video" else None
    return render_template(
        "elearning/lesson.html",
        page_title=current["title"],
        course=course,
        lessons=lessons,
        current=current,
        prev_lesson=lessons[index_of - 1] if index_of > 0 else None,
        next_lesson=lessons[index_of + 1] if index_of + 1 < len(lessons) else None,
        position=index_of + 1,
        done_ids=done_ids,
        progress=progress,
        blocks=text_blocks(current["content_body"]),
        embed=embed,
        el_settings=get_settings(user_id),
        quizzes=quizlib.quiz_summaries(get_db(), user_id, course_id),
        format_minutes=format_minutes,
        speed_label=speed_label,
    )


def _json_error(message, status):
    resp = jsonify(ok=False, error=message)
    resp.status_code = status
    return resp


@bp.post("/api/materi/<int:lesson_id>/selesai")
def api_lesson_complete(lesson_id):
    """Tandai (atau batalkan) materi selesai. Body JSON: {"completed": true|false}.

    Respons memuat hitungan terbaru sehingga halaman memperbarui progress bar tanpa reload.
    """
    if g.get("user") is None:
        return _json_error(MSG_API_LOGIN_REQUIRED, 401)
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return _json_error(MSG_REQUEST_REJECTED, 403)
    if not request.is_json:
        return _json_error(MSG_JSON_REQUIRED, 415)
    expected = session.get(CSRF_SESSION_KEY)
    sent = request.headers.get("X-CSRF-Token", "")
    if not expected or sent != expected:
        return _json_error(MSG_CSRF, 403)

    data = request.get_json(silent=True)
    completed = data.get("completed", True) if isinstance(data, dict) else None
    if not isinstance(completed, bool):
        return _json_error(MSG_DATA_INVALID, 400)

    db = get_db()
    user_id = g.user["id"]
    row = db.execute(
        "SELECT l.id, l.course_id, l.order_no, l.title FROM lessons l "
        "JOIN courses c ON c.id = l.course_id "
        "WHERE l.id = ? AND l.moderation_status = 'visible' AND c.is_published = 1 "
        "AND c.publication_status = 'approved' AND c.moderation_status = 'visible'",
        (lesson_id,),
    ).fetchone()
    if row is None:
        return _json_error("Materi tidak ditemukan.", 404)
    if get_enrollment(user_id, row["course_id"]) is None:
        return _json_error(MSG_NOT_ENROLLED, 403)

    try:
        if completed:
            cur = db.execute(
                "INSERT OR IGNORE INTO lesson_progress (user_id, lesson_id, completed_at) VALUES (?, ?, ?)",
                (user_id, lesson_id, now_iso()),
            )
            if cur.rowcount:
                log_activity("elearning", "lesson_complete",
                             f"Materi {row['order_no']} selesai: {row['title']}", commit=False)
        else:
            db.execute("DELETE FROM lesson_progress WHERE user_id = ? AND lesson_id = ?", (user_id, lesson_id))
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan progres user_id=%s lesson_id=%s", user_id, lesson_id)
        return _json_error("Progres belum bisa disimpan. Coba lagi sebentar lagi.", 503)

    stats = course_progress(user_id, [row["course_id"]])[row["course_id"]]
    resp = jsonify(
        ok=True,
        lesson_id=lesson_id,
        completed=completed,
        done=stats["done"],
        total=stats["total"],
        progress_percent=stats["percent"],
        course_completed=stats["total"] > 0 and stats["done"] >= stats["total"],
        studied_today=minutes_studied_today(user_id),
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _quiz_storage_key(user_id, quiz_id, attempt_id=None):
    """Kunci penyimpanan jawaban sementara di browser; memuat id pengguna agar akun tidak saling timpa."""
    return f"dke:quiz:{user_id}:{quiz_id}" + (f":{attempt_id}" if attempt_id else "")


GRACE_SECONDS = quizflow.GRACE_SECONDS  # toleransi pengiriman otomatis saat waktu habis (detik)


def _quiz_course(course_id):
    """(course, None) untuk peserta terdaftar, atau (None, redirect)."""
    course = get_course(course_id)
    if course is None:
        abort(404)
    if get_enrollment(g.user["id"], course_id) is None:
        flash(MSG_NOT_ENROLLED, "error")
        return None, redirect(url_for("elearning.course_detail", course_id=course_id))
    return course, None


def _quiz_context(course_id, quiz_id=None):
    """(course, quiz, None) atau (None, None, redirect). Kuis draft/terhapus = tidak ada."""
    course, denied = _quiz_course(course_id)
    if denied is not None:
        return None, None, denied
    quiz = quizlib.get_quiz(get_db(), course_id, quiz_id)
    if quiz is None:
        if quiz_id:
            abort(404)
        flash("Kelas ini belum memiliki kuis.", "info")
        return None, None, redirect(url_for("elearning.course_detail", course_id=course_id))
    return course, quiz, None


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def _needs_start(quiz):
    return bool(quiz["duration_min"] or quiz["max_attempts"])


def _sweep_expired(course_id=None):
    """Tutup percobaan milik pengguna ini yang sudah kedaluwarsa (peserta tidak sempat mengirim)."""
    if g.get("user") is not None:
        quizflow.expire_attempts(get_db(), g.user["id"], user_id=g.user["id"], course_id=course_id)


def _result_redirect(course_id, attempt_id):
    return redirect(url_for("elearning.quiz_result", course_id=course_id, attempt_id=attempt_id))


@bp.route("/kelas/<int:course_id>/kuis")
@bp.route("/kelas/<int:course_id>/kuis/<int:quiz_id>")
@login_required
def quiz(course_id, quiz_id=None):
    course, quiz_row, denied = _quiz_context(course_id, quiz_id)
    if denied is not None:
        return denied
    db, user_id = get_db(), g.user["id"]
    attempt = quizlib.open_attempt(db, user_id, quiz_row["id"])
    saved, left = {}, None
    if attempt is not None:
        left = quizlib.seconds_left(attempt)
        if left is not None and left <= 0:
            # Waktu habis (juga bila halaman baru dibuka sekarang): kumpulkan jawaban yang tersimpan di server.
            try:
                quizflow.close_with_saved_answers(db, attempt)
                db.commit()
            except sqlite3.Error:
                db.rollback()
                current_app.logger.exception("Gagal menutup kuis yang waktunya habis id=%s", attempt["id"])
                flash(MSG_SAVE_FAILED, "error")
                return redirect(url_for("elearning.course_detail", course_id=course_id))
            flash("Waktu habis. Jawaban yang sudah tersimpan dikumpulkan dan dinilai otomatis.", "warning")
            return _result_redirect(course_id, attempt["id"])
        snap = json.loads(attempt["snapshot_json"])
        saved = quizlib.saved_responses(snap, attempt)
    elif _needs_start(quiz_row):
        snap = None
    else:
        snap = quizlib.snapshot(db, quiz_row)
    summary = next(s for s in quizlib.quiz_summaries(db, user_id, course_id) if s["id"] == quiz_row["id"])
    return _no_store(make_response(render_template(
        "elearning/quiz.html",
        page_title=quiz_row["title"],
        course=course,
        quiz=quiz_row,
        questions=quizlib.public_questions(snap) if snap else None,
        attempt_id=attempt["id"] if attempt else None,
        seconds_left=None if left is None else max(0, left),
        saved=saved,
        saved_at=attempt["last_saved_at"] if attempt else None,
        save_url=url_for("elearning.quiz_save", course_id=course_id, quiz_id=quiz_row["id"]) if attempt else None,
        storage_key=_quiz_storage_key(user_id, quiz_row["id"], attempt["id"] if attempt else None),
        summary=summary,
    )))


@bp.post("/kelas/<int:course_id>/kuis/<int:quiz_id>/mulai")
@login_required
def quiz_start(course_id, quiz_id):
    target = url_for("elearning.quiz", course_id=course_id, quiz_id=quiz_id)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)
    course, quiz_row, denied = _quiz_context(course_id, quiz_id)
    if denied is not None:
        return denied
    db = get_db()
    # Percobaan lama yang kedaluwarsa ditutup dulu: ia tetap memakai jatah dan tidak bisa dilanjutkan.
    quizflow.expire_attempts(db, g.user["id"], user_id=g.user["id"], quiz_id=quiz_id)
    try:
        db.execute("BEGIN IMMEDIATE")  # cegah dua permintaan melewati batas percobaan
        if quizlib.start_attempt(db, g.user["id"], quiz_row) is None:
            flash("Jatah percobaan untuk kuis ini sudah habis.", "warning")
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal memulai kuis id=%s", quiz_id)
        flash(MSG_SAVE_FAILED, "error")
    return redirect(target)


def _read_responses(questions):
    """Baca field formulir sesuai tipe soal. Field lain (mis. score) diabaikan."""
    responses = {}
    for q in questions:
        name, data = f"q_{q['id']}", q["data"]
        if q["qtype"] == "multiple":
            responses[q["id"]] = request.form.getlist(name)
        elif q["qtype"] in ("order", "match"):
            items = data["items" if q["qtype"] == "order" else "pairs"]
            responses[q["id"]] = {x["id"]: request.form.get(f"{name}_{x['id']}", "") for x in items}
        else:
            responses[q["id"]] = request.form.get(name, "")
    return responses


@bp.post("/kelas/<int:course_id>/kuis/kumpul")
@bp.post("/kelas/<int:course_id>/kuis/<int:quiz_id>/kumpul")
@login_required
def quiz_submit(course_id, quiz_id=None):
    """Nilai di server, simpan percobaan, lalu redirect ke hasil (Post/Redirect/Get).

    Waktu ditentukan server. Kiriman yang tiba dalam toleransi setelah batas waktu (pengiriman otomatis
    peramban) dinilai; yang lebih lambat diabaikan isinya dan yang dinilai adalah jawaban tersimpan.
    """
    quiz_url = url_for("elearning.quiz", course_id=course_id, quiz_id=quiz_id)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(quiz_url)
    course, quiz_row, denied = _quiz_context(course_id, quiz_id)
    if denied is not None:
        return denied
    db, user_id = get_db(), g.user["id"]
    try:
        db.execute("BEGIN IMMEDIATE")
        attempt = quizlib.open_attempt(db, user_id, quiz_row["id"])
        sent = request.form.get("attempt_id", "")
        if sent and (attempt is None or sent != str(attempt["id"])):
            done = db.execute(
                "SELECT id FROM quiz_attempts WHERE id = ? AND user_id = ? AND quiz_id = ? AND status = 'submitted'",
                (int(sent) if sent.isascii() and sent.isdigit() else -1, user_id, quiz_row["id"])).fetchone()
            db.rollback()
            if done is not None:  # kirim ganda (klik dua kali, kembali lalu kirim lagi): arahkan ke hasilnya
                flash("Jawaban ini sudah dikumpulkan sebelumnya.", "info")
                return _result_redirect(course_id, done["id"])
            flash("Percobaan ini sudah ditutup.", "warning")
            return redirect(quiz_url)
        if attempt is None:
            if _needs_start(quiz_row):
                db.rollback()
                flash("Tekan Mulai kuis terlebih dulu.", "warning")
                return redirect(quiz_url)
            attempt = quizlib.start_attempt(db, user_id, quiz_row)
        left = quizlib.seconds_left(attempt)
        if left is not None and left < -GRACE_SECONDS:
            flash("Waktu habis. Yang dinilai adalah jawaban terakhir yang tersimpan di server.", "warning")
            quizflow.close_with_saved_answers(db, attempt)
        else:
            responses = _read_responses(json.loads(attempt["snapshot_json"])["questions"])
            quizflow.close_attempt(db, attempt, responses, auto=left is not None and left <= 0)
        db.commit()
        return _result_redirect(course_id, attempt["id"])
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan kuis user_id=%s course_id=%s", user_id, course_id)
        flash("Jawaban belum bisa dikumpulkan. Coba lagi; jawaban Anda masih tersimpan di peramban ini.", "error")
        return redirect(quiz_url)


def _api_guard():
    """Pemeriksaan umum endpoint JSON kuis: login, asal permintaan, tipe JSON, token CSRF. Error atau None."""
    if g.get("user") is None:
        return _json_error(MSG_API_LOGIN_REQUIRED, 401)
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return _json_error(MSG_REQUEST_REJECTED, 403)
    if not request.is_json:
        return _json_error(MSG_JSON_REQUIRED, 415)
    expected = session.get(CSRF_SESSION_KEY)
    if not expected or not hmac.compare_digest(str(expected), request.headers.get("X-CSRF-Token", "")):
        return _json_error(MSG_CSRF, 403)
    return None


@bp.post("/kelas/<int:course_id>/kuis/<int:quiz_id>/simpan")
def quiz_save(course_id, quiz_id):
    """Simpan jawaban sementara ke server (dipanggil quiz.js secara berkala). Body JSON:
    {"attempt_id": 12, "answers": {"<id soal>": jawaban}}.

    Hanya percobaan terbuka milik pengguna yang login yang bisa disimpan, dan hanya selama waktu belum
    habis menurut jam server. Jawaban menggantikan simpanan sebelumnya, sehingga mengosongkan soal ikut
    tersimpan. Ukuran kiriman dibatasi.
    """
    denied = _api_guard()
    if denied is not None:
        return denied
    # Baca paling banyak batas + 1 byte, jadi kiriman raksasa (juga tanpa Content-Length) tidak dimuat penuh.
    raw = request.stream.read(quizlib.MAX_SAVE_BYTES + 1)
    if len(raw) > quizlib.MAX_SAVE_BYTES:
        return _json_error("Jawaban terlalu besar untuk disimpan.", 413)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        data = None
    attempt_id = data.get("attempt_id") if isinstance(data, dict) else None
    if not isinstance(data, dict) or type(attempt_id) is not int or not isinstance(data.get("answers"), dict):
        return _json_error(MSG_DATA_INVALID, 400)
    db, user_id = get_db(), g.user["id"]
    if get_enrollment(user_id, course_id) is None:
        return _json_error(MSG_NOT_ENROLLED, 403)
    quiz_row = quizlib.get_quiz(db, course_id, quiz_id)
    if quiz_row is None:
        return _json_error("Kuis tidak ditemukan.", 404)
    attempt = quizlib.open_attempt(db, user_id, quiz_id)
    if attempt is None or attempt["id"] != attempt_id:
        # Sudah ditutup (dikumpulkan di tab lain, atau ditutup server): beri tahu ke mana harus pergi.
        done = db.execute("SELECT id FROM quiz_attempts WHERE id = ? AND user_id = ? AND quiz_id = ? "
                          "AND status = 'submitted'", (attempt_id, user_id, quiz_id)).fetchone()
        resp = jsonify(ok=False, closed=True, error="Percobaan ini sudah ditutup.",
                       result_url=url_for("elearning.quiz_result", course_id=course_id, attempt_id=done["id"])
                       if done else url_for("elearning.quiz", course_id=course_id, quiz_id=quiz_id))
        resp.status_code = 409
        return _no_store(resp)
    left = quizlib.seconds_left(attempt)
    try:
        if left is not None and left <= 0:
            quizflow.close_with_saved_answers(db, attempt)
            db.commit()
            resp = jsonify(ok=False, expired=True, error="Waktu habis.",
                           result_url=url_for("elearning.quiz_result", course_id=course_id, attempt_id=attempt["id"]))
            resp.status_code = 409
            return _no_store(resp)
        answered, saved = quizlib.save_answers(db, attempt, json.loads(attempt["snapshot_json"]), data["answers"])
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan jawaban sementara attempt_id=%s", attempt_id)
        return _json_error(MSG_SAVE_FAILED, 503)
    if not saved:
        return _no_store(jsonify(ok=False, closed=True, error="Percobaan ini sudah ditutup.",
                                 result_url=url_for("elearning.quiz_result", course_id=course_id,
                                                    attempt_id=attempt["id"])))
    return _no_store(jsonify(ok=True, answered=answered, seconds_left=left,
                             saved_at=now_iso()))


@bp.route("/kelas/<int:course_id>/kuis/hasil/<int:attempt_id>")
@login_required
def quiz_result(course_id, attempt_id):
    course, denied = _quiz_course(course_id)
    if denied is not None:
        return denied
    db = get_db()
    attempt = quizlib.get_attempt(db, g.user["id"], course_id, attempt_id)
    if attempt is None:  # tidak ada, belum selesai, atau milik pengguna lain: sama-sama 404
        if quizlib.get_quiz(db, course_id) is None:
            return _quiz_context(course_id)[2]
        abort(404)

    snap, graded = quizlib.grade_attempt(db, attempt)
    summary = quizlib.attempt_summary(attempt, graded)
    review = quizlib.build_review(snap, graded, bool(attempt["show_answers"]), bool(attempt["show_explanation"]))
    quiz_open = attempt["quiz_status"] == "published" and not attempt["deleted_at"]
    can_retry = quiz_open and (not attempt["max_attempts"] or quizlib.attempt_count(
        db, g.user["id"], attempt["quiz_id"]) < attempt["max_attempts"])
    first = quizlib.get_quiz(db, course_id)
    return _no_store(make_response(render_template(
        "elearning/quiz_result.html",
        page_title=f"Hasil {attempt['quiz_title']}",
        course=course,
        attempt=attempt,
        pass_score=snap["pass_score"],
        passed=bool(attempt["passed"]),
        course_done=get_enrollment(g.user["id"], course_id)["completed_at"] is not None,
        certificate=certificate.award(get_db(), g.user["id"], course_id, course["title"]),
        correct=graded["correct"],
        total=graded["total"],
        earned=summary["earned_text"],
        maximum=graded["max"],
        stats=summary,
        duration=quizlib.format_duration(quizlib.duration_seconds(attempt)),
        review=review,
        can_retry=can_retry,
        retry_url=url_for("elearning.quiz", course_id=course_id,
                          quiz_id=None if first and first["id"] == attempt["quiz_id"] else attempt["quiz_id"]),
        storage_key=_quiz_storage_key(g.user["id"], attempt["quiz_id"]),
        taken_at=attempt["taken_at"],
    )))


# --------------------------------------------------------------------------
# Pengaturan: kecepatan video dan target belajar (UC-EL-07)
# --------------------------------------------------------------------------
def read_settings_form(form):
    """Baca dan validasi form Belajar. Mengembalikan (nilai_untuk_form, galat, goal_int_atau_None).
    Dipakai halaman Pengaturan terpadu (app/main/settings_hub.py)."""
    errors = {}
    speed = form.get("playback_speed", "").strip()
    goal_raw = form.get("daily_goal_min", "").strip()
    if speed not in SPEED_CHOICES:
        errors["playback_speed"] = "Pilih salah satu kecepatan yang tersedia."
    goal = None
    if not goal_raw.isdigit():
        errors["daily_goal_min"] = f"Isi target dengan angka bulat antara {GOAL_MIN} dan {GOAL_MAX} menit."
    else:
        goal = int(goal_raw)
        if not GOAL_MIN <= goal <= GOAL_MAX:
            errors["daily_goal_min"] = f"Target belajar antara {GOAL_MIN} dan {GOAL_MAX} menit per hari."
    return {"speed": speed, "goal": goal_raw}, errors, goal


@bp.route("/pengaturan", methods=["GET", "POST"])
def settings():
    """Alamat lama: pengaturan E-Learning kini ada di Pengaturan > Belajar (308 menjaga metode POST)."""
    return redirect(url_for("main.settings_section", section="belajar"), code=308)


# --------------------------------------------------------------------------
# CMS kelas kreator dan persetujuan admin
# --------------------------------------------------------------------------
PUBLICATION_LABELS = {
    "draft": "Draft",
    "pending": "Menunggu Persetujuan",
    "approved": "Terbit",
    "rejected": "Ditolak",
}
MAX_COURSE_PRICE = 1_000_000_000


def _creator_course_or_404(course_id):
    where, params = ("c.id = ?", (course_id,)) if g.user["role"] == "admin" else (
        "c.id = ? AND c.creator_id = ?", (course_id, g.user["id"]))
    row = get_db().execute(
        "SELECT c.*, (SELECT p.price FROM products p WHERE p.course_id = c.id "
        "AND p.product_type = 'course' "
        "AND p.creator_id IS c.creator_id "
        f"ORDER BY p.id LIMIT 1) AS price FROM courses c WHERE {where}",
        params,
    ).fetchone()
    if row is None:
        abort(404)
    return dict(row)


def _course_form_values(course=None):
    return {
        "title": course["title"] if course else "",
        "description": course["description"] if course else "",
        "category_id": str(course["category_id"] or "") if course else "",
        "level": course["level"] if course else "pemula",
        "price": str(course["price"] or 0) if course else "0",
    }


def _read_course_form():
    values = {
        "title": " ".join((request.form.get("title") or "").split()),
        "description": (request.form.get("description") or "").strip(),
        "category_id": (request.form.get("category_id") or "").strip(),
        "level": (request.form.get("level") or "").strip(),
        "price": (request.form.get("price") or "").strip(),
    }
    errors = {}
    if not values["title"]:
        errors["title"] = "Judul kelas belum diisi. Masukkan judul kelas terlebih dulu."
    elif len(values["title"]) > 150:
        errors["title"] = "Judul maksimal 150 karakter."
    if not values["description"]:
        errors["description"] = "Deskripsi kelas belum diisi. Masukkan deskripsi kelas terlebih dulu."
    elif len(values["description"]) > 10_000:
        errors["description"] = "Deskripsi maksimal 10.000 karakter."
    categories = get_db().execute(
        "SELECT id FROM categories WHERE module_key = 'elearning'"
    ).fetchall()
    category_ids = {str(row["id"]) for row in categories}
    if values["category_id"] not in category_ids:
        errors["category_id"] = "Pilih kategori E-Learning yang tersedia."
    if values["level"] not in LEVEL_LABEL:
        errors["level"] = "Pilih tingkat kelas yang tersedia."
    if (not values["price"].isdigit() or len(values["price"]) > 10
            or int(values["price"] or 0) > MAX_COURSE_PRICE):
        errors["price"] = MSG_PRICE_RANGE.format(max_price=MAX_COURSE_PRICE)
    else:
        values["price"] = int(values["price"])
    return values, errors


def _cms_image_url(upload):
    if upload is None or not upload.filename:
        return None
    data = media.read_limited(upload.stream, media.limits()["max_bytes"])
    saved = media.save_image(get_db(), g.user["id"], upload.filename, data)
    return url_for("editor.media_file", name=saved["name"])


def _product_slug(title, course_id):
    return f"{slugify(title, 55) or 'kelas'}-{course_id}"


def _sync_course_product(db, course_id, values, thumbnail_url, publication_status="draft"):
    price = int(values["price"])
    product = db.execute(
        "SELECT id FROM products WHERE course_id = ? AND product_type = 'course' AND creator_id IS "
        "(SELECT creator_id FROM courses WHERE id = ?) ORDER BY id LIMIT 1",
        (course_id, course_id),
    ).fetchone()
    product_values = (
        values["title"], _product_slug(values["title"], course_id), values["description"],
        price, thumbnail_url, course_id,
    )
    if product:
        db.execute(
            "UPDATE products SET name = ?, slug = ?, description = ?, price = ?, image_url = ?, "
            "publication_status = ?, is_active = CASE WHEN ? = 'approved' AND ? > 0 THEN 1 ELSE 0 END "
            "WHERE id = ?",
            (*product_values[:-1], publication_status, publication_status, price, product["id"]),
        )
        db.execute("UPDATE products SET publication_status = 'draft', is_active = 0 "
                   "WHERE course_id = ? AND id != ?",
                   (course_id, product["id"]))
    else:
        db.execute(
            "INSERT INTO products (course_id, name, slug, description, price, image_url, product_type, "
            "creator_id, publication_status, is_active) "
            "VALUES (?, ?, ?, ?, ?, ?, 'course', (SELECT creator_id FROM courses WHERE id = ?), ?, ?)",
            (course_id, *product_values[:5], course_id, publication_status,
             int(publication_status == "approved" and price > 0)),
        )


def _cms_render(course=None, values=None, errors=None, status=200):
    db = get_db()
    categories = db.execute(
        "SELECT id, name FROM categories WHERE module_key = 'elearning' ORDER BY name COLLATE NOCASE"
    ).fetchall()
    lessons = get_lessons(course["id"], include_moderated=True) if course else []
    return render_template(
        "elearning/creator_edit.html", page_title="Kelola Kelas",
        course=course, values=values or _course_form_values(course), errors=errors or {},
        categories=categories, levels=LEVELS, lessons=lessons,
        status_labels=PUBLICATION_LABELS, format_rupiah=format_rupiah,
    ), status


@bp.route("/kreator/kelas")
@editor_required("elearning")
def creator_courses():
    where, params = ("", ()) if g.user["role"] == "admin" else (
        "WHERE c.creator_id = ?", (g.user["id"],))
    rows = get_db().execute(
        "SELECT c.id, c.title, c.publication_status, c.rejection_reason, "
        "c.moderation_status, c.moderation_reason, c.created_at, "
        "(SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS lesson_count "
        f"FROM courses c {where} ORDER BY c.id DESC",
        params,
    ).fetchall()
    return render_template(
        "elearning/creator_courses.html", page_title="Kelas Kreator", courses=rows,
        status_labels=PUBLICATION_LABELS,
    )


@bp.route("/kreator/kelas/baru", methods=["GET", "POST"])
@editor_required("elearning")
def creator_new_course():
    if request.method == "GET":
        return _cms_render()
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("elearning.creator_new_course"))
    action = request.form.get("action", "save")
    if action != "save":
        abort(400)
    values, errors = _read_course_form()
    thumbnail_url = None
    if not errors:
        try:
            thumbnail_url = _cms_image_url(request.files.get("thumbnail"))
        except UploadError as exc:
            errors["thumbnail"] = str(exc)
    if errors:
        return _cms_render(values=values, errors=errors, status=400)

    db = get_db()
    try:
        cursor = db.execute(
            "INSERT INTO courses (category_id, title, slug, description, level, thumbnail_url, "
            "instructor_name, is_published, creator_id, publication_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 'draft')",
            (int(values["category_id"]), values["title"], f"draft-{g.user['id']}-{os.urandom(6).hex()}",
             values["description"], values["level"], thumbnail_url, g.user["full_name"], g.user["id"]),
        )
        course_id = cursor.lastrowid
        db.execute("UPDATE courses SET slug = ? WHERE id = ?",
                   (_product_slug(values["title"], course_id), course_id))
        _sync_course_product(db, course_id, values, thumbnail_url)
        log_activity("elearning", "creator_course_create",
                     f"Kelas #{course_id} berstatus draft", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal membuat kelas untuk creator_id=%s", g.user["id"])
        flash(MSG_SAVE_FAILED, "error")
        return _cms_render(values=values, status=500)
    flash("Draft kelas berhasil dibuat. Tambahkan materi sebelum menerbitkan.", "success")
    return redirect(url_for("elearning.creator_edit_course", course_id=course_id))


@bp.route("/kreator/kelas/<int:course_id>/sunting", methods=["GET", "POST"])
@editor_required("elearning")
def creator_edit_course(course_id):
    course = _creator_course_or_404(course_id)
    if request.method == "GET":
        return _cms_render(course=course)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    action = request.form.get("action", "save")
    if action not in ("save", "submit", "publish"):
        abort(400)
    values, errors = _read_course_form()
    publish = action in ("submit", "publish")
    if publish and course["moderation_status"] != "visible":
        flash("Kelas yang dimoderasi admin hanya dapat ditampilkan kembali oleh admin.", "error")
        return redirect(url_for("elearning.creator_courses"))
    if publish and not get_lessons(course_id):
        errors["lessons"] = "Tambahkan minimal satu materi sebelum menerbitkan kelas."
    thumbnail_url = course["thumbnail_url"]
    if not errors:
        try:
            uploaded = _cms_image_url(request.files.get("thumbnail"))
            if uploaded:
                thumbnail_url = uploaded
        except UploadError as exc:
            errors["thumbnail"] = str(exc)
    if errors:
        return _cms_render(course=course, values=values, errors=errors, status=400)

    db = get_db()
    status = "approved" if publish else "draft"
    try:
        db.execute(
            "UPDATE courses SET category_id = ?, title = ?, slug = ?, description = ?, level = ?, "
            "thumbnail_url = ?, is_published = ?, publication_status = ? "
            "WHERE id = ? AND (creator_id = ? OR ? = 'admin')",
            (int(values["category_id"]), values["title"], _product_slug(values["title"], course_id),
             values["description"], values["level"], thumbnail_url, int(publish), status, course_id, g.user["id"],
             g.user["role"]),
        )
        _sync_course_product(db, course_id, values, thumbnail_url, status)
        if publish:
            db.execute("UPDATE courses SET rejection_reason = NULL WHERE id = ?", (course_id,))
        log_activity("elearning", "creator_course_publish" if publish else "creator_course_edit",
                     f"Kelas #{course_id} berstatus {status}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan kelas id=%s", course_id)
        flash(MSG_SAVE_FAILED, "error")
        return _cms_render(course=course, values=values, status=500)
    flash("Kelas berhasil diterbitkan." if publish else "Draft kelas disimpan.", "success")
    return redirect(url_for("elearning.creator_courses"))


def _mark_course_draft(db, course_id):
    row = db.execute(
        "SELECT publication_status FROM courses WHERE id = ?", (course_id,)
    ).fetchone()
    db.execute(
        "UPDATE courses SET publication_status = 'draft', is_published = 0 WHERE id = ?",
        (course_id,),
    )
    db.execute(
        "UPDATE products SET publication_status = 'draft', is_active = 0 WHERE course_id = ?",
        (course_id,),
    )
    if row and row["publication_status"] != "draft":
        log_activity(
            "elearning", "creator_course_status",
            f"Kelas #{course_id}: {row['publication_status']} -> draft; produk terkait ditarik", commit=False)


@bp.route("/kreator/kelas/<int:course_id>/materi/baru", methods=["POST"])
@editor_required("elearning")
def creator_new_lesson(course_id):
    _creator_course_or_404(course_id)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    title = " ".join((request.form.get("title") or "").split())
    body = (request.form.get("content_body") or "").strip()
    duration_raw = (request.form.get("duration_min") or "0").strip()
    errors = []
    if not title or len(title) > 150:
        errors.append("Judul materi belum diisi atau terlalu panjang. Masukkan judul maksimal 150 karakter.")
    if len(body) > 50_000:
        errors.append("Isi materi maksimal 50.000 karakter.")
    if not duration_raw.isdigit() or len(duration_raw) > 5 or int(duration_raw) > 10_000:
        errors.append("Durasi harus angka antara 0 dan 10.000 menit.")
    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    try:
        image_url = _cms_image_url(request.files.get("image"))
    except UploadError as exc:
        flash(str(exc), "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    db = get_db()
    try:
        order_no = db.execute(
            "SELECT COALESCE(MAX(order_no), 0) + 1 FROM lessons WHERE course_id = ?", (course_id,)
        ).fetchone()[0]
        db.execute(
            "INSERT INTO lessons (course_id, order_no, title, content_type, content_body, duration_min, image_url) "
            "VALUES (?, ?, ?, 'text', ?, ?, ?)",
            (course_id, order_no, title, body, int(duration_raw), image_url),
        )
        _mark_course_draft(db, course_id)
        log_activity("elearning", "creator_lesson_create", f"Materi baru di kelas #{course_id}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal membuat materi untuk kelas id=%s", course_id)
        flash(MSG_SAVE_FAILED, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    flash("Materi ditambahkan.", "success")
    return redirect(url_for("elearning.creator_edit_course", course_id=course_id))


@bp.route("/kreator/kelas/<int:course_id>/materi/<int:lesson_id>/sunting", methods=["POST"])
@editor_required("elearning")
def creator_edit_lesson(course_id, lesson_id):
    _creator_course_or_404(course_id)
    db = get_db()
    lesson = db.execute(
        "SELECT * FROM lessons WHERE id = ? AND course_id = ?", (lesson_id, course_id)
    ).fetchone()
    if lesson is None:
        abort(404)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    title = " ".join((request.form.get("title") or "").split())
    body = (request.form.get("content_body") or "").strip()
    duration_raw = (request.form.get("duration_min") or "0").strip()
    if (not title or len(title) > 150 or len(body) > 50_000 or not duration_raw.isdigit()
            or len(duration_raw) > 5 or int(duration_raw) > 10_000):
        flash("Periksa judul, isi, dan durasi materi.", "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    image_url = None if request.form.get("remove_image") else lesson["image_url"]
    try:
        uploaded = _cms_image_url(request.files.get("image"))
        if uploaded:
            image_url = uploaded
    except UploadError as exc:
        flash(str(exc), "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    try:
        db.execute(
            "UPDATE lessons SET title = ?, content_body = ?, duration_min = ?, image_url = ? "
            "WHERE id = ? AND course_id = ?",
            (title, body, int(duration_raw), image_url, lesson_id, course_id),
        )
        _mark_course_draft(db, course_id)
        log_activity("elearning", "creator_lesson_edit", f"Mengubah materi #{lesson_id}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan materi id=%s", lesson_id)
        flash(MSG_SAVE_FAILED, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    flash("Materi diperbarui.", "success")
    return redirect(url_for("elearning.creator_edit_course", course_id=course_id))


@bp.route("/kreator/kelas/<int:course_id>/materi/<int:lesson_id>/geser/<direction>", methods=["POST"])
@editor_required("elearning")
def creator_move_lesson(course_id, lesson_id, direction):
    _creator_course_or_404(course_id)
    if direction not in ("up", "down"):
        abort(404)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("elearning.creator_edit_course", course_id=course_id))
    db = get_db()
    ordered = db.execute(
        "SELECT id, order_no FROM lessons WHERE course_id = ? ORDER BY order_no, id", (course_id,)
    ).fetchall()
    positions = [index for index, row in enumerate(ordered) if row["id"] == lesson_id]
    if not positions:
        abort(404)
    current = positions[0]
    target = current - 1 if direction == "up" else current + 1
    if 0 <= target < len(ordered):
        try:
            first, second = ordered[current], ordered[target]
            temporary = max(row["order_no"] for row in ordered) + 1
            db.execute("UPDATE lessons SET order_no = ? WHERE id = ?", (temporary, first["id"]))
            db.execute("UPDATE lessons SET order_no = ? WHERE id = ?", (first["order_no"], second["id"]))
            db.execute("UPDATE lessons SET order_no = ? WHERE id = ?", (second["order_no"], first["id"]))
            _mark_course_draft(db, course_id)
            log_activity("elearning", "creator_lesson_reorder",
                         f"Mengurutkan materi #{lesson_id} di kelas #{course_id}", commit=False)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Gagal mengurutkan materi kelas id=%s", course_id)
            flash(MSG_SAVE_FAILED, "error")
    return redirect(url_for("elearning.creator_edit_course", course_id=course_id))


@bp.route("/admin/persetujuan")
@admin_required
def admin_course_reviews():
    db = get_db()
    rows = db.execute(
        "SELECT c.id, c.title, c.description, c.level, c.thumbnail_url, c.created_at, cat.name AS category_name, "
        "u.full_name AS creator_name, "
        "(SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS lesson_count, "
        "(SELECT p.price FROM products p WHERE p.course_id = c.id AND p.product_type = 'course' "
        "AND p.creator_id IS c.creator_id ORDER BY p.id LIMIT 1) AS price "
        "FROM courses c LEFT JOIN users u ON u.id = c.creator_id "
        "LEFT JOIN categories cat ON cat.id = c.category_id "
        "WHERE c.publication_status = 'pending' ORDER BY c.id ASC"
    ).fetchall()
    course_ids = [row["id"] for row in rows]
    lessons_by_course = {course_id: [] for course_id in course_ids}
    if course_ids:
        marks = ",".join("?" for _ in course_ids)
        lessons = db.execute(
            f"SELECT course_id, order_no, title, content_body, image_url FROM lessons "
            f"WHERE course_id IN ({marks}) ORDER BY course_id, order_no, id",
            course_ids,
        ).fetchall()
        for lesson in lessons:
            lessons_by_course[lesson["course_id"]].append(lesson)
    review_courses = []
    for row in rows:
        course = dict(row)
        course["lessons"] = lessons_by_course[course["id"]]
        review_courses.append(course)
    return render_template(
        "elearning/admin_reviews.html", page_title="Persetujuan Kelas", courses=review_courses,
        format_rupiah=format_rupiah,
    )


@bp.route("/admin/persetujuan/<int:course_id>", methods=["POST"])
@admin_required
def admin_review_course(course_id):
    db = get_db()
    course = db.execute(
        "SELECT id, title, creator_id, publication_status FROM courses WHERE id = ?", (course_id,)
    ).fetchone()
    if course is None:
        abort(404)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("elearning.admin_course_reviews"))
    action = request.form.get("action")
    reason = " ".join((request.form.get("rejection_reason") or "").split())[:500]
    if course["publication_status"] != "pending" or action not in ("approve", "reject"):
        abort(400)
    if action == "reject" and not reason:
        flash("Alasan penolakan belum diisi. Tulis alasan agar kreator bisa memperbaiki kelas.", "error")
        return redirect(url_for("elearning.admin_course_reviews"))
    if action == "approve" and not get_lessons(course_id):
        flash("Kelas harus memiliki minimal satu materi sebelum disetujui.", "error")
        return redirect(url_for("elearning.admin_course_reviews"))
    try:
        if action == "approve":
            db.execute(
                "UPDATE courses SET publication_status = 'approved', is_published = 1, rejection_reason = NULL "
                "WHERE id = ?",
                (course_id,),
            )
            db.execute(
                "UPDATE products SET publication_status = 'approved', "
                "is_active = CASE WHEN price > 0 THEN 1 ELSE 0 END WHERE course_id = ?",
                (course_id,),
            )
            message = "Kelas disetujui dan dipublikasikan."
        else:
            db.execute(
                "UPDATE courses SET publication_status = 'rejected', is_published = 0, rejection_reason = ? "
                "WHERE id = ?",
                (reason, course_id),
            )
            db.execute(
                "UPDATE products SET publication_status = 'draft', is_active = 0 WHERE course_id = ?",
                (course_id,),
            )
            message = "Kelas ditolak. Kreator dapat memperbaiki lalu mengajukan ulang."
        log_activity("elearning", "admin_course_" + action, f"Kelas #{course_id}: {reason or 'disetujui'}",
                     commit=False)
        if course["creator_id"] is not None:
            notify(
                course["creator_id"], "Status pengajuan kelas diperbarui",
                f"{course['title']}: {message}" + (f" Alasan: {reason}" if reason else ""),
                link=url_for("elearning.creator_courses"), module="elearning", commit=False,
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal meninjau kelas id=%s", course_id)
        flash(MSG_SAVE_FAILED, "error")
        return redirect(url_for("elearning.admin_course_reviews"))
    flash(message, "success")
    return redirect(url_for("elearning.admin_course_reviews"))
