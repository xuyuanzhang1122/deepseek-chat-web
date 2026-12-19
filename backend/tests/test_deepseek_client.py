from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from app.services.deepseek import DEFAULT_MODEL, DeepSeekClient, build_user_content


def test_build_chat_payload_defaults_and_models() -> None:
    client = DeepSeekClient(api_key="test-key")
    messages = [{"role": "user", "content": "Hello"}]

    # Default model is deepseek-flash, thinking disabled
    p_default = client.build_chat_payload(messages=messages)
    assert p_default["model"] == DEFAULT_MODEL == "deepseek-flash"
    assert p_default["stream"] is True
    assert p_default["stream_options"] == {"include_usage": True}
    assert p_default["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in p_default

    # deepseek-v4-pro with thinking enabled and reasoning_effort
    for effort in ("low", "high", "max"):
        p_pro = client.build_chat_payload(
            messages=messages,
            model="deepseek-v4-pro",
            thinking_enabled=True,
            reasoning_effort=effort,
        )
        assert p_pro["model"] == "deepseek-v4-pro"
        assert p_pro["thinking"] == {"type": "enabled"}
        assert p_pro["reasoning_effort"] == effort

    # When thinking is disabled, reasoning_effort is omitted even if passed
    p_disabled = client.build_chat_payload(
        messages=messages,
        model="deepseek-v4-pro",
        thinking_enabled=False,
        reasoning_effort="high",
    )
    assert p_disabled["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in p_disabled


def test_build_user_content_native_image_and_scanned_pdf(tmp_path: Path) -> None:
    # Create an image file
    img_path = tmp_path / "sample.png"
    Image.new("RGB", (16, 16), color=(0, 200, 100)).save(img_path, format="PNG")

    # Create two rendered PDF page PNGs
    page1_path = tmp_path / "pdf_page_1.png"
    page2_path = tmp_path / "pdf_page_2.png"
    Image.new("RGB", (24, 24), color=(255, 255, 255)).save(page1_path, format="PNG")
    Image.new("RGB", (24, 24), color=(240, 240, 240)).save(page2_path, format="PNG")

    img_att = SimpleNamespace(
        kind="image",
        filename="sample.png",
        mime_type="image/png",
        storage_path=str(img_path),
        extracted_text=None,
        rendered_page_paths=None,
    )
    pdf_att = SimpleNamespace(
        kind="document",
        filename="scanned.pdf",
        mime_type="application/pdf",
        storage_path=str(tmp_path / "scanned.pdf"),
        extracted_text="--- Page 1 ---\nShort title",
        rendered_page_paths=[str(page1_path), str(page2_path)],
    )
    code_att = SimpleNamespace(
        kind="code",
        filename="app.py",
        mime_type="text/x-python",
        storage_path=str(tmp_path / "app.py"),
        extracted_text="print('hello')",
        rendered_page_paths=None,
    )

    # Pure text with no attachments returns string
    assert build_user_content("Just text", []) == "Just text"

    # Text + code only returns string with attachment header
    code_only = build_user_content("Review this", [code_att])
    assert isinstance(code_only, str)
    assert "[Attachment: app.py]" in code_only
    assert "print('hello')" in code_only

    # Native image + scanned PDF pages returns multimodal content array
    multimodal = build_user_content("Inspect all", [img_att, pdf_att, code_att])
    assert isinstance(multimodal, list)
    assert multimodal[0]["type"] == "text"
    assert "Inspect all" in multimodal[0]["text"]
    assert "[Attachment: scanned.pdf]" in multimodal[0]["text"]
    assert "[Attachment: app.py]" in multimodal[0]["text"]

    image_parts = [p for p in multimodal if p["type"] == "image_url"]
    assert len(image_parts) == 3
    for part in image_parts:
        assert part["image_url"]["detail"] == "auto"
        assert part["image_url"]["url"].startswith("data:image/png;base64,")
