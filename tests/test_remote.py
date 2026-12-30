"""Offline regressions for the remote model adapter, with no keys or external requests."""
from __future__ import annotations

import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from literary_ai.provider import OpenAICompatibleProvider
from literary_ai.remote import ProviderError, chat_endpoint


def reply(content, reason="stop"):
    data = {"choices": [{"finish_reason": reason, "message": {"content": content}}]}
    return io.BytesIO(json.dumps(data).encode())


def error(code, detail="private upstream error"):
    return urllib.error.HTTPError("https://model.invalid", code, "private reason", {}, io.BytesIO(detail.encode()))


class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAICompatibleProvider("https://model.invalid", "private-key", "model-name", {}, wire_api="chat")

    def test_endpoint_accepts_domain_custom_prefix_and_complete_url(self):
        for base, expected in [
            ("", "/v1/chat/completions"), ("/", "/v1/chat/completions"), ("/v1/", "/v1/chat/completions"),
            ("/api/custom", "/api/custom/chat/completions"), ("/chat/completions/", "/chat/completions"),
            ("/v1/chat/completions?api-version=1", "/v1/chat/completions?api-version=1"),
        ]:
            with self.subTest(base=base):
                host = "https://model.invalid"
                self.assertEqual(chat_endpoint(host + base, "chat"), host + expected)
        for base in ("", "https://", "file://host/config", "https://host/v1/responses", "https://host:bad"):
            with self.subTest(base=base), self.assertRaises(ProviderError):
                chat_endpoint(base, "chat")

    def test_quick_write_accepts_text_parts_fences_and_legacy_wrappers(self):
        for content in ["码头起雾了。", [{"text": "码头起雾了。"}], "```text\n码头起雾了。\n```",
                        '{"content":"码头起雾了。"}', '```JSON\n{"content":"码头起雾了。"}\n```']:
            with self.subTest(content=content), patch("urllib.request.urlopen", return_value=reply(content)) as send:
                result = self.provider.compose_candidate("续写", {"request": "下雾了"})
                self.assertEqual(result, "码头起雾了。")
                req = send.call_args.args[0]
                self.assertEqual(req.full_url, "https://model.invalid/v1/chat/completions")
                self.assertEqual(req.get_header("Authorization"), "Bearer private-key")
                self.assertNotIn("response_format", json.loads(req.data))
                send.assert_called_once()

    def test_structured_workflow_retries_only_explicit_unsupported_format_once(self):
        for status in (400, 422):
            first = error(status, "response_format is not supported")
            with patch("urllib.request.urlopen", side_effect=[first, reply('```json\n{"ok":true}\n```')]) as send:
                self.assertEqual(self.provider._chat_json("按 JSON 回答", {}), {"ok": True})
                before, after = [json.loads(call.args[0].data) for call in send.call_args_list]
                self.assertEqual(before.pop("response_format"), {"type": "json_object"})
                self.assertEqual(before, after)
        with patch("urllib.request.urlopen", return_value=reply("非 JSON")) as send, self.assertRaises(ProviderError):
            self.provider._chat_json("按 JSON 回答", {})
        send.assert_called_once()

    def test_errors_are_safe_and_not_retried(self):
        for exc, code in [
            (error(400), "request"), (error(401), "auth"), (error(402), "quota"), (error(403), "forbidden"),
            (error(404), "not_found"), (error(429), "rate_limit"), (error(503), "unavailable"),
            (error(429, "insufficient_quota"), "quota"), (error(400, "context_length_exceeded"), "context"),
            (error(404, "model_not_found"), "model"), (TimeoutError("private"), "timeout"),
            (urllib.error.URLError("private"), "network"), (urllib.error.URLError(TimeoutError()), "timeout"),
        ]:
            with self.subTest(code=code), patch("urllib.request.urlopen", side_effect=exc) as send:
                with self.assertRaises(ProviderError) as caught:
                    self.provider._chat_json("private prompt", {})
                self.assertEqual(caught.exception.code, "provider_" + code)
                self.assertNotIn("private", str(caught.exception))
                send.assert_called_once()

    def test_bad_request_uses_only_safe_error_fields_without_retry(self):
        for body, category, hint in [
            ({"detail": "Stream must be set to true. private-key"}, "stream_required", "stream=true"),
            ({"error": {"message": "当前分组下对于模型 private-key 无可用渠道"}}, "channel", "分组"),
            ({"error": {"code": "model_not_supported", "message": "private-key"}}, "model", "模型"),
            ({"error": {"code": "unsupported_endpoint"}}, "endpoint", "协议"),
            ({"error": {"param": "store", "message": "Unsupported parameter private-key"}}, "parameter", "store"),
            ({"error": {"message": "Input must be a list of messages. private-key"}}, "parameter", "input"),
            ({"detail": {"message": "Instructions are required"}}, "parameter", "instructions"),
            ({"error": {"param": "private-key", "message": "invalid parameter"}}, "request", "失败记录"),
            ({"error": "private-key", "prompt": "unsupported response_format stream must be true"}, "request", "失败记录"),
        ]:
            with self.subTest(category=category), patch("urllib.request.urlopen", side_effect=error(400, json.dumps(body))) as send:
                with self.assertRaises(ProviderError) as caught:
                    self.provider._chat_json("private prompt", {})
                self.assertEqual(caught.exception.code, "provider_" + category)
                self.assertIn(hint, str(caught.exception))
                self.assertIn("HTTP 400", str(caught.exception))
                self.assertNotIn("private", str(caught.exception))
                send.assert_called_once()

    def test_forbidden_reasons_are_localized_without_echo_or_retry(self):
        for body, category in [
            ({"error": {"code": "model_not_allowed", "message": "private-key"}}, "model"),
            ({"error": {"type": "invalid_api_key", "message": "private-key"}}, "auth"),
            ({"message": "账户余额不足 private-key"}, "quota"),
            ({"error": {"message": "令牌无权访问该模型 private-key"}}, "model"),
            ({"code": "ip_not_allowed"}, "access"),
            ({"error": {"code": "content_policy_violation"}}, "refused"),
            ({"error": "unsupported_endpoint"}, "endpoint"),
            ({"error": {"message": "User-Agent not accepted: private-key"}}, "client"),
            ({"error": "user agent not accepted: private-key"}, "client"),
            ({"error": {"code": "invalid_user_agent"}}, "client"),
            ({"error": "private-key", "headers": {"user-agent": "private"}}, "forbidden"),
            ({"error": "private-key", "prompt": "invalid_api_key"}, "forbidden"),
            ({"error": {"message": "response_format is not supported"}}, "forbidden"),
            ("<!DOCTYPE html><html>private-key</html>", "gateway"),
            ("", "forbidden"),
        ]:
            failure = error(403, body if isinstance(body, str) else json.dumps(body))
            with self.subTest(body=body), patch("urllib.request.urlopen", side_effect=failure) as send:
                with self.assertRaises(ProviderError) as caught:
                    self.provider._chat_json("private prompt", {})
                self.assertEqual(caught.exception.code, "provider_" + category)
                self.assertIn("HTTP 403", str(caught.exception))
                self.assertNotIn("private", str(caught.exception))
                send.assert_called_once()

    def test_malformed_empty_and_truncated_responses_are_not_candidates(self):
        for response in [io.BytesIO(b"<html>private</html>"), io.BytesIO(b'{"choices":[]}'),
                         io.BytesIO(b'{"choices":[null]}'), io.BytesIO(b'{"error":"private"}'),
                         reply(None), reply([]), reply("  "), reply('{"content":null}'),
                         reply("private", "length"), reply("private", "content_filter")]:
            with patch("urllib.request.urlopen", return_value=response) as send, self.assertRaises(ProviderError) as raised:
                self.provider.compose_candidate("续写", {})
            self.assertNotIn("private", str(raised.exception))
            send.assert_called_once()

    def test_tools_use_the_same_endpoint_and_error_mapping(self):
        self.provider.base_url = "https://model.invalid/v1/chat/completions/"
        with patch("urllib.request.urlopen", side_effect=error(403)) as send, self.assertRaises(ProviderError) as raised:
            self.provider.chat_with_tools("s", [], [{"type": "function"}])
        self.assertEqual(raised.exception.code, "provider_forbidden")
        self.assertEqual(send.call_args.args[0].full_url, "https://model.invalid/v1/chat/completions")
