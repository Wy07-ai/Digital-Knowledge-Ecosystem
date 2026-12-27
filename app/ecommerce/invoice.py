"""Faktur PDF sederhana tanpa pustaka luar. Teks memakai WinAnsi."""


def rupiah(value):
    return f"Rp {int(value):,}".replace(",", ".")


def _wrap(text, width=72):
    text = " ".join(str(text or "-").split()) or "-"
    lines = []
    while len(text) > width:
        cut = text.rfind(" ", 0, width)
        if cut < 1:
            cut = width
        lines.append(text[:cut])
        text = text[cut:].strip()
    lines.append(text)
    return lines


def _escape(text):
    raw = str(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return raw.encode("latin-1", "replace").decode("latin-1")


def invoice_lines(order, items, payment_label, status_label):
    lines = [
        "FAKTUR DKE",
        f"Kode: {order['order_code']}",
        f"Status: {status_label}",
        f"Tanggal: {order['created_at']}",
        f"Penerima: {order['recipient_name'] or '-'}",
        f"Pembayaran: {payment_label or '-'}",
        "Alamat:",
    ]
    lines.extend(_wrap(order["address"] or "-"))
    lines.append("")
    lines.append("Item")
    for item in items:
        lines.extend(_wrap(f"{item['name']} x {item['qty']}"))
        lines.append(
            f"  {rupiah(item['unit_price'])} x {item['qty']} = {rupiah(item['qty'] * item['unit_price'])}"
        )
    lines.append("")
    lines.append(f"Total: {rupiah(order['total'])}")
    return lines


def build_invoice_pdf(lines):
    pages = [lines[i:i + 40] for i in range(0, max(len(lines), 1), 40)]
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    font_id = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    content_ids = []
    for page in pages:
        commands = ["BT", "/F1 11 Tf", "50 780 Td"]
        for index, line in enumerate(page):
            if index:
                commands.append("0 -16 Td")
            commands.append(f"({_escape(line)}) Tj")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1", "replace")
        content_ids.append(add(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"))
        page_ids.append(None)
    pages_id = add("<< /Type /Pages /Count 0 /Kids [] >>")
    for index, content_id in enumerate(content_ids):
        page_ids[index] = add(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        )
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>"
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        if isinstance(body, str):
            body = body.encode("latin-1", "replace")
        out.extend(f"{number} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)
