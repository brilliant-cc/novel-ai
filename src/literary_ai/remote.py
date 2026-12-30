"""Responses and Chat Completions transports. Never expose provider payloads or credentials in errors."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from http.client import HTTPException
from itertools import chain
from typing import Any
from urllib.parse import urlsplit


# Identify this application consistently for both protocols. Do not borrow other clients' identities.
_USER_AGENT = "Literary-Reader-AI/0.2.0"


class ProviderError(RuntimeError):
    """Only locally authored, public messages may be passed to this exception."""

    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        self.code = f"provider_{code}"
        self.upstream_status = status
        prefix = f"模型服务 HTTP {status}：" if status else ""
        super().__init__(prefix + message)


_ENDPOINTS = {"responses": "/responses", "chat": "/chat/completions"}


def resolve_wire_api(base_url: str, wire_api: str = "", provider_name: str = "") -> str:
    """Resolve the protocol locally. Never probe a second endpoint with the user's data."""
    selected = wire_api.strip().lower()
    if selected:
        # Also accept the API format labels used in CC Switch provider presets.
        return {"openai_responses": "responses", "openai_chat": "chat"}.get(selected, selected)
    try:
        path = urlsplit(base_url.strip()).path.rstrip("/")
    except ValueError:
        path = ""  # chat_endpoint reports malformed addresses without echoing them.
    for protocol, suffix in _ENDPOINTS.items():
        if path.endswith(suffix):
            return protocol
    # Preserve this project's existing named Chat presets using their original /v1 URLs.
    return "chat" if provider_name.strip().lower() in {"mimo", "deepseek"} else "responses"


def chat_endpoint(base_url: str, wire_api: str = "") -> str:
    wire_api = resolve_wire_api(base_url, wire_api)
    if wire_api not in _ENDPOINTS:
        raise ProviderError("address", "请将 LITERARY_AI_WIRE_API 设为 chat 或 responses。")
    try:
        url = urlsplit(base_url.strip())
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
            raise ValueError
        if url.port == 0 or url.fragment:
            raise ValueError
    except ValueError:
        raise ProviderError("address", "请检查 LITERARY_AI_BASE_URL 的协议和地址。") from None
    path = url.path.rstrip("/") or "/v1"
    suffix = _ENDPOINTS[wire_api]
    if not path.endswith(suffix):
        if path.endswith(tuple(_ENDPOINTS.values())):
            raise ProviderError("address", "模型接口路径与 LITERARY_AI_WIRE_API 不匹配，请核对配置。")
        path += suffix
    return url._replace(path=path).geturl()


_HTTP_ERRORS = {
    400: ("request", "服务商未接受请求，未识别到具体原因。请按测试时间核对服务商后台的失败记录，无需提供密钥或作品内容。"),
    401: ("auth", "模型鉴权失败，请核对 API Key 和服务地址是否匹配。这不是工作台口令错误。"),
    402: ("quota", "请检查模型账户余额或套餐额度。"),
    403: ("forbidden", "服务拒绝访问，未识别到具体原因。请在服务商后台核对接口地址、模型授权和请求记录。"),
    404: ("not_found", "接口或模型不存在，请核对 BASE_URL、WIRE_API 和 MODEL。"),
    405: ("address", "接口不接受 POST，请核对服务商的接口地址和协议。"),
    408: ("timeout", "请求超时，请缩短上下文或稍后重试。"),
    413: ("context", "输入过长，请在可选上下文中减少勾选或缩短输入。"),
    422: ("request", "模型不接受当前参数，请确认它支持所选任务。"),
    429: ("rate_limit", "请求过于频繁或额度不足，请稍后重试或检查模型配额。"),
    504: ("timeout", "网关等待模型超时，请减少上下文或稍后重试。"),
}


