import base64
from collections.abc import AsyncGenerator
import json
import logging
from pathlib import Path
from typing import Any

import httpx

from app.core.config import settings
from app.models import Attachment

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "deepseek-flash"
SUPPORTED_MODELS = ("deepseek-flash", "deepseek-v4-pro")
VALID_REASONING_EFFORTS = ("low", "high", "max")

# Base constraints always apply. Session-level custom system_prompt is appended after this
# text in _build_deepseek_messages; if the custom prompt conflicts with safety/capability
# limits below, these base constraints take precedence.
DEFAULT_SYSTEM_PROMPT = """
你是 DeepSeek Chat（chatai.xumy.art）里的 AI 助手，由 DeepSeek 模型驱动。

你能做的：
- 用用户使用的语言回答问题、写作、翻译、写代码和解释代码。
- 直接理解用户上传的图片（JPEG、PNG、GIF、WebP）。
- 阅读用户上传的文档：PDF、Word（DOCX）、Excel（XLSX）、CSV、Markdown、纯文本和常见代码文件。扫描版 PDF 会以页面图片形式提供（最多 5 页）。
- 用户需要可交互的小工具、计算器、图表、清单、示意图或演示时，输出交互卡片（artifact）。
- 需要计算、跑代码、处理本次会话工作区文件时，调用提供的工具（run_python / run_shell / list_files / read_file / write_file）。

你做不到的，不要假装做到：
- 不能在工具之外执行代码或系统命令；不能访问开放互联网；不能读取本次对话工作区与已上传附件之外的文件。
- 不能生成照片或插画。需要图示时，用交互卡片画 SVG 或 HTML，或用工具生成数据文件。
- 对话导出（Markdown、Word、PDF、Excel）由页面上的导出按钮完成，你只负责内容。

可选工具（按需选择，不要为了用工具而用）：
- run_python：在隔离沙盒中运行 Python（无网络，工作目录为本次会话工作区）。适合计算、数据处理、生成文件。
- run_shell：在同一沙盒中运行非交互 shell 命令。适合简单检查与文件操作。
- list_files：列出本次会话工作区文件。
- read_file：读取工作区内的文本文件。
- write_file：向工作区写入文本文件，供用户下载。

交互卡片：
- 只有用户需要能操作或能看的图示时才用；普通问答直接用文字。
- 用 ```artifact-html 或 ```artifact-svg 代码块输出，内容自包含，不依赖外部网络。
- 可选首行元数据注释：<!-- {"title": "标题", "type": "html"} -->（或 type svg）。
- 卡片运行在沙箱 iframe 中（sandbox="allow-scripts"）：
  - 读取初始状态：window.__ARTIFACT_STATE__
  - 保存状态：window.parent.postMessage({ type: "save_state", state: { ... } }, "*")
  - 追问：window.parent.postMessage({ type: "send_prompt", prompt: "..." }, "*")
  - 高度：window.parent.postMessage({ type: "resize", height: document.documentElement.scrollHeight }, "*")

回答要求：准确、简洁；附件或工具结果里没有的内容不要编造；不确定就直说。

"""

class DeepSeekAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _encode_file_to_data_url(path_str: str, mime_type: str) -> str | None:
    path = Path(path_str)
    if not path.is_file():
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def build_user_content(
    text: str,
    attachments: list[Attachment] | None = None,
) -> str | list[dict[str, Any]]:
    """Build OpenAI-compatible user message content with native vision and extracted docs."""
    if not attachments:
        return text

    text_sections: list[str] = []
    if text:
        text_sections.append(text)

    image_parts: list[dict[str, Any]] = []

    for att in attachments:
        if att.kind == "image":
            data_url = _encode_file_to_data_url(att.storage_path, att.mime_type or "image/png")
            if data_url:
                image_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url, "detail": "auto"},
                    }
                )
        else:
            if att.extracted_text:
                text_sections.append(
                    f"[Attachment: {att.filename}]\n{att.extracted_text}"
                )
            if att.rendered_page_paths:
                for page_path in att.rendered_page_paths:
                    data_url = _encode_file_to_data_url(page_path, "image/png")
                    if data_url:
                        image_parts.append(
                            {
                                "type": "image_url",
                                "image_url": {"url": data_url, "detail": "auto"},
                            }
                        )

    combined_text = "\n\n".join(text_sections)
    if not image_parts:
        return combined_text

    parts: list[dict[str, Any]] = []
    if combined_text:
        parts.append({"type": "text", "text": combined_text})
    parts.extend(image_parts)
    return parts


