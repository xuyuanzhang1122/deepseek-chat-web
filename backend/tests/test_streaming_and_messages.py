import asyncio
import io

import fakeredis.aioredis
from httpx import AsyncClient
from PIL import Image
import pymupdf
import pytest

from app.services.stream_manager import stream_key, stream_manager
from tests.conftest import FakeDeepSeekClient, parse_sse_events, wait_for_stream_tasks


@pytest.mark.asyncio
async def test_resumable_streaming_and_last_event_id_replay(
    client: AsyncClient,
    user_a: dict,
    fake_redis: fakeredis.aioredis.FakeRedis,
) -> None:
    artifact_chunk = (
        "Here is a widget:\n"
        "```artifact-html\n"
        '<!-- {"title": "Counter Widget", "type": "html"} -->\n'
        "<div>Hello</div>\n"
        "```\n"
    )
    stream_manager.set_client_factory(
        lambda api_key: FakeDeepSeekClient(
            api_key=api_key,
            events=[
                {"type": "reasoning_delta", "delta": "Step 1. "},
                {"type": "reasoning_delta", "delta": "Step 2."},
                {"type": "content_delta", "delta": "Intro. "},
                {"type": "content_delta", "delta": artifact_chunk},
                {
                    "type": "usage",
                    "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
                },
            ],
        )
    )

    sess = await client.post("/api/sessions", headers=user_a["headers"], json={"title": "Stream Test"})
    session_id = sess.json()["id"]

    # POST returns immediately with streaming assistant message
    post_resp = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "Build a counter widget"},
    )
    assert post_resp.status_code == 201
    pair = post_resp.json()
    assert pair["assistant_message"]["status"] == "streaming"
    assistant_id = pair["assistant_message"]["id"]

    # Wait for background task to complete
    await wait_for_stream_tasks()

    # Full SSE stream from 0-0
    full_sse = await client.get(
        f"/api/messages/{assistant_id}/stream",
        headers=user_a["headers"],
    )
    assert full_sse.status_code == 200
    events = parse_sse_events(full_sse.text)
    ev_names = [e["event"] for e in events]
    assert "reasoning_delta" in ev_names
    assert "content_delta" in ev_names
    assert "artifact_meta" in ev_names
    assert ev_names[-1] == "done"

    art_ev = next(e for e in events if e["event"] == "artifact_meta")
    assert art_ev["data"] == {"index": 0, "title": "Counter Widget", "type": "html"}

    # Replay with Last-Event-ID header: only events AFTER the second event should be returned
    second_id = events[1]["id"]
    assert second_id is not None
    resumed_sse = await client.get(
        f"/api/messages/{assistant_id}/stream",
        headers={**user_a["headers"], "Last-Event-ID": second_id},
    )
    assert resumed_sse.status_code == 200
    resumed_events = parse_sse_events(resumed_sse.text)
    assert len(resumed_events) == len(events) - 2
    assert [e["id"] for e in resumed_events] == [e["id"] for e in events[2:]]

    # Verify DB persisted full content & reasoning_content
    detail = await client.get(f"/api/sessions/{session_id}", headers=user_a["headers"])
    msgs = detail.json()["messages"]
    assert msgs[-1]["status"] == "completed"
    assert msgs[-1]["reasoning_content"] == "Step 1. Step 2."
    assert "Counter Widget" in msgs[-1]["content"]
    assert msgs[-1]["token_usage"]["total_tokens"] == 50

    # SSE on already-completed message with expired/empty Redis stream returns snapshot + done immediately
    await fake_redis.delete(stream_key(assistant_id))
    snap_sse = await client.get(
        f"/api/messages/{assistant_id}/stream",
        headers=user_a["headers"],
    )
    assert snap_sse.status_code == 200
    snap_events = parse_sse_events(snap_sse.text)
    assert [e["event"] for e in snap_events] == ["snapshot", "done"]
    assert snap_events[0]["data"]["status"] == "completed"
    assert snap_events[0]["data"]["reasoning_content"] == "Step 1. Step 2."


@pytest.mark.asyncio
async def test_stop_generation_preserves_partial_content(
    client: AsyncClient,
    user_a: dict,
) -> None:
    first_chunk_emitted = asyncio.Event()

    class SlowMockClient(FakeDeepSeekClient):
        async def stream_chat(
            self,
            messages,
            model="deepseek-flash",
            thinking_enabled=False,
            reasoning_effort=None,
            tools=None,
            tool_choice=None,
        ):
            yield {"type": "content_delta", "delta": "Partial output "}
            first_chunk_emitted.set()
            await asyncio.sleep(10)
            yield {"type": "content_delta", "delta": "never reached"}

    stream_manager.set_client_factory(lambda api_key: SlowMockClient(api_key=api_key))

    sess = await client.post("/api/sessions", headers=user_a["headers"], json={"title": "Stop Test"})
    session_id = sess.json()["id"]

    post_resp = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "Write a very long story"},
    )
    assistant_id = post_resp.json()["assistant_message"]["id"]

    # Wait until first chunk is emitted, then stop
    await asyncio.wait_for(first_chunk_emitted.wait(), timeout=3.0)
    await asyncio.sleep(0.05)

    stop_resp = await client.post(
        f"/api/messages/{assistant_id}/stop",
        headers=user_a["headers"],
    )
    assert stop_resp.status_code == 200
    assert stop_resp.json()["status"] == "canceled"

    await wait_for_stream_tasks()

    # Verify DB has partial content and status="canceled"
    detail = await client.get(f"/api/sessions/{session_id}", headers=user_a["headers"])
    assistant_msg = detail.json()["messages"][-1]
    assert assistant_msg["status"] == "canceled"
    assert "Partial output" in assistant_msg["content"]
    assert "never reached" not in assistant_msg["content"]

    # Verify SSE stream contains canceled event
    sse_resp = await client.get(
        f"/api/messages/{assistant_id}/stream",
        headers=user_a["headers"],
    )
    events = parse_sse_events(sse_resp.text)
    assert events[-1]["event"] == "canceled"
    assert events[-1]["data"]["status"] == "canceled"


