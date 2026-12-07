"""Build LifeRoute AI's repository-backed technical guide PDF using only stdlib."""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(__file__).with_name("how-it-works.md")
OUTPUT = ROOT / "LifeRoute_AI_How_It_Works.pdf"
PAGE_W, PAGE_H = 595.0, 842.0
LEFT, RIGHT, TOP, BOTTOM = 54.0, 54.0, 64.0, 55.0


def pdf_text(value: str) -> bytes:
    value = (value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
             .replace("\u2011", "-").replace("\u2013", "-").replace("\u2014", "-")
             .replace("\u2192", "->").replace("\u2019", "'").replace("\u2018", "'")
             .replace("\u201c", '"').replace("\u201d", '"').replace("\u2022", "*"))
    return value.encode("cp1252", errors="replace")


def estimate_chars(size: float, width: float = PAGE_W - LEFT - RIGHT) -> int:
    return max(30, int(width / (size * 0.51)))


def wrap(text: str, limit: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        while len(word) > limit:
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:limit])
            word = word[limit:]
        candidate = f"{current} {word}".strip()
        if len(candidate) > limit and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


class GuidePDF:
    def __init__(self) -> None:
        self.pages: list[bytearray] = []
        self.page = bytearray()
        self.y = PAGE_H - TOP
        self.is_cover = True
        self.new_page(cover=True)

    def raw(self, value: str) -> None:
        self.page.extend(value.encode("ascii"))

    def color(self, r: float, g: float, b: float) -> None:
        self.raw(f"{r:.3f} {g:.3f} {b:.3f} rg\n")

    def text(self, value: str, x: float, y: float, size: float, font: str = "F1", color=(0.12, 0.18, 0.24)) -> None:
        self.color(*color)
        self.raw(f"BT /{font} {size:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm (")
        self.page.extend(pdf_text(value))
        self.raw(") Tj ET\n")

    def rect(self, x: float, y: float, w: float, h: float, color: tuple[float, float, float]) -> None:
        self.color(*color)
        self.raw(f"{x:.1f} {y:.1f} {w:.1f} {h:.1f} re f\n")

    def new_page(self, cover: bool = False) -> None:
        if self.page:
            self.pages.append(self.page)
        self.page = bytearray()
        self.is_cover = cover
        if cover:
            self.rect(0, 0, PAGE_W, PAGE_H, (0.027, 0.067, 0.11))
            self.rect(0, PAGE_H - 18, PAGE_W, 18, (0.10, 0.82, 0.87))
            self.rect(54, 178, 4, 340, (0.20, 0.83, 0.64))
            self.y = PAGE_H - 190
        else:
            self.rect(0, PAGE_H - 9, PAGE_W, 9, (0.08, 0.72, 0.78))
            self.text("LIFEROUTE AI  /  HOW IT ACTUALLY WORKS", LEFT, PAGE_H - 34, 8, "F2", (0.28, 0.50, 0.59))
            self.rect(LEFT, 39, PAGE_W - LEFT - RIGHT, 0.6, (0.80, 0.85, 0.87))
            self.text("Local synthetic research prototype  |  6 December 2026", LEFT, 25, 7.4, "F1", (0.40, 0.48, 0.54))
            self.y = PAGE_H - TOP

    def ensure(self, height: float) -> None:
        if self.y - height < BOTTOM:
            self.new_page()

    def paragraph(self, value: str, size=9.2, leading=13.5, font="F1", color=(0.12, 0.18, 0.24), indent=0, gap=6) -> None:
        lines = wrap(value, estimate_chars(size) - int(indent / (size * .51)))
        self.ensure(len(lines) * leading + gap)
        for line in lines:
            self.text(line, LEFT + indent, self.y, size, font, color)
            self.y -= leading
        self.y -= gap

    def heading(self, value: str, level=2) -> None:
        if level == 1:
            if self.is_cover:
                self.text(value, 78, self.y, 28, "F2", (0.93, 0.97, 0.98))
                self.y -= 43
            else:
                self.new_page()
                self.text(value, LEFT, self.y, 19, "F2", (0.04, 0.36, 0.43))
                self.y -= 30
        elif level == 2:
            self.ensure(35)
            self.y -= 7
            self.text(value, LEFT, self.y, 13, "F2", (0.04, 0.36, 0.43))
            self.y -= 20
        else:
            self.ensure(25)
            self.y -= 2
            self.text(value, LEFT, self.y, 10.5, "F2", (0.12, 0.31, 0.38))
            self.y -= 15

    def code(self, lines: list[str]) -> None:
        size, leading = 7.3, 10.2
        rendered = []
        for line in lines:
            rendered.extend(wrap(line or " ", 92))
        h = len(rendered) * leading + 16
        self.ensure(h)
        self.y -= 2
        bottom = self.y - h + 5
        self.rect(LEFT, bottom, PAGE_W - LEFT - RIGHT, h, (0.94, 0.96, 0.97))
        self.y -= 12
        for line in rendered:
            self.text(line, LEFT + 10, self.y, size, "F3", (0.10, 0.22, 0.29))
            self.y -= leading
        self.y -= 10

    def bullet(self, value: str, ordered=False) -> None:
        prefix = "- "
        if ordered:
            match = re.match(r"\d+\.\s*(.*)", value)
            if match:
                value = match.group(1)
                prefix = "• "
        self.paragraph(prefix + value, indent=9, gap=2, color=(0.14, 0.25, 0.31))

    def callout(self, value: str) -> None:
        lines = wrap(value, estimate_chars(9.0) - 5)
        h = len(lines) * 13 + 18
        self.ensure(h + 6)
        bottom = self.y - h + 5
        self.rect(LEFT, bottom, PAGE_W - LEFT - RIGHT, h, (0.90, 0.96, 0.96))
        self.rect(LEFT, bottom, 3, h, (0.09, 0.68, 0.67))
        self.y -= 12
        for line in lines:
            self.text(line, LEFT + 12, self.y, 8.8, "F2", (0.10, 0.27, 0.32))
            self.y -= 13
        self.y -= 11

    def table_row(self, value: str, header=False) -> None:
        cols = [c.strip() for c in value.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cols):
            return
        text = "     |     ".join(cols)
        if header:
            self.ensure(25)
            self.rect(LEFT, self.y - 5, PAGE_W - LEFT - RIGHT, 18, (0.88, 0.94, 0.95))
        self.paragraph(text, size=7.5 if len(cols) > 2 else 8.2, leading=11, font="F2" if header else "F1", gap=2,
                       color=(0.04, 0.28, 0.34) if header else (0.17, 0.24, 0.29))

    def cover_subtitle(self, value: str) -> None:
        self.text(value, 78, self.y, 14, "F1", (0.56, 0.78, 0.81))
        self.y -= 29

    def save(self) -> None:
        if self.page:
            self.pages.append(self.page)
        objects: list[bytes] = []
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        kids = " ".join(f"{6 + i * 2} 0 R" for i in range(len(self.pages)))
        objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(self.pages)} >>".encode("ascii"))
        objects.extend([
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
        ])
        for i, page_stream in enumerate(self.pages):
            page_num = 6 + i * 2
            content_num = page_num + 1
            footer = bytearray(page_stream)
            if i > 0:
                footer.extend(f"0.40 0.49 0.55 rg BT /F1 7.5 Tf 1 0 0 1 {PAGE_W - 67:.1f} 25 Tm (Page {i + 1}) Tj ET\n".encode("ascii"))
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.0f} {PAGE_H:.0f}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> /Contents {content_num} 0 R >>".encode("ascii")
            )
            objects.append(b"<< /Length " + str(len(footer)).encode("ascii") + b" >>\nstream\n" + bytes(footer) + b"\nendstream")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for number, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out.extend(f"{number} 0 obj\n".encode("ascii"))
            out.extend(body)
            out.extend(b"\nendobj\n")
        xref = len(out)
        out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
        for offset in offsets[1:]:
            out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        out.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R /Info << /Title (LifeRoute AI - How It Actually Works) /Author (LifeRoute AI project guide) >> >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
        OUTPUT.write_bytes(out)