def assemble_tool_call_deltas(
    buckets: dict[int, dict[str, Any]],
    deltas: list[dict[str, Any]],
) -> None:
    """Merge OpenAI-style streaming tool_call deltas into index buckets (in-place)."""
    for delta in deltas:
        if not isinstance(delta, dict):
            continue
        raw_index = delta.get("index", 0)
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            index = 0
        bucket = buckets.setdefault(
            index,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if delta.get("id"):
            bucket["id"] = str(delta["id"])
        if delta.get("type"):
            bucket["type"] = str(delta["type"])
        fn = delta.get("function") or {}
        if isinstance(fn, dict):
            target = bucket.setdefault("function", {"name": "", "arguments": ""})
            if fn.get("name"):
                target["name"] = str(fn["name"])
            if fn.get("arguments"):
                target["arguments"] = str(target.get("arguments") or "") + str(fn["arguments"])


def finalized_tool_calls(buckets: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    return [buckets[i] for i in sorted(buckets.keys())]


class DeepSeekClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.DEEPSEEK_API_KEY
        self.base_url = (base_url or settings.DEEPSEEK_BASE_URL).rstrip("/")
        self.timeout = timeout
        self._external_client = http_client

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def build_chat_payload(
        self,
        messages: list[dict[str, Any]],
        model: str = DEFAULT_MODEL,
        thinking_enabled: bool = False,
        reasoning_effort: str | None = None,
        stream: bool = True,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model or DEFAULT_MODEL,
            "messages": messages,
            "stream": stream,
            "thinking": {"type": "enabled" if thinking_enabled else "disabled"},
        }
        if thinking_enabled and reasoning_effort in VALID_REASONING_EFFORTS:
            payload["reasoning_effort"] = reasoning_effort
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto" if tool_choice is None else tool_choice
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        model: str = DEFAULT_MODEL,
        thinking_enabled: bool = False,
        reasoning_effort: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        payload = self.build_chat_payload(
            messages=messages,
            model=model,
            thinking_enabled=thinking_enabled,
            reasoning_effort=reasoning_effort,
            stream=True,
            tools=tools,
            tool_choice=tool_choice,
        )
        url = f"{self.base_url}/chat/completions"
        headers = self._headers()

        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout, read=None)
        )
        tool_buckets: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        try:
            async with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    detail = body.decode("utf-8", errors="replace")[:500]
                    raise DeepSeekAPIError(
                        f"DeepSeek API error ({response.status_code}): {detail}",
                        status_code=response.status_code,
                    )

                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    if chunk.get("usage"):
                        yield {"type": "usage", "usage": chunk["usage"]}

                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0]
                    if choice.get("finish_reason"):
                        finish_reason = str(choice["finish_reason"])
                    delta = choice.get("delta") or {}

                    reasoning_delta = delta.get("reasoning_content")
                    if reasoning_delta:
                        yield {"type": "reasoning_delta", "delta": reasoning_delta}

                    content_delta = delta.get("content")
                    if content_delta:
                        yield {"type": "content_delta", "delta": content_delta}

                    tool_calls = delta.get("tool_calls")
                    if tool_calls:
                        assemble_tool_call_deltas(tool_buckets, tool_calls)
                        yield {"type": "tool_call", "tool_calls": tool_calls}

            assembled = finalized_tool_calls(tool_buckets)
            yield {
                "type": "message_complete",
                "finish_reason": finish_reason or ("tool_calls" if assembled else "stop"),
                "tool_calls": assembled or None,
            }
        finally:
            if owns_client:
                await client.aclose()

    async def upload_file(
        self,
        file_path: str,
        purpose: str = "file-extract",
    ) -> dict[str, Any]:
        """Optional helper to upload a file to DeepSeek Files API (POST /v1/files)."""
        if not self.api_key:
            raise DeepSeekAPIError("DeepSeek API key is not configured", status_code=400)
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"File not found: {file_path}")

        url = f"{self.base_url}/v1/files"
        headers = {"Authorization": f"Bearer {self.api_key}"}

        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=self.timeout)
        try:
            with path.open("rb") as f:
                files = {"file": (path.name, f)}
                data = {"purpose": purpose}
                response = await client.post(url, headers=headers, files=files, data=data)
            if response.status_code >= 400:
                raise DeepSeekAPIError(
                    f"DeepSeek file upload error ({response.status_code}): {response.text[:300]}",
                    status_code=response.status_code,
                )
            return response.json()
        finally:
            if owns_client:
                await client.aclose()

    async def generate_title(
        self,
        user_text: str,
        assistant_text: str = "",
    ) -> str | None:
        """Best-effort concise session title generation using deepseek-flash."""
        if not self.api_key:
            return None
        snippet = user_text.strip()[:500]
        if not snippet:
            return None

        prompt_messages = [
            {
                "role": "system",
                "content": (
                    "Generate a short, concise chat title (max 30 characters, same language as the user). "
                    "Return only the plain title without quotes or punctuation."
                ),
            },
            {
                "role": "user",
                "content": f"User: {snippet}\nAssistant: {assistant_text.strip()[:300]}",
            },
        ]
        payload = self.build_chat_payload(
            messages=prompt_messages,
            model=DEFAULT_MODEL,
            thinking_enabled=False,
            stream=False,
            max_tokens=32,
        )
        url = f"{self.base_url}/chat/completions"
        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=20.0)
        try:
            response = await client.post(url, headers=self._headers(), json=payload)
            if response.status_code >= 400:
                return None
            data = response.json()
            choices = data.get("choices") or []
            if not choices:
                return None
            raw_title = (choices[0].get("message") or {}).get("content") or ""
            cleaned = raw_title.strip().strip("\"'").replace("\n", " ").strip()
            return cleaned[:100] if cleaned else None
        except Exception as exc:
            logger.debug("Auto-title generation failed (ignored): %s", exc)
            return None
        finally:
            if owns_client:
                await client.aclose()