def _error_detail(raw: str) -> str:
    """Match error fields only, not prompt/headers echoed alongside them. Never display this text."""
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        # Keep plain-text gateway errors, but do not scan truncated JSON with arbitrary fields.
        return "" if raw.lstrip().startswith(("{", "[")) else raw.lower()
    if not isinstance(body, dict):
        return body.lower() if isinstance(body, str) else ""
    error = body.get("error")
    fields = ("code", "type", "message", "msg", "detail", "param")
    values = [obj.get(k) for obj in (body, error, body.get("detail")) if isinstance(obj, dict) for k in fields]
    return " ".join(value for value in [error, *values] if isinstance(value, str)).lower()


def _forbidden(detail: str, content_type: str) -> ProviderError:
    """Classify only known reasons. Upstream errors may echo the key or manuscript."""
    if "text/html" in content_type or detail.lstrip().startswith(("<!doctype html", "<html")):
        return ProviderError("gateway", "收到的是网页而非模型接口响应。请核对服务商提供的 API 地址，并检查网关的访问限制。", 403)
    reasons = (
        (("invalid_api_key", "invalid api key", "token_expired", "令牌已过期", "无效的令牌"),
         "auth", "服务提示模型密钥无效或已过期，请在服务商后台核对 API Key。无需修改工作台口令。"),
        (("insufficient_quota", "insufficient_user_quota", "insufficient_balance", "余额不足", "额度不足"),
         "quota", "服务提示额度不足，请检查模型账户和密钥的可用额度。"),
        (("model_not_found", "model_not_allowed", "model_access_denied", "no access to model",
          "does not have access to model", "do not have access to model", "无权访问该模型", "无权使用该模型", "无权访问模型"),
         "model", "服务提示所选模型不可用或未授权，请核对模型 ID 和当前密钥的可用模型列表。"),
        (("ip_not_allowed", "ip_not_whitelisted", "unsupported_country_region_territory", "ip 不在白名单", "ip不在白名单"),
         "access", "服务提示来源地址或地区受限，请联系服务商核对访问规则。"),
        (("content_policy_violation", "content_filter", "content policy violation", "内容审核未通过"),
         "refused", "服务提示内容审核未通过，请检查本次输入及选中的作品上下文。"),
        (("unsupported_endpoint", "endpoint_not_allowed", "only supports the responses api"),
         "endpoint", "服务提示当前接口不可用，请核对服务商要求的接口协议和 LITERARY_AI_WIRE_API。"),
        (("user-agent", "user agent", "user_agent", "客户端标识"),
         "client", "服务拒绝请求时提到了客户端标识（User-Agent）。请向服务商确认是否允许 Literary Reader AI 等第三方应用直接接入。"),
    )
    for markers, code, message in reasons:
        if any(marker in detail for marker in markers):
            return ProviderError(code, message, 403)
    return ProviderError(*_HTTP_ERRORS[403], 403)


