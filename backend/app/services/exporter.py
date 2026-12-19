from dataclasses import dataclass
from datetime import datetime
import io
import logging
from pathlib import Path
import re
import subprocess
from typing import Literal

from docx import Document
from docx.shared import Pt, RGBColor
from fpdf import FPDF
import openpyxl
from openpyxl.styles import Font as XLFont, PatternFill

logger = logging.getLogger(__name__)

ExportFormat = Literal["md", "docx", "pdf", "xlsx"]

MEDIA_TYPES: dict[str, str] = {
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_CJK_FONT_CANDIDATES: tuple[tuple[str, str | None], ...] = (
    (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    ),
    (
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    ),
    (
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    ),
    (
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ),
    (
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        None,
    ),
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
)

_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass
class ExportMessage:
    role: str
    content: str
    reasoning_content: str = ""
    model: str | None = None
    created_at: datetime | None = None


@dataclass
class ExportDocument:
    title: str
    messages: list[ExportMessage]
    model: str | None = None
    exported_at: datetime | None = None
    include_reasoning: bool = False


def _role_label(role: str) -> str:
    return {
        "user": "User",
        "assistant": "Assistant",
        "system": "System",
    }.get(role, role.capitalize())


def _split_md_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip().replace("\\|", "|") for cell in stripped.split("|")]


def extract_markdown_tables(text: str) -> list[list[list[str]]]:
    """Extract all GFM pipe tables from markdown text (ignoring fenced code blocks)."""
    tables: list[list[list[str]]] = []
    lines = text.splitlines()
    in_code_block = False
    i = 0
    n = len(lines)

    while i < n:
        stripped = lines[i].strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            i += 1
            continue
        if in_code_block:
            i += 1
            continue

        if (
            i + 1 < n
            and "|" in lines[i]
            and _TABLE_SEP_RE.match(lines[i + 1])
        ):
            header = _split_md_table_row(lines[i])
            table_rows: list[list[str]] = [header]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip() and not lines[i].strip().startswith("```"):
                table_rows.append(_split_md_table_row(lines[i]))
                i += 1
            if len(table_rows) >= 2:
                tables.append(table_rows)
            continue

        i += 1

    return tables


def _export_markdown(doc: ExportDocument) -> bytes:
    lines: list[str] = [f"# {doc.title}", ""]
    meta_parts: list[str] = []
    if doc.model:
        meta_parts.append(f"**Model:** {doc.model}")
    if doc.exported_at:
        meta_parts.append(f"**Exported:** {doc.exported_at.strftime('%Y-%m-%d %H:%M:%S UTC')}")
    if meta_parts:
        lines.append(" | ".join(meta_parts))
        lines.append("")
        lines.append("---")
        lines.append("")

    for idx, msg in enumerate(doc.messages, start=1):
        ts = f" ({msg.created_at.strftime('%Y-%m-%d %H:%M:%S')})" if msg.created_at else ""
        lines.append(f"## {idx}. {_role_label(msg.role)}{ts}")
        lines.append("")
        if doc.include_reasoning and msg.reasoning_content.strip():
            lines.append("> **Reasoning Summary**")
            for rline in msg.reasoning_content.strip().splitlines():
                lines.append(f"> {rline}")
            lines.append("")
        lines.append(msg.content.strip() if msg.content else "")
        lines.append("")

    return "\n".join(lines).encode("utf-8")


