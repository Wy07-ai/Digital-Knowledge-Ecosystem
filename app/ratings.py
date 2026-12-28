"""Penilaian bintang untuk tutorial dan artikel. Satu pengguna, satu nilai per konten."""
import re

STARS = (1, 2, 3, 4, 5)
COMMENT_MAX = 280
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_comment(value):
    text = _CONTROL.sub("", str(value or "").replace("\r\n", "\n").replace("\r", "\n"))
    return re.sub(r"\s+", " ", text).strip()


def parse_stars(value):
    try:
        stars = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return stars if stars in STARS else None


def validate_rating(stars, comment):
    stars = parse_stars(stars)
    comment = clean_comment(comment)
    if stars is None:
        return None, comment, "Pilih bintang dari 1 sampai 5."
    if len(comment) > COMMENT_MAX:
        return stars, comment, f"Komentar terlalu panjang. Maksimal {COMMENT_MAX} karakter."
    return stars, comment, None


def format_rating(avg, count):
    if not count or avg is None:
        return "Belum dinilai"
    shown = f"{float(avg):.1f}".replace(".", ",")
    noun = "penilaian" if count > 1 else "penilaian"
    return f"{shown} / 5 ({count} {noun})"


def rating_select(target_type, id_column):
    return (
        f"(SELECT ROUND(AVG(stars), 1) FROM content_ratings r "
        f"WHERE r.target_type = '{target_type}' AND r.target_id = {id_column}) AS rating_avg, "
        f"(SELECT COUNT(*) FROM content_ratings r "
        f"WHERE r.target_type = '{target_type}' AND r.target_id = {id_column}) AS rating_count"
    )


def apply_rating(item):
    count = int(item.get("rating_count") or 0)
    avg = item.get("rating_avg")
    item["rating_count"] = count
    item["rating_avg"] = float(avg) if avg is not None and count else None
    item["rating_label"] = format_rating(item["rating_avg"], count)
    return item


def user_rating(db, user_id, target_type, target_id):
    if user_id is None:
        return None
    row = db.execute(
        "SELECT stars, comment FROM content_ratings WHERE user_id = ? AND target_type = ? AND target_id = ?",
        (user_id, target_type, target_id),
    ).fetchone()
    return dict(row) if row else None


def save_rating(db, user_id, target_type, target_id, stars, comment, now):
    db.execute(
        "INSERT INTO content_ratings (user_id, target_type, target_id, stars, comment, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (user_id, target_type, target_id) DO UPDATE SET "
        "stars = excluded.stars, comment = excluded.comment, updated_at = excluded.updated_at",
        (user_id, target_type, target_id, stars, comment or None, now, now),
    )