def _http_error(status: int, detail: str) -> ProviderError:
    # Only local messages and known parameter names can cross the HTTP boundary.
    if status in (400, 422, 429) and any(k in detail for k in ("insufficient_quota", "余额不足", "额度不足")):
        return ProviderError("quota", "模型额度不足，请检查余额或套餐。", status)
    if status in (400, 422, 404, 503):
        if any(k in detail for k in ("no_available_channel", "no available channel", "无可用渠道", "没有可用渠道")):
            return ProviderError("channel", "服务商提示当前分组没有可用渠道，请核对令牌分组和模型在该分组中的可用性。", status)
        if any(k in detail for k in ("model_not_found", "model_not_supported", "unsupported_model", "invalid_model",
                                     "model does not exist", "模型不存在", "不支持该模型")):
            return ProviderError("model", "服务商提示模型不存在或不可用，请核对模型 ID 和访问权限。", status)
    if status in (400, 422):
        if "context_length_exceeded" in detail or "maximum context length" in detail:
            return ProviderError("context", _HTTP_ERRORS[413][1], status)
        if any(k in detail for k in ("stream must be set to true", "stream must be true", "streaming is required",
                                     "only supports streaming", "stream_required", "仅支持流式", "只支持流式")):
            return ProviderError("stream_required", "服务商要求流式请求（stream=true）。如使用 Responses，请确认 LITERARY_AI_RESPONSES_STREAM=true 并重启服务。", status)
        if any(k in detail for k in ("unsupported_endpoint", "endpoint_not_allowed", "不支持该接口")):
            return ProviderError("endpoint", "服务商提示接口不受支持，请核对该模型授权的接口协议。", status)
        if any(k in detail for k in ("required", "unsupported", "invalid", "not supported", "unknown parameter",
                                     "must be", "expected", "不支持", "必填", "不能为空", "格式错误")):
            # Whitelist literals instead of echoing user-controlled parameter names or values.
            for name in ("text.format", "response_format", "reasoning.effort", "reasoning_effort", "instructions",
                         "stream", "store", "tool_choice", "tools", "include", "input", "messages", "model"):
                if re.search(r"(?<![a-z0-9_])" + re.escape(name) + r"(?![a-z0-9_])", detail):
                    return ProviderError("parameter", f"服务商的参数错误涉及 {name}。请核对该接口的必填字段、格式和支持范围。", status)
    code, message = _HTTP_ERRORS.get(status, ("unavailable", "模型服务未能完成请求，请稍后重试。"))
    return ProviderError(code, message, status)


def _sse_events(lines: Iterable[bytes]) -> Iterator[tuple[bytes, bytes]]:
    """Read SSE records incrementally, including multi-line data and heartbeat comments."""
    event = b""
    parts: list[bytes] = []
    size = 0
    for raw in chain(lines, (b"",)):
        line = raw.removeprefix(b"\xef\xbb\xbf").rstrip(b"\r\n")
        if not line:
            if parts:
                yield event, b"\n".join(parts)
            event, parts, size = b"", [], 0
            continue
        field, _, value = line.partition(b":")
        if field == b"event":
            event = value.strip()
        elif field == b"data":
            size += len(value) + 1
            if size > 16 * 1024 * 1024:
                raise ProviderError("response", "模型单个流式事件过大，未采用本次内容。")
            parts.append(value.removeprefix(b" "))


def _read_responses_stream(lines: Iterable[bytes]) -> dict[str, Any]:
    """Only a completed response can reach the candidate writer or the Agent tool executor."""
    items: dict[int, dict[str, Any]] = {}
    for event, raw in _sse_events(lines):
        if raw.strip() == b"[DONE]":
            break  # A transport terminator alone does not confirm model completion.
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            raise ProviderError("response", "模型流式事件格式异常，未采用部分内容。") from None
        if not isinstance(data, dict):
            raise ProviderError("response", "模型流式事件不是有效对象，未采用部分内容。")
        kind = data.get("type") or event.decode("utf-8", errors="replace")
        if kind in ("response.failed", "error", "response.cancelled") or data.get("error"):
            raise ProviderError("stream", "模型流式请求失败，未采用部分内容。请检查服务商请求记录。")
        if kind == "response.incomplete":
            break
        if kind in ("response.refusal.delta", "response.refusal.done"):
            raise ProviderError("refused", "模型未接受本次请求，请调整写作要求后再试。")
        if kind == "response.output_item.done":
            # Some gateways send completed items separately and an empty output in the final snapshot.
            index, item = data.get("output_index", len(items)), data.get("item")
            if type(index) is not int or index < 0 or not isinstance(item, dict):
                raise ProviderError("response", "模型流式输出项不完整，未采用部分内容。")
            items[index] = item
        if kind == "response.completed":
            body = data.get("response")
            if not isinstance(body, dict) or body.get("error"):
                raise ProviderError("response", "模型未返回有效的流式完成结果。")
            # Never concatenate deltas with the final text or execute partial function calls.
            if items and body.get("output", []) == []:
                if sorted(items) != list(range(len(items))):
                    break
                body["output"] = [items[i] for i in range(len(items))]
            return body
    raise ProviderError("truncated", "模型流式输出未完整结束，未保存部分内容。请检查连接或稍后重试。")


