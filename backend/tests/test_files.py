import io

from docx import Document
from httpx import AsyncClient
import openpyxl
from PIL import Image
import pymupdf
import pytest

from app.core.config import settings
from app.services.file_parser import MAX_EXTRACTED_CHARS, sanitize_filename


def test_sanitize_filename_prevents_path_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\..\\windows\\system32\\cmd.exe") == "cmd.exe"
    assert sanitize_filename("foo/bar/../../report.pdf") == "report.pdf"
    assert sanitize_filename("...hidden") == "hidden"
    assert sanitize_filename("") == "file"
    assert sanitize_filename("中文报告 (2026).pdf") == "中文报告 (2026).pdf"


@pytest.mark.asyncio
async def test_image_upload_download_and_preview(
    client: AsyncClient,
    user_a: dict,
    user_b: dict,
) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), color=(40, 120, 220)).save(buf, format="PNG")
    raw_bytes = buf.getvalue()

    resp = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("../nested/chart.png", raw_bytes, "image/png")},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["filename"] == "chart.png"
    assert data["kind"] == "image"
    assert data["parse_status"] == "ready"
    assert data["has_preview"] is True
    assert "storage_path" not in data

    # Download original
    dl = await client.get(f"/api/files/{data['id']}", headers=user_a["headers"])
    assert dl.status_code == 200
    assert dl.content == raw_bytes
    assert "attachment;" in dl.headers["content-disposition"]

    # Preview returns resized thumbnail
    prev = await client.get(f"/api/files/{data['id']}/preview", headers=user_a["headers"])
    assert prev.status_code == 200
    assert prev.headers["content-type"].startswith("image/")
    with Image.open(io.BytesIO(prev.content)) as thumb:
        assert max(thumb.size) <= 512

    # User B denied
    assert (await client.get(f"/api/files/{data['id']}", headers=user_b["headers"])).status_code == 404
    assert (
        await client.get(f"/api/files/{data['id']}/preview", headers=user_b["headers"])
    ).status_code == 404


@pytest.mark.asyncio
async def test_pdf_text_and_scanned_fallback(client: AsyncClient, user_a: dict) -> None:
    # 1. Text-rich PDF
    text_pdf = pymupdf.open()
    page = text_pdf.new_page()
    page.insert_text(
        (72, 72),
        "This is a text-rich PDF document with plenty of content for extraction testing.",
    )
    text_pdf_bytes = text_pdf.tobytes()
    text_pdf.close()

    resp_text = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("notes.pdf", text_pdf_bytes, "application/pdf")},
    )
    assert resp_text.status_code == 201
    d_text = resp_text.json()
    assert d_text["kind"] == "document"
    assert d_text["parse_status"] == "ready"
    assert "text-rich PDF document" in (d_text["extracted_text"] or "")
    assert d_text["rendered_page_count"] == 0

    # 2. Scanned/blank PDF with 7 pages -> capped at 5 rendered PNGs
    scanned_pdf = pymupdf.open()
    for _ in range(7):
        scanned_pdf.new_page(width=200, height=200)
    scanned_bytes = scanned_pdf.tobytes()
    scanned_pdf.close()

    resp_scan = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("scanned.pdf", scanned_bytes, "application/pdf")},
    )
    assert resp_scan.status_code == 201
    d_scan = resp_scan.json()
    assert d_scan["kind"] == "document"
    assert d_scan["parse_status"] == "ready"
    assert d_scan["rendered_page_count"] == 5
    assert d_scan["has_preview"] is True

    # Preview returns PNG of first rendered page
    prev = await client.get(f"/api/files/{d_scan['id']}/preview", headers=user_a["headers"])
    assert prev.status_code == 200
    assert prev.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(prev.content)) as img:
        assert img.width > 0 and img.height > 0


@pytest.mark.asyncio
async def test_docx_xlsx_csv_and_code_parsing(client: AsyncClient, user_a: dict) -> None:
    # DOCX with paragraph and table
    doc = Document()
    doc.add_paragraph("Quarterly Revenue Report")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Quarter"
    tbl.cell(0, 1).text = "Revenue"
    tbl.cell(1, 0).text = "Q1"
    tbl.cell(1, 1).text = "$100k"
    docx_buf = io.BytesIO()
    doc.save(docx_buf)

    r_docx = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={
            "file": (
                "report.docx",
                docx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert r_docx.status_code == 201
    docx_text = r_docx.json()["extracted_text"] or ""
    assert "Quarterly Revenue Report" in docx_text
    assert "| Quarter | Revenue |" in docx_text
    assert "| Q1 | $100k |" in docx_text

    # XLSX with two sheets
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Sales"
    ws1.append(["Item", "Qty"])
    ws1.append(["Widget", 12])
    ws2 = wb.create_sheet("Summary")
    ws2.append(["Total", 12])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    wb.close()

    r_xlsx = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={
            "file": (
                "data.xlsx",
                xlsx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_xlsx.status_code == 201
    xlsx_text = r_xlsx.json()["extracted_text"] or ""
    assert "### Sheet: Sales" in xlsx_text
    assert "| Item | Qty |" in xlsx_text
    assert "| Widget | 12 |" in xlsx_text
    assert "### Sheet: Summary" in xlsx_text

    # CSV
    csv_bytes = "name,score\nAlice,98\nBob,87\n".encode("utf-8")
    r_csv = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("scores.csv", csv_bytes, "text/csv")},
    )
    assert r_csv.status_code == 201
    csv_text = r_csv.json()["extracted_text"] or ""
    assert "| name | score |" in csv_text
    assert "| Alice | 98 |" in csv_text

    # Code file with truncation guard
    huge_code = ("x = 1\n" * 40_000).encode("utf-8")  # 240,000 chars > 200,000
    r_code = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("main.py", huge_code, "text/x-python")},
    )
    assert r_code.status_code == 201
    code_data = r_code.json()
    assert code_data["kind"] == "code"
    assert code_data["parse_status"] == "ready"
    assert code_data["extracted_text"].endswith("...[truncated]")
    assert len(code_data["extracted_text"]) <= MAX_EXTRACTED_CHARS + 32


@pytest.mark.asyncio
async def test_upload_enforces_max_size(
    client: AsyncClient,
    user_a: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    oversized = b"a" * (1024 * 1024 + 10)
    resp = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("big.txt", oversized, "text/plain")},
    )
    assert resp.status_code == 413
