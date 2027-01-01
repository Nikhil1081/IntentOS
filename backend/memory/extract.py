"""Text extraction with page numbers, for citations."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple

TEXT = {"txt", "md", "csv", "tsv", "log", "json", "yaml", "yml", "tex", "py", "js", "ts", "java", "c", "cpp", "sql", "xml"}
SUPPORTED = TEXT | {"pdf", "docx", "pptx", "xlsx", "html", "htm"}
MAX_BYTES = 60_000_000


class Section(NamedTuple):
    page: int | None
    text: str


class ExtractionError(ValueError):
    pass


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        self._skip += tag in ("script", "style", "noscript")

    def handle_endtag(self, tag):
        self._skip -= tag in ("script", "style", "noscript") and self._skip > 0
        if tag in ("p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(parser.parts)).strip()


def extract(path: Path, max_pages: int | None = None) -> list[Section]:
    ext = path.suffix.lower().lstrip(".")
    if ext not in SUPPORTED:
        raise ExtractionError(f"{path.name}: .{ext or 'unknown'} files are not supported.")
    if path.stat().st_size > MAX_BYTES:
        raise ExtractionError(f"{path.name} is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        sections = _extract(path, ext, max_pages)
    except ExtractionError:
        raise
    except Exception as e:
        raise ExtractionError(f"{path.name} could not be read ({type(e).__name__}).") from e
    sections = [Section(p, t.strip()) for p, t in sections if t and t.strip()]
    if not sections:
        hint = " It may be a scan; text recognition is not built in." if ext == "pdf" else ""
        raise ExtractionError(f"{path.name} contains no readable text.{hint}")
    return sections


def _extract(path: Path, ext: str, max_pages: int | None) -> list[Section]:
    if ext == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractionError(f"{path.name} is password-protected.")
        return [Section(i, p.extract_text() or "") for i, p in enumerate(reader.pages[:max_pages], 1)]
    if ext == "docx":
        from docx import Document

        doc = Document(str(path))
        lines = [p.text for p in doc.paragraphs]
        lines += [" | ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows]
        return [Section(None, "\n".join(lines))]
    if ext == "pptx":
        from pptx import Presentation

        return [Section(i, "\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame))
                for i, slide in enumerate(Presentation(str(path)).slides, 1)][:max_pages]
    if ext == "xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        try:
            return [Section(i, ws.title + "\n" + "\n".join(
                " | ".join(str(c) for c in row if c is not None) for row in ws.iter_rows(max_row=5000, values_only=True)))
                for i, ws in enumerate(book.worksheets, 1)]
        finally:
            book.close()
    raw = path.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace").lstrip("\ufeff")
    return [Section(None, html_text(text) if ext in ("html", "htm") else text)]


def chunks(sections: list[Section], size: int = 900, overlap: int = 120) -> list[Section]:
    out = []
    for page, text in sections:
        text = re.sub(r"[ \t]+", " ", text)
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                cut = max(text.rfind("\n", start + size // 2, end), text.rfind(". ", start + size // 2, end) + 1)
                end = cut if cut > start else end
            if piece := text[start:end].strip():
                out.append(Section(page, piece))
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return out
