"""Responses is the default. These tests never resolve or contact a remote model."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

from literary_ai.config import AppConfig
from literary_ai.provider import OpenAICompatibleProvider
from literary_ai.remote import ProviderError, chat_endpoint, resolve_wire_api


HOST = "https://model.invalid"


def encoded(body):
    return io.BytesIO(json.dumps(body).encode())


def failure(code, detail):
    return urllib.error.HTTPError(HOST, code, "private reason", {}, io.BytesIO(detail.encode()))


def message(*texts):
    return {"type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": t} for t in texts]}


class ModelProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {"LITERARY_AI_AUTH_SECRET": "test", "LITERARY_AI_PROVIDER": "heuristic",
                                      "LITERARY_AI_API_KEY": "stale", "LITERARY_AI_WIRE_API": "chat"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def config(self, text):
        (self.root / ".env").write_text(text, encoding="utf-8")
        return AppConfig.from_root(self.root)

    def test_deepseek_profiles_ignore_obsolete_windows_settings(self):
        for name in ("flash", "pro"):
            cfg = self.config(f"LITERARY_AI_DEFAULT_MODEL=deepseek_{name}\n"
                              "DEEPSEEK_BASE_URL=https://api.deepseek.com\nDEEPSEEK_API_KEY=demo\n"
                              "DEEPSEEK_FLASH_MODEL=flash\nDEEPSEEK_PRO_MODEL=pro\nGPT_API_KEY=other\n")
            self.assertEqual((cfg.provider_name, cfg.llm_model, cfg.llm_api_key, cfg.model_source),
                             ("deepseek", name, "demo", ".env"))
            self.assertEqual(chat_endpoint(cfg.llm_base_url, cfg.llm_wire_api), "https://api.deepseek.com/responses")
            self.assertTrue(cfg.llm_responses_stream)

    def test_profile_never_borrows_credentials_or_silently_changes_model(self):
        with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
            self.config("LITERARY_AI_DEFAULT_MODEL=deepseek_flash\nDEEPSEEK_BASE_URL=https://model.invalid\n"
                        "DEEPSEEK_FLASH_MODEL=flash\nGPT_API_KEY=gpt-key\nLITERARY_AI_API_KEY=old")
        with self.assertRaisesRegex(ValueError, "DEFAULT_MODEL"):
            self.config("LITERARY_AI_DEFAULT_MODEL=unknown")
        self.assertEqual(self.config("LITERARY_AI_DEFAULT_MODEL=heuristic").provider_name, "heuristic")

    def test_gpt_profile_supports_existing_aliases(self):
        for fields in ("GPT_MODEL=gpt-test\nGPT_API_KEY=demo", "GPT_AI_MODEL=gpt-test\nGPT_LITERARY_AI_API_KEY=demo"):
            cfg = self.config("LITERARY_AI_DEFAULT_MODEL=gpt\nGPT_BASE_URL=https://model.invalid/v1\n" + fields)
            self.assertEqual((cfg.llm_model, cfg.llm_api_key, cfg.llm_wire_api), ("gpt-test", "demo", "responses"))

    def test_server_profile_takes_precedence_and_respects_explicit_chat_endpoint(self):
        os.environ.update(LITERARY_AI_DEPLOYMENT_MODE="server", LITERARY_AI_DEFAULT_MODEL="deepseek_pro",
                          DEEPSEEK_API_KEY="server-test", DEEPSEEK_PRO_MODEL="pro",
                          DEEPSEEK_BASE_URL="https://model.invalid/chat/completions")
        cfg = self.config("LITERARY_AI_DEFAULT_MODEL=gpt")
        self.assertEqual((cfg.model_source, cfg.llm_wire_api, cfg.llm_model), ("environment", "chat", "pro"))


class ProtocolConfigTests(unittest.TestCase):
    def test_default_protocol_preserves_prefix_query_and_full_urls(self):
        for base, path in [
            ("", "/v1/responses"), ("/", "/v1/responses"), ("/v1/", "/v1/responses"),
            ("/gateway/api?rev=7", "/gateway/api/responses?rev=7"), ("/responses/", "/responses"),
            ("/v1/responses?rev=1", "/v1/responses?rev=1"),
            ("/chat/completions/", "/chat/completions"),
            ("/v1/chat/completions/?rev=1", "/v1/chat/completions?rev=1"),
        ]:
            with self.subTest(base=base):
                self.assertEqual(chat_endpoint(HOST + base), HOST + path)
        self.assertEqual(chat_endpoint(HOST, "openai_responses"), HOST + "/v1/responses")
        self.assertEqual(chat_endpoint(HOST, "openai_chat"), HOST + "/v1/chat/completions")

    def test_provider_presets_and_explicit_selection(self):
        for provider in ("gpt", "openai", "liangrekui", "openai_compatible", "custom"):
            self.assertEqual(resolve_wire_api(HOST + "/v1", "", provider), "responses")
            self.assertEqual(resolve_wire_api(HOST, " CHAT ", provider), "chat")
        for provider in ("mimo", "deepseek"):
            self.assertEqual(resolve_wire_api(HOST + "/v1", "", provider), "chat")
            self.assertEqual(resolve_wire_api(HOST + "/responses", "", provider), "responses")
            self.assertEqual(resolve_wire_api(HOST, "Responses", provider), "responses")

    def test_local_model_defaults_and_overrides_are_independent_of_environment(self):
        env = {"LITERARY_AI_AUTH_SECRET": "test", "LITERARY_AI_WIRE_API": "chat",
               "LITERARY_AI_REASONING_EFFORT": "high"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            path = Path(tmp) / ".env"
            base = f"LITERARY_AI_BASE_URL={HOST}/v1\nLITERARY_AI_API_KEY=local\nLITERARY_AI_MODEL=custom-model\n"
            path.write_text(base, encoding="utf-8")
            config = AppConfig.from_root(tmp)
            self.assertEqual((config.llm_wire_api, config.llm_reasoning_effort), ("responses", ""))
            path.write_text(base + "LITERARY_AI_WIRE_API=openai_chat\nLITERARY_AI_REASONING_EFFORT=LOW\n", encoding="utf-8")
            config = AppConfig.from_root(tmp)
            self.assertEqual((config.llm_wire_api, config.llm_reasoning_effort), ("chat", "low"))

    def test_protocol_conflicts_fail_before_sending_anything(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"LITERARY_AI_AUTH_SECRET": "test"}, clear=True), \
                patch("urllib.request.urlopen") as send:
            for path, protocol in [("/v1/chat/completions", "responses"), ("/v1/responses", "chat"), ("/v1", "other")]:
                with self.subTest(path=path):
                    (Path(tmp) / ".env").write_text(
                        f"LITERARY_AI_BASE_URL={HOST}{path}\nLITERARY_AI_WIRE_API={protocol}\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "WIRE_API"):
                        AppConfig.from_root(tmp).validate_for_startup()
                    with self.assertRaises(ProviderError):
                        OpenAICompatibleProvider(HOST + path, "key", "writer", {}, wire_api=protocol).chat("s", "p")
            send.assert_not_called()


class ResponsesTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAICompatibleProvider(HOST + "/v1", "test-key", "writer", {})

    def test_plain_text_uses_responses_and_ignores_reasoning_and_commentary(self):
        output = [{"type": "reasoning", "summary": [{"text": "private"}]},
                  {**message("稍等"), "phase": "commentary"}, message("雨", "停了。")]
        with patch("urllib.request.urlopen", return_value=encoded({"status": "completed", "output": output})) as send:
            self.assertEqual(self.provider.chat("续写", "写雨", structured=False), "雨停了。")
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, HOST + "/v1/responses")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(json.loads(request.data), {"instructions": "续写", "model": "writer", "store": False,
                                                   "input": [{"role": "user", "content": "写雨"}]})
        send.assert_called_once()

    def test_both_protocols_identify_the_app_and_redact_client_rejections(self):
        for protocol in ("chat", "responses"):
            provider = OpenAICompatibleProvider(HOST, "private-key", "writer", {}, wire_api=protocol)
            error = failure(403, '{"error":{"message":"User-Agent denied: private-key"}}')
            with self.subTest(protocol=protocol), patch("urllib.request.urlopen", side_effect=error) as send:
                with self.assertRaises(ProviderError) as caught:
                    provider.chat("s", "u", structured=False)
                self.assertEqual(caught.exception.code, "provider_client")
                self.assertIn("User-Agent", str(caught.exception))
                self.assertNotIn("private", str(caught.exception))
                send.assert_called_once()
                request = send.call_args.args[0]
                self.assertRegex(request.get_header("User-agent"), r"^Literary-Reader-AI/\d+\.\d+\.\d+$")
                self.assertEqual(request.get_header("Accept"), "application/json")

    def test_reasoning_effort_only_when_set_and_legacy_url_uses_legacy_body(self):
        for path, answer, effort in [
            ("/v1/responses", {"output_text": "OK"}, {"reasoning": {"effort": "high"}}),
            ("/v1/chat/completions", {"choices": [{"message": {"content": "OK"}}]}, {"reasoning_effort": "high"}),
        ]:
            provider = OpenAICompatibleProvider(HOST + path, "test-key", "writer", {}, reasoning_effort="high")
            with self.subTest(path=path), patch("urllib.request.urlopen", return_value=encoded(answer)) as send:
                self.assertEqual(provider.chat("s", "u", structured=False), "OK")
                request = send.call_args.args[0]
                payload = json.loads(request.data)
                self.assertEqual(request.full_url, HOST + path)
                self.assertEqual({k: v for k, v in payload.items() if k.startswith("reasoning")}, effort)
                self.assertEqual("messages" in payload, path.endswith("completions"))

    def test_json_format_can_retry_once_at_the_same_endpoint_and_still_requires_json(self):
        for status in (400, 422):
            results = [failure(status, "Unsupported parameter: text.format"), encoded({"output_text": '{"ok":true}'})]
            with patch("urllib.request.urlopen", side_effect=results) as send:
                self.assertEqual(self.provider._chat_json("按 JSON 回答", {}), {"ok": True})
                first, second = [call.args[0] for call in send.call_args_list]
                self.assertEqual(first.full_url, second.full_url)
                before = json.loads(first.data)
                self.assertEqual(before.pop("text"), {"format": {"type": "json_object"}})
                self.assertEqual(before, json.loads(second.data))
        with patch("urllib.request.urlopen", return_value=encoded({"output_text": "bad"})), self.assertRaises(ProviderError):
            self.provider._chat_json("请输出 JSON", {})

    def test_no_switch_or_retry_on_forbidden_or_unrelated_errors(self):
        for status in (400, 401, 403, 404, 429):
            detail = "private upstream" if status == 400 else "private upstream: text.format unsupported"
            with self.subTest(status=status), patch("urllib.request.urlopen", side_effect=failure(status, detail)) as send:
                with self.assertRaises(ProviderError) as raised:
                    self.provider._chat_json("private input", {})
                self.assertEqual(raised.exception.upstream_status, status)
                self.assertNotIn("private", str(raised.exception))
                send.assert_called_once()
                self.assertEqual(send.call_args.args[0].full_url, HOST + "/v1/responses")

    def test_refusals_partial_or_malformed_output_are_not_candidates(self):
        for body in [
            {"status": "incomplete", "output": [message("private")]}, {"status": "failed", "output_text": "private"},
            {"output": [{**message("private"), "status": "in_progress"}]}, {"output": [message("private", 3)]},
            {"output": [{**message("private"), "role": "user"}]}, {"output": [message(" ")]},
            {"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "private"}]}]},
            {"output": [{"type": "function_call", "call_id": "id", "name": "test", "arguments": "{}"}]},
            {"output": [{"type": "reasoning"}]}, {"output": [None]}, {"output": []}, {"choices": []},
        ]:
            with self.subTest(body=body), patch("urllib.request.urlopen", return_value=encoded(body)) as send:
                with self.assertRaises(ProviderError) as raised:
                    self.provider.compose_candidate("续写", {})
                self.assertNotIn("private", str(raised.exception))
                send.assert_called_once()

    def test_malformed_tool_call_never_invokes_executor(self):
        tool = {"type": "function", "function": {"name": "list_objects"}}
        executor = Mock()
        for cid, args in [("", "{}"), ("call_a", "[1]"), ("call_a", "not-json")]:
            item = {"type": "function_call", "name": "list_objects", "call_id": cid, "arguments": args}
            with patch("urllib.request.urlopen", return_value=encoded({"output": [item]})), self.assertRaises(ProviderError):
                self.provider.chat_with_tools("plan", [], [tool], executor)
        executor.assert_not_called()


class ResponsesStreamTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAICompatibleProvider(HOST, "test-key", "writer", {}, provider_name="liangrekui")

    def test_auto_selection_override_and_chat_compatibility(self):
        for host, provider, protocol, override, expected in [
            (HOST, "liangrekui", "responses", None, True),
            ("https://api.liangrekui.com/v1", "openai_compatible", "responses", None, True),
            ("https://api.liangrekui.com.invalid/v1", "openai_compatible", "responses", None, False),
            (HOST, "openai_compatible", "responses", True, True),
            (HOST, "liangrekui", "responses", False, False),
            (HOST, "liangrekui", "chat", True, False),
        ]:
            client = OpenAICompatibleProvider(host, "test-key", "writer", {}, provider_name=provider,
                                              wire_api=protocol, responses_stream=override)
            # Also exercise a gateway that ignores the stream flag and returns normal JSON.
            body = {"output_text": "OK"} if protocol == "responses" else {"choices": [{"message": {"content": "OK"}}]}
            with self.subTest(provider=provider, override=override), patch("urllib.request.urlopen", return_value=encoded(body)) as send:
                self.assertEqual(client.chat("s", "u", structured=False), "OK")
                send.assert_called_once()
                req = send.call_args.args[0]
                self.assertIs(json.loads(req.data).get("stream", False), expected)
                self.assertEqual(req.get_header("Accept"), "text/event-stream" if expected else "application/json")

    def test_stream_override_shares_model_config_source(self):
        env = {"LITERARY_AI_AUTH_SECRET": "test", "LITERARY_AI_RESPONSES_STREAM": "false",
               "LITERARY_AI_PROVIDER": "openai_compatible"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            path = Path(tmp) / ".env"
            for value, expected in [("auto", None), ("", None), ("true", True), ("false", False)]:
                path.write_text(f"LITERARY_AI_PROVIDER=liangrekui\nLITERARY_AI_RESPONSES_STREAM={value}\n", encoding="utf-8")
                self.assertIs(AppConfig.from_root(tmp).llm_responses_stream, expected)
            path.write_text("LITERARY_AI_RESPONSES_STREAM=typo\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "RESPONSES_STREAM"):
                AppConfig.from_root(tmp)
            os.environ["LITERARY_AI_DEPLOYMENT_MODE"] = "server"
            self.assertFalse(AppConfig.from_root(tmp).llm_responses_stream)

    def test_authoritative_completion_ignores_duplicate_deltas_and_heartbeat(self):
        output = [message("雾散了。")]
        raw = (': heartbeat\r\n\r\ndata: {"type":"response.output_text.delta","delta":"雾散了。"}\r\n\r\n'
               'event: response.completed\r\ndata: {"response":\r\n'
               'data: ' + json.dumps({"status": "completed", "output": output}, ensure_ascii=False) + '}\r\n\r\n'
               'data: [DONE]\r\n\r\n')
        for header in (True, False):
            stream = io.BytesIO(raw.encode())
            if header:
                stream.headers = {"Content-Type": "text/event-stream; charset=utf-8"}
            with self.subTest(header=header), patch("urllib.request.urlopen", return_value=stream) as send:
                self.assertEqual(self.provider.compose_candidate("续写", {}), "雾散了。")
                send.assert_called_once()

    def test_partial_failed_and_malformed_streams_never_return_partial_text_or_retry(self):
        prefix = b'data: {"type":"response.output_text.delta","delta":"private"}\n\n'
        for final, code in [
            (b'', 'truncated'), (b'data: [DONE]', 'truncated'),
            (b'data: {"type":"response.incomplete"}', 'truncated'),
            (b'data: {"type":"response.failed","response":{"error":"private"}}', 'stream'),
            (b'event: error\ndata: {"message":"private"}', 'stream'),
            (b'data: {"type":"response.refusal.done"}', 'refused'),
            (b'data: {"type":"response.completed","response":{"status":"incomplete","output_text":"private"}}', 'truncated'),
            (b'data: {"type":"response.completed"}', 'response'), (b'data: invalid-private', 'response'),
        ]:
            with self.subTest(final=final), patch("urllib.request.urlopen", return_value=io.BytesIO(prefix + final)) as send:
                with self.assertRaises(ProviderError) as raised:
                    self.provider.compose_candidate("续写", {})
                self.assertEqual(raised.exception.code, "provider_" + code)
                self.assertNotIn("private", str(raised.exception))
                send.assert_called_once()

    def test_no_agent_execution_until_stream_completes(self):
        item = {"type": "function_call", "name": "list_objects", "call_id": "call_1", "arguments": "{}"}
        event = {"type": "response.output_item.done", "item": item, "output_index": 0}
        stream = io.BytesIO(("data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n").encode())
        tool = {"type": "function", "function": {"name": "list_objects"}}
        executor = Mock()
        with patch("urllib.request.urlopen", return_value=stream), self.assertRaises(ProviderError):
            self.provider.chat_with_tools("plan", [], [tool], executor)
        executor.assert_not_called()
