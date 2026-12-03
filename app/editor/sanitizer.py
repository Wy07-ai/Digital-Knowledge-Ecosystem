"""Sanitasi HTML untuk Editor Konten (daftar putih / allowlist, hanya pustaka standar Python).

Prinsip:
  * HTML masukan TIDAK PERNAH diteruskan. Masukan diurai menjadi pohon sederhana, lalu HTML keluaran
    DIBANGUN ULANG dari nol hanya dari tag, atribut, dan nilai yang ada di daftar putih di bawah.
  * Apa pun yang tidak dikenal dibuang: tag tak dikenal dilepas (teksnya dipertahankan), tag berbahaya
    (script, style, iframe, object, svg, form, dst.) dibuang beserta isinya, atribut `on*`, `style`
    (selain perataan teks), `srcdoc`, dan sejenisnya tidak pernah lolos, komentar dan CDATA dibuang.
  * Format dibawa lewat KELAS yang diizinkan (ce-font-*, ce-size-*, ce-align-*), bukan atribut `style`,
    sehingga CSP `style-src` tidak perlu dilonggarkan dan nilainya tidak bisa disisipi CSS bebas.
  * Tautan hanya http, https, mailto, tel, jalur relatif (/...), dan jangkar (#...). `javascript:`,
    `data:`, `vbscript:` (termasuk yang disamarkan dengan spasi/karakter kontrol/entitas) ditolak.
  * Gambar hanya boleh dari penyimpanan berkas milik sendiri (/konten/media/<32 hex>.<png|jpg|gif|webp>),
    dan bila `image_ok` diberikan, harus ada di tabel media_files. Gambar luar/data: dibuang.
  * Hasilnya idempoten: sanitize(sanitize(x)) == sanitize(x). Karena itu tampilan membersihkan ulang
    isi dari database (lapis kedua) sebelum dirender.

Fungsi publik: sanitize_html(), render_safe() (untuk template, tanpa |safe), to_text(), ContentTooLarge.
"""
import re
from html import escape
from html.parser import HTMLParser

from markupsafe import Markup

MEDIA_URL_PREFIX = "/konten/media/"
MEDIA_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:png|jpg|gif|webp)$")

MAX_INPUT_CHARS = 600_000   # batas masukan mentah (sebelum disanitasi)
MAX_DEPTH = 12              # kedalaman bersarang; yang lebih dalam dilepas (diratakan)
MAX_ALT_CHARS = 200
MAX_HREF_CHARS = 2000

# Pilihan format yang ditawarkan editor (kunci -> label). Satu-satunya sumber untuk JS, template, dan sanitizer.
FONT_CHOICES = (("inter", "Inter"), ("sans", "Sans-serif sistem"), ("serif", "Serif"), ("mono", "Monospace"))
SIZE_CHOICES = (("sm", "Kecil"), ("md", "Normal"), ("lg", "Besar"), ("xl", "Sangat besar"), ("xxl", "Judul besar"))
ALIGN_CHOICES = ("left", "center", "right", "justify")

FONT_CLASSES = {f"ce-font-{k}" for k, _ in FONT_CHOICES}
SIZE_CLASSES = {f"ce-size-{k}" for k, _ in SIZE_CHOICES if k != "md"}  # "Normal" = tanpa kelas
ALIGN_CLASSES = {f"ce-align-{k}" for k in ALIGN_CHOICES}

# Tag yang dibuang BESERTA isinya (bukan hanya dilepas).
DROP_WITH_CONTENT = frozenset({
    "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet", "svg", "math", "noscript",
    "template", "textarea", "title", "head", "select", "option", "audio", "video", "canvas", "xmp", "plaintext",
    "noembed", "noframes", "button", "datalist", "dialog", "link", "meta", "base", "form",
})