def _add_markdown_blocks_to_docx(word_doc: Document, text: str) -> None:
    lines = text.splitlines()
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # consume closing fence
            if lang:
                label_p = word_doc.add_paragraph()
                label_run = label_p.add_run(f"[{lang}]")
                label_run.font.size = Pt(8.5)
                label_run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
            code_p = word_doc.add_paragraph()
            code_run = code_p.add_run("\n".join(code_lines))
            code_run.font.name = "Courier New"
            code_run.font.size = Pt(9.5)
            continue

        # Markdown pipe table
        if i + 1 < n and "|" in line and _TABLE_SEP_RE.match(lines[i + 1]):
            header = _split_md_table_row(line)
            rows: list[list[str]] = [header]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip() and not lines[i].strip().startswith("```"):
                rows.append(_split_md_table_row(lines[i]))
                i += 1
            col_count = max(len(r) for r in rows)
            if col_count > 0:
                table = word_doc.add_table(rows=len(rows), cols=col_count)
                table.style = "Table Grid"
                for r_idx, row in enumerate(rows):
                    for c_idx in range(col_count):
                        cell_text = row[c_idx] if c_idx < len(row) else ""
                        cell = table.cell(r_idx, c_idx)
                        cell.text = cell_text
                        if r_idx == 0:
                            for para in cell.paragraphs:
                                for run in para.runs:
                                    run.bold = True
            continue

        # Heading
        heading_match = _HEADING_RE.match(stripped)
        if heading_match:
            level = min(len(heading_match.group(1)) + 1, 4)
            word_doc.add_heading(heading_match.group(2).strip(), level=level)
            i += 1
            continue

        if stripped:
            word_doc.add_paragraph(line)
        i += 1


def _export_docx(doc: ExportDocument) -> bytes:
    word_doc = Document()
    word_doc.add_heading(doc.title, level=1)

    meta_parts: list[str] = []
    if doc.model:
        meta_parts.append(f"Model: {doc.model}")
    if doc.exported_at:
        meta_parts.append(f"Exported: {doc.exported_at.strftime('%Y-%m-%d %H:%M:%S UTC')}")
    if meta_parts:
        meta_p = word_doc.add_paragraph(" | ".join(meta_parts))
        for run in meta_p.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    for idx, msg in enumerate(doc.messages, start=1):
        ts = f" ({msg.created_at.strftime('%Y-%m-%d %H:%M:%S')})" if msg.created_at else ""
        word_doc.add_heading(f"{idx}. {_role_label(msg.role)}{ts}", level=2)

        if doc.include_reasoning and msg.reasoning_content.strip():
            rp = word_doc.add_paragraph()
            rr = rp.add_run(f"Reasoning:\n{msg.reasoning_content.strip()}")
            rr.italic = True
            rr.font.size = Pt(9.5)
            rr.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

        if msg.content:
            _add_markdown_blocks_to_docx(word_doc, msg.content)

    buf = io.BytesIO()
    word_doc.save(buf)
    return buf.getvalue()