@pytest.mark.asyncio
async def test_regenerate_edit_resend_and_artifact_state(
    client: AsyncClient,
    user_a: dict,
) -> None:
    responses = iter(["First reply", "Regenerated reply", "Edited reply"])

    def factory(api_key: str | None) -> FakeDeepSeekClient:
        text = next(responses)
        return FakeDeepSeekClient(
            api_key=api_key,
            events=[{"type": "content_delta", "delta": text}],
        )

    stream_manager.set_client_factory(factory)

    sess = await client.post("/api/sessions", headers=user_a["headers"], json={"title": "Flow Test"})
    session_id = sess.json()["id"]

    # Initial turn
    r1 = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "Original question"},
    )
    assert r1.status_code == 201
    user_msg_id = r1.json()["user_message"]["id"]
    first_asst_id = r1.json()["assistant_message"]["id"]
    await wait_for_stream_tasks()

    # Regenerate assistant message
    regen = await client.post(
        f"/api/messages/{first_asst_id}/regenerate",
        headers=user_a["headers"],
        json={"model": "deepseek-v4-pro"},
    )
    assert regen.status_code == 200
    regen_asst_id = regen.json()["assistant_message"]["id"]
    assert regen_asst_id != first_asst_id
    await wait_for_stream_tasks()

    detail_after_regen = await client.get(f"/api/sessions/{session_id}", headers=user_a["headers"])
    msgs = detail_after_regen.json()["messages"]
    assert len(msgs) == 2
    assert msgs[1]["content"] == "Regenerated reply"

    # Edit and resend user message
    edited = await client.post(
        f"/api/messages/{user_msg_id}/edit-resend",
        headers=user_a["headers"],
        json={"content": "Updated question"},
    )
    assert edited.status_code == 200
    edited_asst_id = edited.json()["assistant_message"]["id"]
    await wait_for_stream_tasks()

    # Upsert artifact state twice (insert + update)
    put1 = await client.put(
        f"/api/messages/{edited_asst_id}/artifact-state",
        headers=user_a["headers"],
        json={"artifact_index": 0, "state_json": {"count": 1}},
    )
    assert put1.status_code == 200
    assert put1.json()["state_json"] == {"count": 1}

    put2 = await client.put(
        f"/api/messages/{edited_asst_id}/artifact-state",
        headers=user_a["headers"],
        json={"artifact_index": 0, "state_json": {"count": 42, "checked": True}},
    )
    assert put2.status_code == 200
    assert put2.json()["state_json"] == {"count": 42, "checked": True}

    # Verify persistence in session detail
    final_detail = await client.get(f"/api/sessions/{session_id}", headers=user_a["headers"])
    data = final_detail.json()
    assert len(data["messages"]) == 2
    assert data["messages"][0]["content"] == "Updated question"
    assert data["messages"][1]["content"] == "Edited reply"
    assert len(data["artifact_states"]) == 1
    assert data["artifact_states"][0]["state_json"] == {"count": 42, "checked": True}


@pytest.mark.asyncio
async def test_message_passes_multimodal_attachments_to_deepseek(
    client: AsyncClient,
    user_a: dict,
) -> None:
    recorded_calls: list[dict] = []
    stream_manager.set_client_factory(
        lambda api_key: FakeDeepSeekClient(api_key=api_key, recorded_calls=recorded_calls)
    )

    sess = await client.post("/api/sessions", headers=user_a["headers"], json={"title": "Multimodal"})
    session_id = sess.json()["id"]

    # 1. Image attachment
    img_buf = io.BytesIO()
    Image.new("RGB", (20, 20), color=(255, 0, 0)).save(img_buf, format="PNG")
    img_up = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("photo.png", img_buf.getvalue(), "image/png")},
    )
    assert img_up.status_code == 201
    img_id = img_up.json()["id"]

    # 2. Scanned/blank PDF attachment
    pdf_doc = pymupdf.open()
    pdf_doc.new_page(width=200, height=200)
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()
    pdf_up = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("scan.pdf", pdf_bytes, "application/pdf")},
    )
    assert pdf_up.status_code == 201
    pdf_id = pdf_up.json()["id"]

    # 3. Code file attachment
    code_up = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("hello.py", b"def greet():\n    return 'hi'\n", "text/x-python")},
    )
    assert code_up.status_code == 201
    code_id = code_up.json()["id"]

    # Send message referencing all 3 attachments
    msg_resp = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={
            "content": "Analyze these files",
            "attachment_ids": [img_id, pdf_id, code_id],
        },
    )
    assert msg_resp.status_code == 201
    await wait_for_stream_tasks()

    assert len(recorded_calls) == 1
    sent_messages = recorded_calls[0]["messages"]
    user_payload = next(m for m in sent_messages if m["role"] == "user")
    content = user_payload["content"]
    assert isinstance(content, list)

    text_parts = [p for p in content if p["type"] == "text"]
    image_parts = [p for p in content if p["type"] == "image_url"]
    assert len(text_parts) == 1
    assert "Analyze these files" in text_parts[0]["text"]
    assert "def greet():" in text_parts[0]["text"]
    # 1 from photo.png + 1 from rendered scanned PDF page
    assert len(image_parts) == 2
    assert all(p["image_url"]["url"].startswith("data:image/png;base64,") for p in image_parts)
