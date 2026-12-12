"""Aturan penilaian kuis. Fungsi murni: tanpa database dan tanpa Flask.

Soal = {"id", "qtype", "points", "data"}. Setiap soal menghasilkan pecahan 0..1 (Fraction, jadi
tidak ada galat pembulatan float), lalu poin = pecahan x bobot. Jawaban kosong selalu bernilai 0.

  single          benar = 1, selain itu 0
  multiple        all_or_nothing : pilihan harus persis sama dengan kunci
                  partial_penalty: (benar dipilih - salah dipilih) / jumlah kunci, minimal 0
                  partial_strict : benar dipilih / jumlah kunci, 0 bila ada pilihan salah
  order, match    per_item       : butir di posisi/pasangan benar / jumlah butir
                  all_or_nothing : semua harus benar
  short           salah satu kunci cocok = 1, selain itu 0
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from fractions import Fraction

TYPES = ("single", "multiple", "order", "match", "short")
RULES = {
    "multiple": ("partial_penalty", "partial_strict", "all_or_nothing"),
    "order": ("per_item", "all_or_nothing"),
    "match": ("per_item", "all_or_nothing"),
}
_NUMBER_RE = re.compile(r"[+-]?(\d{1,15}([.,]\d{1,10})?)")


def parse_number(text):
    """Angka desimal dengan koma atau titik (tanpa pemisah ribuan), atau None."""
    text = str(text).strip()
    if not _NUMBER_RE.fullmatch(text):
        return None
    try:
        return Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None


def normalize_text(value, case_sensitive=False, ignore_punct=False):
    value = unicodedata.normalize("NFKC", str(value))
    if ignore_punct:
        value = "".join(" " if unicodedata.category(c).startswith("P") else c for c in value)
    value = " ".join(value.split())
    return value if case_sensitive else value.casefold()


def clean_response(question, raw):
    """Jawaban mentah -> bentuk baku, atau None bila kosong/tidak sah. Id yang tidak dikenal dibuang."""
    qtype, data = question["qtype"], question["data"]
    if qtype in ("single", "multiple"):
        allowed = [o["id"] for o in data["options"]]
        if qtype == "single":
            value = raw.strip().lower() if isinstance(raw, str) else ""
            return value if value in allowed else None
        picked = set(x for x in raw if isinstance(x, str)) if isinstance(raw, (list, tuple)) else set()
        return [i for i in allowed if i in picked] or None
    if qtype == "short":
        value = raw.strip()[:500] if isinstance(raw, str) else ""
        return value or None
    if not isinstance(raw, dict):
        return None
    if qtype == "order":
        size = len(data["items"])
        out = {}
        for item in data["items"]:
            pos = str(raw.get(item["id"], ""))
            if pos.isascii() and pos.isdigit() and 1 <= int(pos) <= size:
                out[item["id"]] = int(pos)
        return out or None
    rights = {p["rid"] for p in data["pairs"]}
    out = {p["id"]: raw[p["id"]] for p in data["pairs"]
           if isinstance(raw.get(p["id"]), str) and raw[p["id"]] in rights}
    return out or None


def _fraction(question, response):
    qtype, data = question["qtype"], question["data"]
    if response is None:
        return Fraction(0)
    if qtype in ("single", "multiple"):
        key = {o["id"] for o in data["options"] if o["correct"]}
        chosen = {response} if qtype == "single" else set(response)
        if chosen == key:
            return Fraction(1)
        rule = data.get("rule")
        if qtype == "single" or rule == "all_or_nothing" or not key:
            return Fraction(0)
        right, wrong = len(chosen & key), len(chosen - key)
        if rule == "partial_strict":
            return Fraction(0) if wrong else Fraction(right, len(key))
        return Fraction(max(0, right - wrong), len(key))
    if qtype == "short":
        if data.get("mode") == "number":
            given = parse_number(response)
            tolerance = parse_number(data.get("tolerance") or "0") or Decimal(0)
            return Fraction(int(given is not None and any(
                abs(given - parse_number(a)) <= tolerance for a in data["answers"])))
        opts = (data.get("case_sensitive", False), data.get("ignore_punct", False))
        given = normalize_text(response, *opts)
        return Fraction(int(bool(given) and any(given == normalize_text(a, *opts) for a in data["answers"])))
    if qtype == "order":
        # Dua butir dengan nomor urut yang sama dianggap salah keduanya.
        used = list(response.values())
        right = sum(1 for pos, item in enumerate(data["items"], 1)
                    if response.get(item["id"]) == pos and used.count(pos) == 1)
        total = len(data["items"])
    else:
        # Satu pasangan kanan yang dipakai berulang tidak dihitung sama sekali.
        used = list(response.values())
        right = sum(1 for p in data["pairs"]
                    if response.get(p["id"]) == p["rid"] and used.count(p["rid"]) == 1)
        total = len(data["pairs"])
    if data.get("rule") == "all_or_nothing":
        return Fraction(int(right == total))
    return Fraction(right, total) if total else Fraction(0)


def score_question(question, raw):
    response = clean_response(question, raw)
    fraction = _fraction(question, response)
    status = "correct" if fraction == 1 else "partial" if fraction > 0 else "wrong"
    return {"question_id": question["id"], "response": response, "fraction": fraction,
            "earned": fraction * question["points"], "points": question["points"], "status": status}


def score_quiz(questions, responses, pass_score):
    """Nilai akhir = floor(100 x poin diperoleh / poin maksimal). Kuis tanpa poin tidak pernah lulus."""
    responses = {str(k): v for k, v in (responses or {}).items()}
    results = [score_question(q, responses.get(str(q["id"]))) for q in questions]
    earned = sum((r["earned"] for r in results), Fraction(0))
    maximum = sum(r["points"] for r in results)
    return {"results": results, "earned": earned, "max": maximum,
            "score": int(earned * 100 // maximum) if maximum else 0,
            "passed": maximum > 0 and earned * 100 >= pass_score * maximum,
            "correct": sum(r["status"] == "correct" for r in results), "total": len(results)}