def _post(endpoint: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not api_key.isascii() or any(c.isspace() for c in api_key):
        raise ProviderError("auth", "模型 API Key 含空格或异常字符，请检查配置。")
    try:
        accept = "text/event-stream" if payload.get("stream") else "application/json"
        request = urllib.request.Request(
            endpoint, data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Accept": accept, "User-Agent": _USER_AGENT},
        )
        request.add_unredirected_header("Authorization", f"Bearer {api_key}")
        with urllib.request.urlopen(request, timeout=120) as response:
            content_type = getattr(response, "headers", {}).get("Content-Type", "").lower()
            if "input" in payload and "text/event-stream" in content_type:
                return _read_responses_stream(response)
            raw = response.read()
            # A proxy may drop the SSE content type, or ignore stream=true and return one JSON object.
            if "input" in payload and raw.lstrip().startswith((b"event:", b"data:", b":")):
                return _read_responses_stream(raw.splitlines())
    except urllib.error.HTTPError as exc:
        with exc:
            detail = ""
            if exc.code in (400, 403, 404, 422, 429, 503):
                try:
                    detail = _error_detail(exc.read(8192).decode("utf-8", errors="replace"))
                except (OSError, HTTPException):
                    pass
        if exc.code == 403:
            content_type = (exc.headers or {}).get("Content-Type", "").lower()
            raise _forbidden(detail, content_type) from None
        unsupported = ("not supported", "unsupported", "does not support", "unknown parameter", "不支持")
        if exc.code in (400, 422) and any(marker in detail for marker in unsupported):
            # Retry only an explicitly rejected optional JSON format, never a different endpoint or model.
            for field, name in (("response_format", "response_format"), ("text", "text.format")):
                if field in payload and name in detail:
                    return _post(endpoint, api_key, {k: v for k, v in payload.items() if k != field})
        raise _http_error(exc.code, detail) from None
    except (OSError, HTTPException) as exc:
        if isinstance(getattr(exc, "reason", exc), TimeoutError):
            raise ProviderError("timeout", "模型请求超时，请减少上下文或稍后重试。") from None
        raise ProviderError("network", "云模型请求失败：无法连接模型服务，请检查网络、代理和服务地址。") from None
    except ValueError:
        raise ProviderError("address", "模型服务地址或请求头格式不正确，请检查 BASE_URL 和 API Key。") from None

    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ProviderError("response", "模型服务未返回有效的 JSON 响应，请确认 BASE_URL 指向接口而非网页。") from None
    if not isinstance(data, dict) or data.get("error"):
        raise ProviderError("response", "模型服务返回异常，请核对接口地址、模型名称和访问权限。")
    return data


def _responses_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Map the provider's in-memory turns to a stateless Responses request."""
    items: list[dict[str, Any]] = []
    messages = payload["messages"]
    request = {"model": payload["model"], "instructions": messages[0]["content"], "input": items, "store": False}
    if payload.get("stream"):
        request["stream"] = True
    if payload.get("reasoning_effort"):
        request["reasoning"] = {"effort": payload["reasoning_effort"]}
    for message in messages[1:]:
        if "_response_items" in message:
            # Replay reasoning and function calls in their original order, before the corresponding results.
            items.extend(message["_response_items"])
        elif message["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": message["tool_call_id"], "output": message["content"]})
        else:
            items.append({"role": message["role"], "content": message["content"]})
    if payload.get("response_format"):
        # Keep the JSON requirement in input as well as in the workflow instructions.
        items.insert(0, {"role": "developer", "content": "请仅返回一个 JSON 对象。"})
        request["text"] = {"format": payload["response_format"]}
    if payload.get("tools"):
        request["tools"] = [{"type": "function", "strict": False, **tool["function"]} for tool in payload["tools"]]
        request["include"] = ["reasoning.encrypted_content"]
    return request


