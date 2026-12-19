import csv
from dataclasses import dataclass
import io
import logging
import mimetypes
from pathlib import Path
import re
import uuid

from docx import Document
import openpyxl
from PIL import Image, UnidentifiedImageError
import pymupdf

logger = logging.getLogger(__name__)

MAX_EXTRACTED_CHARS = 200_000
MAX_SCANNED_PDF_PAGES = 5
SCANNED_PAGE_MIN_CHARS = 40
PREVIEW_MAX_DIMENSION = 512

IMAGE_MIME_TYPES = frozenset({
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
})

IMAGE_EXTENSIONS = frozenset({
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
})

DOCX_MIME_TYPES = frozenset({
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
})

XLSX_MIME_TYPES = frozenset({
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
})

CSV_MIME_TYPES = frozenset({
    "text/csv",
    "application/csv",
})

DOCUMENT_TEXT_EXTENSIONS = frozenset({
    ".md",
    ".markdown",
    ".txt",
    ".rst",
    ".log",
})

CODE_EXTENSIONS = frozenset({
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".less",
    ".xml",
    ".svg",
    ".sql",
    ".sh",
    ".bash",
    ".zsh",
    ".fish",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".kts",
    ".scala",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cc",
    ".cxx",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".r",
    ".lua",
    ".pl",
    ".dart",
    ".vue",
    ".svelte",
    ".graphql",
    ".proto",
    ".tf",
    ".dockerfile",
    ".makefile",
    ".env",
})

CODE_FILENAMES = frozenset({
    "dockerfile",
    "makefile",
    "cmakelists.txt",
    "gemfile",
    "rakefile",
    "procfile",
})

_UNSAFE_CHARS_RE = re.compile(r"[^\w.\- ()\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")


@dataclass
class ParseResult:
    kind: str  # image | document | code
    parse_status: str  # ready | failed
    extracted_text: str | None = None
    rendered_page_paths: list[str] | None = None
    mime_type: str | None = None


def sanitize_filename(filename: str | None) -> str:
    """Sanitize an uploaded filename to prevent path traversal and unsafe characters."""
    if not filename:
        return "file"

    # Strip any Windows or POSIX directory separators and take the final component
    cleaned = filename.replace("\x00", "").replace("\\", "/")
    cleaned = cleaned.rsplit("/", 1)[-1].strip()

    # Remove traversal sequences and leading dots
    cleaned = cleaned.replace("..", "_")
    cleaned = cleaned.lstrip(". ")
    cleaned = _UNSAFE_CHARS_RE.sub("_", cleaned).strip(" ._")

    if not cleaned:
        return "file"

    # Truncate overly long filenames while preserving extension
    if len(cleaned) > 180:
        path_obj = Path(cleaned)
        suffix = path_obj.suffix[:20]
        stem = path_obj.stem[: 180 - len(suffix)]
        cleaned = f"{stem}{suffix}" if stem else f"file{suffix}"

    return cleaned


def build_storage_path(
    upload_dir: str | Path,
    user_id: uuid.UUID,
    attachment_id: uuid.UUID,
    safe_filename: str,
) -> Path:
    """Build and verify a safe per-user storage path under UPLOAD_DIR."""
    base_dir = Path(upload_dir).resolve()
    user_dir = (base_dir / str(user_id)).resolve()
    if user_dir.parent != base_dir:
        raise ValueError("Invalid user directory path")

    target = (user_dir / f"{attachment_id}_{safe_filename}").resolve()
    if target.parent != user_dir:
        raise ValueError("Invalid attachment storage path")

    return target


def build_pages_dir(upload_dir: str | Path, user_id: uuid.UUID) -> Path:
    """Build and verify the per-user rendered PDF pages directory."""
    base_dir = Path(upload_dir).resolve()
    user_dir = (base_dir / str(user_id)).resolve()
    pages_dir = (user_dir / "pages").resolve()
    if pages_dir.parent != user_dir or user_dir.parent != base_dir:
        raise ValueError("Invalid pages directory path")
    return pages_dir


