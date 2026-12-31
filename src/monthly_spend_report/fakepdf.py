"""Write a plain PDF with given words at given positions: no pictures, links or metadata."""

from __future__ import annotations

from monthly_spend_report.parsers.pdf import Page

FIRST_SPARE_CODE = 128
# A made-up font name: readers replace the measurements below for the fonts they know.
FONT = "MonthlySpendReportMono"
GLYPH = 0.6  # every Courier character is this wide, as a share of the font size


def write_pdf(pages: list[Page]) -> bytes:
    codes: dict[str, int] = {}  # characters outside ASCII, such as the rupee sign

    def encode(text: str) -> str:
        out = ""
        for ch in text:
            if not " " <= ch <= "~":
                if ch not in codes and FIRST_SPARE_CODE + len(codes) > 255:
                    ch = "?"
                else:
                    ch = chr(codes.setdefault(ch, FIRST_SPARE_CODE + len(codes)))
            out += f"{ord(ch):02x}"
        return out

    streams = []
    for page in pages:
        parts = []
        for w in page.words:
            size = max(w.bottom - w.top, 1.0)
            stretch = 100 * max(w.x1 - w.x0, 0.1) / (GLYPH * size * len(w.text))
            y = page.height - w.bottom
            parts.append(
                f"BT /F1 {size:.2f} Tf {stretch:.3f} Tz {w.x0:.2f} {y:.2f} Td "
                f"<{encode(w.text)}> Tj ET"
            )
        streams.append("\n".join(parts))

    kids = " ".join(f"{5 + 2 * n} 0 R" for n in range(len(pages)))
    names = " ".join(f"/uni{ord(ch):04X}" for ch in codes)
    differences = f"/Differences [{FIRST_SPARE_CODE} {names}]" if codes else ""
    widths = " ".join(["600"] * 224)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        f"<< /Type /Font /Subtype /TrueType /BaseFont /{FONT} /FirstChar 32 /LastChar 255 "
        f"/Widths [{widths}] /FontDescriptor 4 0 R "
        f"/Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding {differences} >> >>",
        f"<< /Type /FontDescriptor /FontName /{FONT} /Flags 33 /FontBBox [0 0 600 1000] "
        "/ItalicAngle 0 /Ascent 800 /Descent 0 /CapHeight 600 /StemV 80 >>",
    ]
    for n, (page, stream) in enumerate(zip(pages, streams, strict=True)):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page.width:.2f} {page.height:.2f}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {6 + 2 * n} 0 R >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")

    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("ascii")
    table = "".join(f"{at:010d} 00000 n \n" for at in offsets)
    size = len(objects) + 1
    return out + (
        f"xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n"
    ).encode("ascii")