# Pemetaan tag masukan -> tag keluaran yang diizinkan.
TAG_MAP = {
    "b": "strong", "strong": "strong", "i": "em", "em": "em", "u": "u", "s": "s", "strike": "s", "del": "s",
    "code": "code", "a": "a", "span": "span", "br": "br", "img": "img",
    "p": "p", "div": "p", "h1": "h2", "h2": "h2", "h3": "h3", "h4": "h4", "h5": "h4", "h6": "h4",
    "ul": "ul", "ol": "ol", "li": "li", "blockquote": "blockquote",
}
INLINE = frozenset({"strong", "em", "u", "s", "code", "a", "span"})
TEXTBLOCK = frozenset({"p", "h2", "h3", "h4"})
VOID = frozenset({"br", "img"})
LISTS = frozenset({"ul", "ol"})
FLOW_CONTAINERS = frozenset({"li", "blockquote"})   # boleh berisi blok dan teks langsung

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
_URL_JUNK_RE = re.compile(r"[\x00-\x20\x7f-\x9f\u200b-\u200f\u2028\u2029\ufeff]")
_SAFE_SCHEMES = ("http:", "https:", "mailto:", "tel:")
_TEXT_ALIGN_RE = re.compile(r"(?:^|;)\s*text-align\s*:\s*(left|center|right|justify)\s*(?:!important)?\s*(?:;|$)", re.I)


class ContentTooLarge(ValueError):
    """Masukan melebihi batas ukuran."""


class _Node:
    __slots__ = ("tag", "src", "attrs", "children")

    def __init__(self, tag, src=None, attrs=None):
        self.tag = tag          # tag keluaran, atau None bila "transparan" (hanya anak yang dikeluarkan)
        self.src = src or tag   # nama tag masukan, untuk mencocokkan tag penutup
        self.attrs = attrs or {}
        self.children = []


# --------------------------------------------------------------------------
# Pemeriksa nilai atribut
# --------------------------------------------------------------------------
def clean_url(value):
    """URL tautan yang aman, atau None. Hasilnya tidak berisi spasi/karakter kontrol."""
    value = _URL_JUNK_RE.sub("", value or "")
    if not value or len(value) > MAX_HREF_CHARS:
        return None
    low = value.lower()
    if low.startswith(_SAFE_SCHEMES):
        return value
    if value.startswith("#"):
        return value
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return None


def _align_class(attrs):
    """Kelas perataan dari style (text-align), class (ce-align-*) atau align (lama); None bila tak ada.

    Urutannya meniru peramban: style inline mengalahkan class, class mengalahkan atribut align lama."""
    match = _TEXT_ALIGN_RE.search(attrs.get("style") or "")
    if match:
        return f"ce-align-{match.group(1).lower()}"
    for cls in (attrs.get("class") or "").split():
        if cls in ALIGN_CLASSES:
            return cls
    legacy = (attrs.get("align") or "").strip().lower()
    if legacy in ALIGN_CHOICES:
        return f"ce-align-{legacy}"
    return None


def _span_classes(attrs):
    """Kelas font dan ukuran yang diizinkan (maksimal satu tiap jenis; yang terakhir menang)."""
    font = size = None
    for cls in (attrs.get("class") or "").split():
        if cls in FONT_CLASSES:
            font = cls
        elif cls in SIZE_CLASSES:
            size = cls
    return [c for c in (font, size) if c]


def _image_src(value, image_ok):
    value = _URL_JUNK_RE.sub("", value or "")
    if not value.startswith(MEDIA_URL_PREFIX):
        return None
    name = value[len(MEDIA_URL_PREFIX):]
    if not MEDIA_NAME_RE.match(name):
        return None
    if image_ok is not None and not image_ok(name):
        return None
    return value