def _truncate_text(text: str, limit: int = MAX_EXTRACTED_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n\n...[truncated]"


def _escape_md_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
    return text.replace("|", "\\|").strip()


def _rows_to_markdown_table(rows: list[list[object]]) -> str:
    if not rows:
        return ""
    non_empty = [r for r in rows if any(cell is not None and str(cell).strip() != "" for cell in r)]
    if not non_empty:
        return ""

    col_count = max(len(r) for r in non_empty)
    if col_count == 0:
        return ""

    normalized = [
        [_escape_md_cell(r[i]) if i < len(r) else "" for i in range(col_count)]
        for r in non_empty
    ]

    header = normalized[0]
    separator = ["---"] * col_count
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _detect_mime_type(filename: str, provided_mime: str | None) -> str:
    if provided_mime and provided_mime.strip() and provided_mime != "application/octet-stream":
        return provided_mime.split(";")[0].strip().lower()
    guessed, _ = mimetypes.guess_type(filename)
    if guessed:
        return guessed.lower()
    return (provided_mime or "application/octet-stream").split(";")[0].strip().lower()


def _parse_image(file_path: Path, mime_type: str) -> ParseResult:
    try:
        with Image.open(file_path) as img:
            img.verify()
        with Image.open(file_path) as img:
            fmt = (img.format or "").upper()
            fmt_to_mime = {
                "JPEG": "image/jpeg",
                "PNG": "image/png",
                "GIF": "image/gif",
                "WEBP": "image/webp",
            }
            resolved_mime = fmt_to_mime.get(fmt, mime_type)
            if resolved_mime not in IMAGE_MIME_TYPES:
                return ParseResult(kind="image", parse_status="failed", mime_type=mime_type)
            return ParseResult(kind="image", parse_status="ready", mime_type=resolved_mime)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.warning("Image validation failed for %s: %s", file_path, exc)
        return ParseResult(kind="image", parse_status="failed", mime_type=mime_type)


def _parse_pdf(
    file_path: Path,
    *,
    upload_dir: str | Path,
    user_id: uuid.UUID,
    attachment_id: uuid.UUID,
) -> ParseResult:
    text_sections: list[str] = []
    rendered_paths: list[str] = []
    pages_dir: Path | None = None

    try:
        with pymupdf.open(file_path) as doc:
            for page_idx, page in enumerate(doc):
                page_num = page_idx + 1
                page_text = (page.get_text("text") or "").strip()
                if page_text:
                    text_sections.append(f"--- Page {page_num} ---\n{page_text}")

                if (
                    len(page_text) < SCANNED_PAGE_MIN_CHARS
                    and len(rendered_paths) < MAX_SCANNED_PDF_PAGES
                ):
                    if pages_dir is None:
                        pages_dir = build_pages_dir(upload_dir, user_id)
                        pages_dir.mkdir(parents=True, exist_ok=True)
                    out_path = pages_dir / f"{attachment_id}_page_{page_num}.png"
                    pix = page.get_pixmap(dpi=150)
                    pix.save(str(out_path))
                    rendered_paths.append(str(out_path))
    except Exception as exc:
        logger.warning("PDF parsing failed for %s: %s", file_path, exc)
        return ParseResult(kind="document", parse_status="failed", mime_type="application/pdf")

    extracted = _truncate_text("\n\n".join(text_sections)) if text_sections else None
    return ParseResult(
        kind="document",
        parse_status="ready",
        extracted_text=extracted,
        rendered_page_paths=rendered_paths or None,
        mime_type="application/pdf",
    )


def _parse_docx(file_path: Path) -> ParseResult:
    try:
        doc = Document(str(file_path))
        sections: list[str] = []

        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                sections.append(text)

        for table in doc.tables:
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            md_table = _rows_to_markdown_table(rows)
            if md_table:
                sections.append(md_table)

        extracted = _truncate_text("\n\n".join(sections)) if sections else ""
        return ParseResult(
            kind="document",
            parse_status="ready",
            extracted_text=extracted,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except Exception as exc:
        logger.warning("DOCX parsing failed for %s: %s", file_path, exc)
        return ParseResult(kind="document", parse_status="failed")


def _parse_xlsx(file_path: Path) -> ParseResult:
    wb = None
    try:
        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        sections: list[str] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = [list(row) for row in ws.iter_rows(values_only=True)]
            md_table = _rows_to_markdown_table(rows)
            if md_table:
                sections.append(f"### Sheet: {sheet_name}\n\n{md_table}")
            else:
                sections.append(f"### Sheet: {sheet_name}\n\n(empty)")
        extracted = _truncate_text("\n\n".join(sections)) if sections else ""
        return ParseResult(
            kind="document",
            parse_status="ready",
            extracted_text=extracted,
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as exc:
        logger.warning("XLSX parsing failed for %s: %s", file_path, exc)
        return ParseResult(kind="document", parse_status="failed")
    finally:
        if wb is not None:
            wb.close()


def _parse_csv(file_path: Path) -> ParseResult:
    try:
        raw_text = file_path.read_text(encoding="utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(raw_text))
        rows = [row for row in reader]
        md_table = _rows_to_markdown_table(rows)
        extracted = _truncate_text(md_table) if md_table else _truncate_text(raw_text)
        return ParseResult(
            kind="document",
            parse_status="ready",
            extracted_text=extracted,
            mime_type="text/csv",
        )
    except Exception as exc:
        logger.warning("CSV parsing failed for %s: %s", file_path, exc)
        return ParseResult(kind="document", parse_status="failed")


def _parse_text_or_code(file_path: Path, kind: str, mime_type: str) -> ParseResult:
    try:
        raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        return ParseResult(
            kind=kind,
            parse_status="ready",
            extracted_text=_truncate_text(raw_text),
            mime_type=mime_type,
        )
    except Exception as exc:
        logger.warning("Text/code parsing failed for %s: %s", file_path, exc)
        return ParseResult(kind=kind, parse_status="failed", mime_type=mime_type)


def parse_attachment(
    file_path: Path,
    *,
    filename: str,
    mime_type: str | None,
    upload_dir: str | Path,
    user_id: uuid.UUID,
    attachment_id: uuid.UUID,
) -> ParseResult:
    """Detect file type and extract text / rendered vision pages as appropriate."""
    resolved_mime = _detect_mime_type(filename, mime_type)
    ext = Path(filename).suffix.lower()
    lower_name = Path(filename).name.lower()

    if resolved_mime in IMAGE_MIME_TYPES or ext in IMAGE_EXTENSIONS:
        return _parse_image(file_path, resolved_mime)

    if resolved_mime == "application/pdf" or ext == ".pdf":
        return _parse_pdf(
            file_path,
            upload_dir=upload_dir,
            user_id=user_id,
            attachment_id=attachment_id,
        )

    if resolved_mime in DOCX_MIME_TYPES or ext == ".docx":
        return _parse_docx(file_path)

    if resolved_mime in XLSX_MIME_TYPES or ext == ".xlsx":
        return _parse_xlsx(file_path)

    if resolved_mime in CSV_MIME_TYPES or ext == ".csv":
        return _parse_csv(file_path)

    if ext in CODE_EXTENSIONS or lower_name in CODE_FILENAMES:
        return _parse_text_or_code(file_path, kind="code", mime_type=resolved_mime)

    if ext in DOCUMENT_TEXT_EXTENSIONS or resolved_mime.startswith("text/") or resolved_mime in (
        "application/json",
        "application/xml",
        "application/javascript",
        "application/x-yaml",
    ):
        kind = "document" if ext in DOCUMENT_TEXT_EXTENSIONS else "code"
        return _parse_text_or_code(file_path, kind=kind, mime_type=resolved_mime)

    return ParseResult(kind="document", parse_status="failed", mime_type=resolved_mime)


def generate_preview_bytes(
    *,
    kind: str,
    storage_path: str,
    rendered_page_paths: list[str] | None,
    max_dimension: int = PREVIEW_MAX_DIMENSION,
) -> tuple[bytes, str] | None:
    """Return resized thumbnail PNG/JPEG bytes for images or first rendered PDF page."""
    source_path: Path | None = None
    if kind == "image":
        source_path = Path(storage_path)
    elif rendered_page_paths:
        source_path = Path(rendered_page_paths[0])

    if source_path is None or not source_path.is_file():
        return None

    try:
        with Image.open(source_path) as img:
            img.thumbnail((max_dimension, max_dimension))
            buf = io.BytesIO()
            fmt = (img.format or "PNG").upper()
            if fmt == "JPEG" and img.mode in ("RGB", "L"):
                img.save(buf, format="JPEG", quality=85)
                return buf.getvalue(), "image/jpeg"
            if img.mode not in ("RGB", "RGBA", "L", "LA"):
                img = img.convert("RGBA")
            img.save(buf, format="PNG")
            return buf.getvalue(), "image/png"
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.warning("Preview generation failed for %s: %s", source_path, exc)
        return None
