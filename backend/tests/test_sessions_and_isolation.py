import io

from httpx import AsyncClient
from PIL import Image
import pytest

from tests.conftest import wait_for_stream_tasks


@pytest.mark.asyncio
async def test_sessions_crud_and_search(client: AsyncClient, user_a: dict) -> None:
    # Create sessions
    s1 = await client.post(
        "/api/sessions",
        headers=user_a["headers"],
        json={"title": "Quantum Physics Notes", "model": "deepseek-flash"},
    )
    assert s1.status_code == 201
    s1_data = s1.json()
    assert s1_data["title"] == "Quantum Physics Notes"
    assert s1_data["model"] == "deepseek-flash"

    s2 = await client.post(
        "/api/sessions",
        headers=user_a["headers"],
        json={"title": "Cooking Recipes", "model": "deepseek-v4-pro", "thinking_enabled": True},
    )
    assert s2.status_code == 201

    # List all
    list_all = await client.get("/api/sessions", headers=user_a["headers"])
    assert list_all.status_code == 200
    assert len(list_all.json()) == 2

    # Search with ?q=
    search = await client.get("/api/sessions", params={"q": "quantum"}, headers=user_a["headers"])
    assert search.status_code == 200
    items = search.json()
    assert len(items) == 1
    assert items[0]["id"] == s1_data["id"]

    # Get detail
    detail = await client.get(f"/api/sessions/{s1_data['id']}", headers=user_a["headers"])
    assert detail.status_code == 200
    assert detail.json()["messages"] == []
    assert detail.json()["artifact_states"] == []

    # Patch session
    updated = await client.patch(
        f"/api/sessions/{s1_data['id']}",
        headers=user_a["headers"],
        json={
            "title": "Updated Physics",
            "model": "deepseek-v4-pro",
            "thinking_enabled": True,
            "reasoning_effort": "max",
            "system_prompt": "Be concise.",
        },
    )
    assert updated.status_code == 200
    upd_data = updated.json()
    assert upd_data["title"] == "Updated Physics"
    assert upd_data["model"] == "deepseek-v4-pro"
    assert upd_data["thinking_enabled"] is True
    assert upd_data["reasoning_effort"] == "max"
    assert upd_data["system_prompt"] == "Be concise."

    # Delete session
    del_resp = await client.delete(f"/api/sessions/{s1_data['id']}", headers=user_a["headers"])
    assert del_resp.status_code == 204

    get_deleted = await client.get(f"/api/sessions/{s1_data['id']}", headers=user_a["headers"])
    assert get_deleted.status_code == 404


@pytest.mark.asyncio
async def test_strict_user_isolation(
    client: AsyncClient,
    user_a: dict,
    user_b: dict,
) -> None:
    # User A creates a session, uploads an image, and sends a message
    sess_resp = await client.post(
        "/api/sessions",
        headers=user_a["headers"],
        json={"title": "Alice Private Session"},
    )
    assert sess_resp.status_code == 201
    session_id = sess_resp.json()["id"]

    # Upload an image as User A
    img_buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(10, 120, 200)).save(img_buf, format="PNG")
    file_resp = await client.post(
        "/api/files",
        headers=user_a["headers"],
        files={"file": ("secret.png", img_buf.getvalue(), "image/png")},
        data={"session_id": session_id},
    )
    assert file_resp.status_code == 201
    file_id = file_resp.json()["id"]

    # Send a message as User A
    msg_resp = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "Alice secret message", "attachment_ids": [file_id]},
    )
    assert msg_resp.status_code == 201
    user_msg_id = msg_resp.json()["user_message"]["id"]
    assistant_msg_id = msg_resp.json()["assistant_message"]["id"]
    await wait_for_stream_tasks()

    # User B cannot list, read, update, or delete User A's session
    b_list = await client.get("/api/sessions", headers=user_b["headers"])
    assert b_list.status_code == 200
    assert b_list.json() == []

    assert (await client.get(f"/api/sessions/{session_id}", headers=user_b["headers"])).status_code == 404
    assert (
        await client.patch(
            f"/api/sessions/{session_id}",
            headers=user_b["headers"],
            json={"title": "Hacked"},
        )
    ).status_code == 404
    assert (await client.delete(f"/api/sessions/{session_id}", headers=user_b["headers"])).status_code == 404

    # User B cannot post messages to User A's session
    assert (
        await client.post(
            f"/api/sessions/{session_id}/messages",
            headers=user_b["headers"],
            json={"content": "Inject"},
        )
    ).status_code == 404

    # User B cannot stream, stop, regenerate, edit-resend, or update artifact state on User A's messages
    assert (
        await client.get(f"/api/messages/{assistant_msg_id}/stream", headers=user_b["headers"])
    ).status_code == 404
    assert (
        await client.post(f"/api/messages/{assistant_msg_id}/stop", headers=user_b["headers"])
    ).status_code == 404
    assert (
        await client.post(f"/api/messages/{assistant_msg_id}/regenerate", headers=user_b["headers"])
    ).status_code == 404
    assert (
        await client.post(
            f"/api/messages/{user_msg_id}/edit-resend",
            headers=user_b["headers"],
            json={"content": "Tampered"},
        )
    ).status_code == 404
    assert (
        await client.put(
            f"/api/messages/{assistant_msg_id}/artifact-state",
            headers=user_b["headers"],
            json={"artifact_index": 0, "state_json": {"x": 1}},
        )
    ).status_code == 404

    # User B cannot download, preview, or attach User A's file
    assert (await client.get(f"/api/files/{file_id}", headers=user_b["headers"])).status_code == 404
    assert (await client.get(f"/api/files/{file_id}/preview", headers=user_b["headers"])).status_code == 404

    b_sess = await client.post(
        "/api/sessions", headers=user_b["headers"], json={"title": "Bob Session"}
    )
    b_session_id = b_sess.json()["id"]
    assert (
        await client.post(
            f"/api/sessions/{b_session_id}/messages",
            headers=user_b["headers"],
            json={"content": "Steal file", "attachment_ids": [file_id]},
        )
    ).status_code == 404

    # User B cannot export User A's session or message
    assert (
        await client.post(
            "/api/export",
            headers=user_b["headers"],
            json={"scope": "session", "id": session_id, "format": "md"},
        )
    ).status_code == 404
    assert (
        await client.post(
            "/api/export",
            headers=user_b["headers"],
            json={"scope": "message", "id": assistant_msg_id, "format": "pdf"},
        )
    ).status_code == 404