# --------------------------------------------------------------------------
# Pengurai -> pohon
# --------------------------------------------------------------------------
class _TreeBuilder(HTMLParser):
    def __init__(self, image_ok=None):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root")
        self.stack = [self.root]
        self.image_ok = image_ok
        self.drop = None        # nama tag yang sedang dibuang beserta isinya
        self.drop_depth = 0

    # -- utilitas tumpukan --
    @property
    def top(self):
        return self.stack[-1]

    def _is_flow_container(self, node):
        return node.tag in ("root", "li", "blockquote")

    def _close_to_flow(self):
        """Tutup elemen inline dan blok teks yang terbuka sampai wadah alur terdekat (root/li/blockquote/ul/ol)."""
        while len(self.stack) > 1 and (self.top.tag is None or self.top.tag in INLINE or self.top.tag in TEXTBLOCK):
            self.stack.pop()

    def _add(self, node):
        self.top.children.append(node)

    def _push(self, node):
        self._add(node)
        self.stack.append(node)

    def _ensure_li_parent(self):
        """Isi ul/ol hanya boleh li: bila anak lain datang, buat li implisit."""
        if self.top.tag in LISTS:
            li = _Node("li")
            self._push(li)

    # -- penanganan tag --
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.drop:
            if tag == self.drop:
                self.drop_depth += 1
            return
        if tag in DROP_WITH_CONTENT:
            if tag not in VOID:
                self.drop, self.drop_depth = tag, 1
            return
        out = TAG_MAP.get(tag)
        if out is None:
            return  # tag tak dikenal: dilepas, teksnya tetap
        attr = {k.lower(): (v or "") for k, v in attrs if k}
        deep = len(self.stack) > MAX_DEPTH

        if out == "br":
            self._ensure_li_parent()
            self._add(_Node("br"))
            return
        if out == "img":
            src = _image_src(attr.get("src"), self.image_ok)
            if src:
                self._ensure_li_parent()
                self._add(_Node("img", attrs={"src": src, "alt": _CONTROL_RE.sub("", attr.get("alt", ""))[:MAX_ALT_CHARS]}))
            return

        if out in INLINE:
            self._ensure_li_parent()
            if deep:
                self._push(_Node(None, src=tag))
            elif out == "a":
                href = clean_url(attr.get("href"))
                self._push(_Node("a", src=tag, attrs={"href": href}) if href else _Node(None, src=tag))
            elif out == "span":
                classes = _span_classes(attr)
                self._push(_Node("span", src=tag, attrs={"class": " ".join(classes)}) if classes else _Node(None, src=tag))
            else:
                self._push(_Node(out, src=tag))
            return

        # Elemen blok: tutup dulu inline dan blok teks yang masih terbuka.
        self._close_to_flow()
        if deep:
            self._push(_Node(None, src=tag))
            return
        if out == "li":
            if self.top.tag == "li":
                self.stack.pop()
            if self.top.tag not in LISTS:
                self._push(_Node("ul", src="ul"))
        elif out in LISTS or out in TEXTBLOCK or out == "blockquote":
            self._ensure_li_parent()
        align = _align_class(attr)
        self._push(_Node(out, src=tag, attrs={"class": align} if align else {}))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID and not self.drop:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.drop:
            if tag == self.drop:
                self.drop_depth -= 1
                if self.drop_depth <= 0:
                    self.drop, self.drop_depth = None, 0
            return
        if tag not in TAG_MAP or TAG_MAP[tag] in VOID:
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].src == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        if self.drop:
            return
        data = _CONTROL_RE.sub("", data)
        if not data:
            return
        if self.top.tag in LISTS:
            if not data.strip():
                return
            self._ensure_li_parent()
        self._add(data)

    # Komentar, doctype, instruksi pemrosesan, dan deklarasi tidak pernah dikeluarkan.
    def handle_comment(self, data):
        pass

    def handle_decl(self, decl):
        pass

    def handle_pi(self, data):
        pass

    def unknown_decl(self, data):
        pass


# --------------------------------------------------------------------------
# Pohon -> HTML
# --------------------------------------------------------------------------
def _has_content(node):
    """True bila node berisi teks tak kosong atau gambar (br saja tidak dihitung)."""
    if isinstance(node, str):
        return bool(node.strip())
    if node.tag == "img":
        return True
    return any(_has_content(child) for child in node.children)


