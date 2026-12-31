"""Shared pagination data for public module list pages."""
from flask import url_for


def build_pager(total, raw_page, per_page, endpoint, **filters):
    try:
        page = max(1, int(raw_page))
    except (TypeError, ValueError):
        page = 1

    pages = max(1, -(-total // per_page))
    page = min(page, pages)
    info = {
        "page": page,
        "pages": pages,
        "total": total,
        "per_page": per_page,
        "offset": (page - 1) * per_page,
        "first": (page - 1) * per_page + 1 if total else 0,
        "last": min(page * per_page, total),
    }

    shown = sorted({1, pages, page - 1, page, page + 1} & set(range(1, pages + 1)))
    numbers, previous = [], 0
    for number in shown:
        if number - previous > 1:
            numbers.append(None)
        numbers.append(number)
        previous = number

    fixed = {key: value for key, value in filters.items() if value not in (None, "")}
    return {
        **info,
        "numbers": numbers,
        "url": lambda number: url_for(
            endpoint, **fixed, halaman=number if number > 1 else None
        ),
    }