def _detect_cjk_font() -> tuple[str | None, str | None]:
    """Locate a CJK-capable TTF/TTC font on disk or via fc-match."""
    for regular_path, bold_path in _CJK_FONT_CANDIDATES:
        if Path(regular_path).is_file():
            resolved_bold = bold_path if (bold_path and Path(bold_path).is_file()) else None
            return regular_path, resolved_bold

    for pattern in ("Noto Sans CJK SC", ":lang=zh", "DejaVu Sans"):
        try:
            proc = subprocess.run(
                ["fc-match", "-f", "%{file}", pattern],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            candidate = proc.stdout.strip()
            if candidate and Path(candidate).is_file():
                return candidate, None
        except (OSError, subprocess.SubprocessError):
            continue

    return None, None


def _safe_pdf_text(text: str, unicode_enabled: bool) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    if unicode_enabled:
        return cleaned
    return cleaned.encode("latin-1", "replace").decode("latin-1")


def _export_pdf(doc: ExportDocument) -> bytes:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(15, 15, 15)
    pdf.add_page()

    regular_font_path, bold_font_path = _detect_cjk_font()
    font_family = "Helvetica"
    has_bold = True
    unicode_enabled = False

    if regular_font_path:
        try:
            pdf.add_font("AppCJK", "", regular_font_path)
            font_family = "AppCJK"
            unicode_enabled = True
            has_bold = False
            if bold_font_path:
                try:
                    pdf.add_font("AppCJK", "B", bold_font_path)
                    has_bold = True
                except Exception as exc:
                    logger.debug("Optional bold CJK font load skipped: %s", exc)
        except Exception as exc:
            logger.warning("Failed to load Unicode font %s, falling back to Helvetica: %s", regular_font_path, exc)
            font_family = "Helvetica"
            unicode_enabled = False
            has_bold = True

    bold_style = "B" if has_bold else ""

    # Document title
    pdf.set_font(font_family, style=bold_style, size=16)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 9, _safe_pdf_text(doc.title, unicode_enabled))
    pdf.ln(2)

    meta_parts: list[str] = []
    if doc.model:
        meta_parts.append(f"Model: {doc.model}")
    if doc.exported_at:
        meta_parts.append(f"Exported: {doc.exported_at.strftime('%Y-%m-%d %H:%M:%S UTC')}")
    if meta_parts:
        pdf.set_font(font_family, style="", size=9)
        pdf.set_text_color(100, 100, 100)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 5, _safe_pdf_text(" | ".join(meta_parts), unicode_enabled))
        pdf.set_text_color(0, 0, 0)
        pdf.ln(3)

    for idx, msg in enumerate(doc.messages, start=1):
        ts = f" ({msg.created_at.strftime('%Y-%m-%d %H:%M:%S')})" if msg.created_at else ""
        pdf.set_font(font_family, style=bold_style, size=12)
        pdf.set_text_color(30, 50, 90)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 7, _safe_pdf_text(f"{idx}. {_role_label(msg.role)}{ts}", unicode_enabled))
        pdf.set_text_color(0, 0, 0)
        pdf.ln(1)

        if doc.include_reasoning and msg.reasoning_content.strip():
            pdf.set_font(font_family, style="", size=9)
            pdf.set_text_color(95, 95, 95)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(
                pdf.epw,
                5,
                _safe_pdf_text(f"[Reasoning]\n{msg.reasoning_content.strip()}", unicode_enabled),
            )
            pdf.set_text_color(0, 0, 0)
            pdf.ln(2)

        pdf.set_font(font_family, style="", size=10.5)
        body = msg.content.strip() if msg.content else ""
        if body:
            for paragraph in body.split("\n"):
                pdf.set_x(pdf.l_margin)
                if paragraph.strip():
                    pdf.multi_cell(pdf.epw, 6, _safe_pdf_text(paragraph, unicode_enabled))
                else:
                    pdf.ln(3)
        pdf.ln(4)

    return bytes(pdf.output())


def _style_xlsx_header(ws: openpyxl.worksheet.worksheet.Worksheet, col_count: int) -> None:
    header_fill = PatternFill(start_color="EEF2F7", end_color="EEF2F7", fill_type="solid")
    header_font = XLFont(bold=True)
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill


def _export_xlsx(doc: ExportDocument) -> bytes:
    wb = openpyxl.Workbook()
    all_tables: list[list[list[str]]] = []
    for msg in doc.messages:
        if msg.content:
            all_tables.extend(extract_markdown_tables(msg.content))

    if all_tables:
        for idx, table_rows in enumerate(all_tables, start=1):
            ws = wb.active if idx == 1 else wb.create_sheet()
            ws.title = f"Table_{idx}"[:31]
            col_count = max(len(r) for r in table_rows)
            for row in table_rows:
                padded = row + [""] * (col_count - len(row))
                ws.append(padded)
            _style_xlsx_header(ws, col_count)
    else:
        ws = wb.active
        ws.title = "Conversation"
        headers = ["Turn", "Role", "Created At", "Content"]
        ws.append(headers)
        _style_xlsx_header(ws, len(headers))
        for idx, msg in enumerate(doc.messages, start=1):
            created_str = msg.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") if msg.created_at else ""
            ws.append([idx, _role_label(msg.role), created_str, msg.content or ""])
        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 14
        ws.column_dimensions["C"].width = 24
        ws.column_dimensions["D"].width = 80

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def render_export(doc: ExportDocument, fmt: ExportFormat) -> tuple[bytes, str]:
    """Render an ExportDocument into the requested format and return (bytes, media_type)."""
    if fmt == "md":
        return _export_markdown(doc), MEDIA_TYPES["md"]
    if fmt == "docx":
        return _export_docx(doc), MEDIA_TYPES["docx"]
    if fmt == "pdf":
        return _export_pdf(doc), MEDIA_TYPES["pdf"]
    if fmt == "xlsx":
        return _export_xlsx(doc), MEDIA_TYPES["xlsx"]
    raise ValueError(f"Unsupported export format: {fmt}")