def _wrap_loose_inline(children):
    """Teks/inline yang berdiri sendiri di akar dibungkus <p>; spasi kosong antarblok dibuang."""
    out, run = [], []

    def flush():
        nonlocal run
        if run and any(_has_content(item) for item in run):
            para = _Node("p")
            para.children = run
            out.append(para)
        run = []

    for child in children:
        is_block = not isinstance(child, str) and (
            child.tag in TEXTBLOCK or child.tag in LISTS or child.tag == "blockquote" or child.tag == "li"
            or (child.tag is None and any(not isinstance(c, str) and (c.tag in TEXTBLOCK or c.tag in LISTS or c.tag == "blockquote") for c in child.children)))
        if is_block:
            flush()
            out.append(child)
        else:
            run.append(child)
    flush()
    return out


def _render(node, parts, root_like=False):
    if isinstance(node, str):
        parts.append(escape(node, quote=False))
        return
    tag = node.tag
    children = node.children
    if root_like or tag in ("blockquote",):
        # Wadah alur: inline langsung di dalam blockquote tetap boleh, tetapi di akar harus dibungkus <p>.
        if root_like:
            children = _wrap_loose_inline(children)
    if tag is None or tag == "root":
        for child in children:
            _render(child, parts, root_like=False)
        return
    if tag == "br":
        parts.append("<br>")
        return
    if tag == "img":
        parts.append(f'<img src="{escape(node.attrs["src"], quote=True)}" alt="{escape(node.attrs["alt"], quote=True)}" '
                     'loading="lazy" decoding="async">')
        return
    # Buang elemen kosong (paragraf kosong, daftar kosong, format tanpa isi).
    if tag in INLINE | TEXTBLOCK | LISTS | {"li", "blockquote"} and not _has_content(node):
        return
    attrs = ""
    if tag == "a":
        href = node.attrs["href"]
        attrs = f' href="{escape(href, quote=True)}"'
        if href.lower().startswith(("http:", "https:")):
            attrs += ' target="_blank" rel="noopener noreferrer nofollow"'
        else:
            attrs += ' rel="noopener noreferrer nofollow"'
    elif node.attrs.get("class"):
        attrs = f' class="{escape(node.attrs["class"], quote=True)}"'
    parts.append(f"<{tag}{attrs}>")
    if tag == "blockquote" or tag == "li":
        children = _wrap_loose_inline(children) if any(
            not isinstance(c, str) and (c.tag in TEXTBLOCK or c.tag in LISTS or c.tag == "blockquote") for c in children
        ) else children
    for child in children:
        _render(child, parts)
    parts.append(f"</{tag}>")


def _parse(html, image_ok=None):
    html = html if isinstance(html, str) else ("" if html is None else str(html))
    if len(html) > MAX_INPUT_CHARS:
        raise ContentTooLarge("Isi terlalu panjang.")
    builder = _TreeBuilder(image_ok)
    builder.feed(html)
    builder.close()
    return builder.root


def sanitize_html(html, image_ok=None):
    """HTML mentah -> HTML aman (string). `image_ok(nama_berkas) -> bool` memeriksa gambar ada di media_files."""
    root = _parse(html, image_ok)
    parts = []
    _render(root, parts, root_like=True)
    return "".join(parts)


def render_safe(html):
    """Untuk template: bersihkan ulang isi dari database lalu tandai aman. Dipakai sebagai {{ content_html(x) }}
    sehingga template tidak perlu |safe (lapis kedua; sumber utamanya tetap sanitize_html saat menyimpan)."""
    try:
        return Markup(sanitize_html(html))
    except ContentTooLarge:
        return Markup("")


def to_text(html, limit=None):
    """Teks polos dari HTML (untuk kutipan/ringkasan). Tidak pernah mengembalikan tag."""
    root = _parse(sanitize_html(html))
    chunks = []

    def walk(node):
        if isinstance(node, str):
            chunks.append(node)
            return
        if node.tag in TEXTBLOCK or node.tag in ("li", "blockquote", "br"):
            chunks.append(" ")
        for child in node.children:
            walk(child)
        if node.tag in TEXTBLOCK or node.tag in ("li", "blockquote"):
            chunks.append(" ")

    walk(root)
    text = " ".join("".join(chunks).split())
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text