def build() -> None:
    guide = GuidePDF()
    raw = SOURCE.read_text(encoding="utf-8").splitlines()
    in_code = False
    code_lines: list[str] = []
    paragraph_lines: list[str] = []
    table_mode = False

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        if paragraph_lines:
            value = " ".join(line.strip() for line in paragraph_lines).strip()
            value = re.sub(r"\*\*(.*?)\*\*", r"\1", value)
            value = re.sub(r"`([^`]*)`", r"\1", value)
            value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
            if value.startswith("> "):
                guide.callout(value[2:])
            else:
                guide.paragraph(value)
            paragraph_lines = []

    for line in raw:
        if line.startswith("```"):
            flush_paragraph()
            if in_code:
                guide.code(code_lines)
                code_lines = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        if line.startswith("|"):
            flush_paragraph()
            is_header = not table_mode
            guide.table_row(line, header=is_header)
            table_mode = True
            continue
        table_mode = False
        if not line.strip():
            flush_paragraph()
            continue
        if line.startswith("# "):
            flush_paragraph()
            title = line[2:].strip()
            guide.heading(title, 1)
            continue
        if line.startswith("## "):
            flush_paragraph()
            value = line[3:].strip()
            if guide.is_cover:
                guide.cover_subtitle(value)
            else:
                guide.heading(value, 1 if re.match(r"\d+\.", value) else 2)
            continue
        if line.startswith("### "):
            flush_paragraph()
            guide.heading(line[4:].strip(), 3)
            continue
        if line.startswith("- ") or re.match(r"\d+\.\s", line):
            flush_paragraph()
            value = re.sub(r"\*\*(.*?)\*\*", r"\1", line[2:] if line.startswith("- ") else line)
            value = re.sub(r"`([^`]*)`", r"\1", value)
            value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
            guide.bullet(value, ordered=not line.startswith("- "))
            continue
        paragraph_lines.append(line)
    flush_paragraph()
    guide.save()
    print(f"Created {OUTPUT} ({len(guide.pages)} pages, {OUTPUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    build()