def _responses_message(body: dict[str, Any], *, allow_tools: bool) -> dict[str, Any]:
    if body.get("status") == "incomplete":
        raise ProviderError("truncated", "模型未完成输出，未保存部分内容。请缩短要求或减少上下文。")
    if body.get("status", "completed") != "completed":
        raise ProviderError("response", "Responses 请求未成功完成，请检查模型和接口配置。")
    output = body.get("output", [])
    if not isinstance(output, list) or not all(isinstance(item, dict) for item in output):
        raise ProviderError("response", "模型响应中的 output 格式不正确，请核对 Responses 接口。")
    texts, calls = [], []
    for item in output:
        kind = item.get("type")
        if kind not in ("message", "function_call"):
            continue  # Never display reasoning summaries as generated prose.
        if item.get("status", "completed") != "completed":
            raise ProviderError("truncated", "模型返回了未完成的消息或工具调用。")
        if kind == "function_call":
            call_id, name, arguments = item.get("call_id"), item.get("name"), item.get("arguments")
            if not allow_tools or not all(isinstance(v, str) and v.strip() for v in (call_id, name, arguments)):
                raise ProviderError("format", "模型返回了意外或不完整的工具调用。")
            calls.append({"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}})
            continue
        if item.get("role", "assistant") != "assistant":
            raise ProviderError("response", "Responses 消息角色异常，未采用返回内容。")
        content = item.get("content")
        if not isinstance(content, list) or not all(isinstance(part, dict) for part in content):
            raise ProviderError("response", "Responses 消息未包含有效的内容列表。")
        for part in content:
            if part.get("type") == "refusal":
                raise ProviderError("refused", "模型未接受本次请求，请调整写作要求后再试。")
            if part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                raise ProviderError("response", "Responses 消息中有无法读取的文本，未采用部分内容。")
            if item.get("phase") != "commentary":
                texts.append(part["text"])
    if calls:
        return {"role": "assistant", "tool_calls": calls, "_response_items": output}
    if not output and not isinstance(body.get("output_text"), str):
        raise ProviderError("response", "模型没有返回 Responses 输出，请检查接口协议。")
    return {"role": "assistant", "content": "".join(texts) if output else body["output_text"]}


def chat_message(base_url: str, api_key: str, payload: dict[str, Any], *, wire_api: str = "") -> dict[str, Any]:
    wire_api = resolve_wire_api(base_url, wire_api)
    endpoint = chat_endpoint(base_url, wire_api)
    if wire_api == "responses":
        body = _post(endpoint, api_key, _responses_payload(payload))
        return _responses_message(body, allow_tools=bool(payload.get("tools")))
    body = _post(endpoint, api_key, payload)
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderError("response", "模型未返回有效的 choices，请确认接口兼容 Chat Completions。")
    choice = choices[0]
    message = choice.get("message")
    if choice.get("finish_reason") == "length":
        raise ProviderError("truncated", "模型输出已被截断，请缩短本次写作要求或减少上下文。")
    if choice.get("finish_reason") == "content_filter" or (isinstance(message, dict) and message.get("refusal")):
        raise ProviderError("refused", "模型未接受本次请求，请调整写作要求后再试。")
    if not isinstance(message, dict):
        raise ProviderError("response", "模型响应缺少 message，请确认接口兼容 Chat Completions。")
    return message


def message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        content = "\n".join(item["text"] for item in content
                            if isinstance(item, dict) and isinstance(item.get("text"), str))
    if not isinstance(content, str) or not content.strip():
        raise ProviderError("empty", "模型没有返回可用文本，请调整要求或检查所选模型。")
    return content.strip()
