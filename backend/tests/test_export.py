import io

from docx import Document
from httpx import AsyncClient
import openpyxl
import pymupdf
import pytest

from app.services.stream_manager import stream_manager
from tests.conftest import FakeDeepSeekClient, wait_for_stream_tasks


@pytest.mark.asyncio
async def test_export_md_docx_pdf_cjk_and_xlsx_with_tables(
    client: AsyncClient,
    user_a: dict,
) -> None:
    assistant_reply = (
        "# 季度分析报告\n\n"
        "以下是中文与英文混合内容测试：\n\n"
        "| 指标 | Q1 | Q2 |\n"
        "| --- | --- | --- |\n"
        "| 收入 | 100万 | 150万 |\n"
        "| 利润 | 25万 | 40万 |\n\n"
        "```python\n"
        "def total(a, b):\n"
        "    return a + b\n"
        "```\n"
    )
    stream_manager.set_client_factory(
        lambda api_key: FakeDeepSeekClient(
            api_key=api_key,
            events=[
                {"type": "reasoning_delta", "delta": "先整理季度数据。"},
                {"type": "content_delta", "delta": assistant_reply},
            ],
        )
    )

    sess = await client.post(
        "/api/sessions",
        headers=user_a["headers"],
        json={"title": "季度报告导出测试"},
    )
    session_id = sess.json()["id"]

    msg_resp = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "请生成季度分析报告"},
    )
    assistant_id = msg_resp.json()["assistant_message"]["id"]
    await wait_for_stream_tasks()

    # 1. Markdown export (session scope, with reasoning)
    md_resp = await client.post(
        "/api/export",
        headers=user_a["headers"],
        json={
            "scope": "session",
            "id": session_id,
            "format": "md",
            "include_reasoning": True,
        },
    )
    assert md_resp.status_code == 200
    assert md_resp.headers["content-type"].startswith("text/markdown")
    assert "filename*=UTF-8''" in md_resp.headers["content-disposition"]
    md_text = md_resp.content.decode("utf-8")
    assert "# 季度报告导出测试" in md_text
    assert "先整理季度数据。" in md_text
    assert "| 收入 | 100万 | 150万 |" in md_text

    # 2. DOCX export (message scope)
    docx_resp = await client.post(
        "/api/export",
        headers=user_a["headers"],
        json={"scope": "message", "id": assistant_id, "format": "docx"},
    )
    assert docx_resp.status_code == 200
    assert "wordprocessingml.document" in docx_resp.headers["content-type"]
    word_doc = Document(io.BytesIO(docx_resp.content))
    all_para_text = "\n".join(p.text for p in word_doc.paragraphs)
    assert "季度分析报告" in all_para_text
    assert "def total(a, b):" in all_para_text
    assert len(word_doc.tables) == 1
    assert word_doc.tables[0].cell(1, 0).text == "收入"

    # 3. PDF export with CJK characters
    pdf_resp = await client.post(
        "/api/export",
        headers=user_a["headers"],
        json={"scope": "session", "id": session_id, "format": "pdf"},
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")
    assert len(pdf_resp.content) > 1000
    with pymupdf.open(stream=pdf_resp.content, filetype="pdf") as pdf_doc:
        assert len(pdf_doc) >= 1
        extracted = "".join(page.get_text("text") for page in pdf_doc)
        assert "季度" in extracted

    # 4. XLSX export with Markdown tables
    xlsx_resp = await client.post(
        "/api/export",
        headers=user_a["headers"],
        json={"scope": "session", "id": session_id, "format": "xlsx"},
    )
    assert xlsx_resp.status_code == 200
    assert "spreadsheetml.sheet" in xlsx_resp.headers["content-type"]
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    try:
        assert wb.sheetnames == ["Table_1"]
        ws = wb["Table_1"]
        rows = list(ws.iter_rows(values_only=True))
        assert rows[0] == ("指标", "Q1", "Q2")
        assert rows[1] == ("收入", "100万", "150万")
        assert rows[2] == ("利润", "25万", "40万")
    finally:
        wb.close()


@pytest.mark.asyncio
async def test_export_xlsx_fallback_without_tables(
    client: AsyncClient,
    user_a: dict,
) -> None:
    stream_manager.set_client_factory(
        lambda api_key: FakeDeepSeekClient(
            api_key=api_key,
            events=[{"type": "content_delta", "delta": "Plain text answer without any tables."}],
        )
    )

    sess = await client.post(
        "/api/sessions",
        headers=user_a["headers"],
        json={"title": "Plain Chat"},
    )
    session_id = sess.json()["id"]

    await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "Hello there"},
    )
    await wait_for_stream_tasks()

    xlsx_resp = await client.post(
        "/api/export",
        headers=user_a["headers"],
        json={"scope": "session", "id": session_id, "format": "xlsx"},
    )
    assert xlsx_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    try:
        assert wb.sheetnames == ["Conversation"]
        ws = wb["Conversation"]
        rows = list(ws.iter_rows(values_only=True))
        assert rows[0] == ("Turn", "Role", "Created At", "Content")
        assert len(rows) == 3
        assert rows[1][1] == "User"
        assert rows[1][3] == "Hello there"
        assert rows[2][1] == "Assistant"
        assert rows[2][3] == "Plain text answer without any tables."
    finally:
        wb.close()
