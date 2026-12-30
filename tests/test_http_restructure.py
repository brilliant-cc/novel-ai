from __future__ import annotations

import io
import json
from http.cookiejar import CookieJar
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from literary_ai.config import AppConfig
from literary_ai.server import run_server


class _WorkspaceHTTPCase(unittest.TestCase):
    model_config = {"provider_name": "heuristic"}

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        source = Path(__file__).parents[1]
        shutil.copytree(source / "examples" / "demo-vault", self.root / "vault")
        shutil.copytree(source / "prompts", self.root / "prompts")
        shutil.copytree(source / "src", self.root / "src")
        self.port = self._free_port()
        data = self.root / "data"
        self.config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=data,
            logs_dir=data / "logs",
            session_file=data / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            host="127.0.0.1",
            port=self.port,
            **self.model_config,
            app_password="test-password",
            auth_secret="test-secret",
        )
        threading.Thread(target=run_server, args=(self.config, "127.0.0.1", self.port), daemon=True).start()
        time.sleep(0.5)
        self.base = f"http://127.0.0.1:{self.port}"
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        status, login = self.request("POST", "/auth/login", {"password": "test-password"})
        self.assertEqual(status, 200)
        self.assertTrue(login["authenticated"])
        self.csrf_token = login["csrf_token"]

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _free_port(self) -> int:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def request(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json"}
        if method in {"POST", "PUT", "DELETE"} and getattr(self, "csrf_token", None):
            headers["X-CSRF-Token"] = self.csrf_token
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read().decode("utf-8"))
                return error.code, body
            finally:
                error.close()


class RemoteHTTPTests(_WorkspaceHTTPCase):
    model_config = {
        "provider_name": "openai_compatible", "llm_base_url": "https://model.invalid", "llm_wire_api": "chat",
        "llm_api_key": "private-upstream-key", "llm_model": "test-writer", "model_source": ".env",
    }

    def test_manual_model_check_only_sends_fixed_messages_and_has_no_writes(self):
        path = "/api/model/test"
        before = self.request("GET", "/api/workspace/demo-harbor")[1]
        forbidden = urllib.error.HTTPError("https://model.invalid", 403, "private-upstream-key", {}, io.BytesIO(
            b'{"error":{"code":"model_not_allowed","message":"private-upstream-key"}}'))
        success = io.BytesIO(b'{"choices":[{"message":{"content":"private-reply"}}]}')
        with patch("urllib.request.urlopen", side_effect=[forbidden, success]) as send:
            with self.assertLogs("literary_ai.server", level="WARNING") as logs:
                status, result = self.request("POST", path, {})
            self.assertEqual((status, result["error"]), (502, "provider_model"))
            self.assertIn("403", result["message"])
            self.assertNotIn("private", str(logs.output) + str(result))
            self.assertEqual(send.call_count, 1)
            self.assertTrue(self.request("GET", "/auth/status")[1]["authenticated"])
            status, result = self.request("POST", path, {"content": "private text", "project_id": "demo-harbor"})
            self.assertEqual(status, 200)
            self.assertTrue(result["ok"])
            self.assertNotIn("private", str(result))
            self.assertEqual(send.call_count, 2)
            for call in send.call_args_list:
                request = call.args[0]
                self.assertEqual(request.full_url, "https://model.invalid/v1/chat/completions")
                self.assertEqual(json.loads(request.data), {"model": "test-writer", "messages": [
                    {"role": "system", "content": "这是连接测试。"}, {"role": "user", "content": "请只回复 OK。"},
                ]})
        after = self.request("GET", "/api/workspace/demo-harbor")[1]
        for section in ("drafts", "candidates", "sessions"):
            self.assertEqual(before[section], after[section])

    def test_model_check_requires_login_and_csrf_before_model_call(self):
        with patch("urllib.request.urlopen") as send:
            self.csrf_token = None
            status, result = self.request("POST", "/api/model/test", {})
            self.assertEqual((status, result["error"]), (403, "csrf_failed"))
            self.opener = urllib.request.build_opener()
            self.assertEqual(self.request("POST", "/api/model/test", {})[0], 401)
            send.assert_not_called()

    def test_failed_generation_preserves_login_and_draft_then_retry_requires_review(self):
        project = "/api/projects/demo-harbor"
        _, original = self.request("GET", project + "/drafts/3")
        _, before = self.request("GET", "/api/workspace/demo-harbor")
        self.assertEqual((before["model"], before["model_source"]), ("test-writer", ".env"))
        self.assertNotIn("private-upstream-key", json.dumps(before))
        task = {"chapter_number": 3, "content": "回忆过往"}
        failure = urllib.error.HTTPError("https://model.invalid", 401, "private-upstream-key", {},
                                         io.BytesIO(b"private-upstream-key"))
        response = {"choices": [{"message": {"content": "雨停了。"}}]}
        with patch("urllib.request.urlopen", side_effect=[failure, io.BytesIO(json.dumps(response).encode())]) as send:
            with self.assertLogs("literary_ai.server", level="WARNING") as logs:
                status, rejected = self.request("POST", project + "/generation/task", task)
            self.assertEqual((status, rejected["error"]), (502, "provider_auth"))
            self.assertIn("401", rejected["message"])
            self.assertNotIn("private-upstream-key", str(rejected) + str(logs.output))
            self.assertTrue(self.request("GET", "/auth/status")[1]["authenticated"])
            self.assertEqual(self.request("GET", "/api/workspace/demo-harbor")[1]["candidates"], before["candidates"])
            status, candidate = self.request("POST", project + "/generation/task", task)
            self.assertEqual(send.call_count, 2)
        self.assertEqual((status, candidate["status"], candidate["content"]), (201, "pending", "雨停了。"))
        self.assertEqual(self.request("GET", project + "/drafts/3")[1], original)
        apply = f"/api/candidates/{candidate['candidate_id']}/apply"
        self.assertEqual(self.request("POST", apply, {"content": "修改后的续文"})[0], 200)
        self.assertEqual(self.request("GET", project + "/drafts/3")[1]["content"], original["content"] + "\n\n修改后的续文")


class ResponsesHTTPTests(_WorkspaceHTTPCase):
    model_config = {
        "provider_name": "liangrekui", "llm_base_url": "https://model.invalid/v1",
        "llm_api_key": "private-key", "llm_model": "test-writer", "model_source": ".env",
    }

    @staticmethod
    def stream(*events):
        data = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
        result = io.BytesIO(data.encode())
        result.headers = {"Content-Type": "text/event-stream; charset=utf-8"}
        return result

    @classmethod
    def reply(cls, text):
        if isinstance(text, dict):
            text = json.dumps(text)
        body = {"status": "completed", "output": [{"type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": text}]}]}
        return cls.stream({"type": "response.output_text.delta", "delta": text},
                          {"type": "response.completed", "response": body})

    def test_model_check_explains_400_without_echoing_raw_error_or_retrying(self):
        failure = urllib.error.HTTPError("https://model.invalid", 400, "private-key", {}, io.BytesIO(
            b'{"error":{"type":"invalid_request_error","message":"Input must be a list: private-key"}}'))
        with patch("urllib.request.urlopen", side_effect=failure) as send:
            with self.assertLogs("literary_ai.server", level="WARNING") as logs:
                status, result = self.request("POST", "/api/model/test", {})
            send.assert_called_once()
        self.assertEqual((status, result["error"]), (502, "provider_parameter"))
        self.assertIn("HTTP 400", result["message"])
        self.assertIn("input", result["message"])
        self.assertNotIn("private", str(result) + str(logs.output))
        self.assertTrue(self.request("GET", "/auth/status")[1]["authenticated"])

    def test_model_test_writing_and_discussion_share_one_protocol(self):
        path = "/api/projects/demo-harbor"
        _, before = self.request("GET", "/api/workspace/demo-harbor")
        self.assertEqual((before["provider"], before["model"], before["wire_api"]), ("liangrekui", "test-writer", "responses"))
        self.assertTrue(before["responses_stream"])
        self.assertNotIn("private-key", str(before))
        original = self.request("GET", path + "/drafts/3")[1]
        task = {"chapter_number": 3, "content": "写一场夜雨"}
        results = [self.reply("OK"), self.stream({"type": "response.output_text.delta", "delta": "partial"}),
                   self.reply("雨水从窗角滑落。"), self.reply({"assistant_reply": "先写码头。", "lightweight_signals": []})]
        with patch("urllib.request.urlopen", side_effect=results) as send:
            self.assertEqual(self.request("POST", "/api/model/test", task)[0], 200)
            with self.assertLogs("literary_ai.server", level="WARNING"):
                status, error = self.request("POST", path + "/generation/task", task)
            self.assertEqual((status, error["error"]), (502, "provider_truncated"))
            after = self.request("GET", "/api/workspace/demo-harbor")[1]
            for section in ("drafts", "candidates", "sessions"):
                self.assertEqual(before[section], after[section])
            status, candidate = self.request("POST", path + "/generation/task", task)
            self.assertEqual((status, candidate["status"], candidate["content"]), (201, "pending", "雨水从窗角滑落。"))
            self.assertEqual(self.request("GET", path + "/drafts/3")[1], original)
            status, reply = self.request("POST", "/api/chat/message", {
                "project_id": "demo-harbor", "task_type": "project_discussion", "content": "先写哪里？"})
            self.assertEqual((status, reply["session"]["messages"][-1]["content"]), (200, "先写码头。"))
        requests = [call.args[0] for call in send.call_args_list]
        self.assertEqual([req.full_url for req in requests], ["https://model.invalid/v1/responses"] * 4)
        check, _, write, discuss = [json.loads(req.data) for req in requests]
        self.assertTrue(all(req.get_header("Accept") == "text/event-stream" for req in requests))
        self.assertTrue(all(json.loads(req.data)["stream"] for req in requests))
        self.assertEqual(check, {"model": "test-writer", "store": False, "stream": True, "instructions": "这是连接测试。",
                                 "input": [{"role": "user", "content": "请只回复 OK。"}]})
        self.assertNotIn("text", write)
        self.assertIn("写一场夜雨", write["input"][0]["content"])
        self.assertEqual(discuss["text"], {"format": {"type": "json_object"}})

    def test_agent_replays_reasoning_and_returns_tools_by_call_id_without_persisting_raw_items(self):
        items = [{"type": "reasoning", "id": "rs_001", "encrypted_content": "private-item", "summary": []},
                 {"type": "function_call", "name": "list_objects", "id": "fc_002", "call_id": "call_003",
                  "arguments": json.dumps({"object_type": "character"})}]
        answers = [self.reply({"steps": [{"goal": "查询角色"}], "summary": "角色检查"}),
                   self.stream({"type": "response.output_item.done", "output_index": 0, "item": items[0]},
                               {"type": "response.output_item.done", "output_index": 1, "item": items[1]},
                               {"type": "response.completed", "response": {"status": "completed", "output": []}}),
                   self.reply("已核对人物。"), self.reply({"passed": True, "final_reply": "角色检查完成。"})]
        with patch("urllib.request.urlopen", side_effect=answers) as send:
            status, reply = self.request("POST", "/api/chat/message", {
                "mode": "agent", "project_id": "demo-harbor", "content": "检查角色"})
        self.assertEqual(status, 200, reply)
        self.assertTrue(reply["session"]["session_id"])
        self.assertEqual(reply["candidate"]["content"], "角色检查完成。")
        self.assertNotIn("private-item", str(reply))
        self.assertNotIn("private-item", self.config.session_file.read_text(encoding="utf-8"))
        for call in send.call_args_list:
            self.assertEqual(call.args[0].full_url, "https://model.invalid/v1/responses")
        plan, first, second, review = [json.loads(call.args[0].data) for call in send.call_args_list]
        for payload in (plan, first, second, review):
            self.assertFalse(payload["store"])
            self.assertTrue(payload["stream"])
            self.assertNotIn("messages", payload)
        self.assertEqual(plan["text"]["format"], review["text"]["format"])
        self.assertIn("reasoning.encrypted_content", first["include"])
        tool = next(tool for tool in first["tools"] if tool["name"] == "list_objects")
        self.assertEqual((tool["type"], tool["parameters"]["type"], tool["strict"]), ("function", "object", False))
        self.assertNotIn("function", tool)
        self.assertEqual(second["input"][:-1], first["input"] + items)
        result = second["input"][-1]
        self.assertEqual((result["type"], result["call_id"]), ("function_call_output", "call_003"))
        self.assertGreater(json.loads(result["output"])["count"], 0)


class RestructureHTTPTests(_WorkspaceHTTPCase):
    def test_offline_model_check_makes_no_request(self):
        with patch("urllib.request.urlopen") as send:
            status, result = self.request("POST", "/api/model/test", {})
        self.assertEqual((status, result["error"]), (400, "model_unavailable"))
        send.assert_not_called()

    def test_http_planning_candidate_and_migration_flow(self) -> None:
        status, overview = self.request("GET", "/api/workspace/demo-harbor")
        self.assertEqual(status, 200)
        self.assertEqual(overview["project"]["project_id"], "demo-harbor")

        status, preview = self.request("POST", "/api/projects/demo-harbor/migration/preview", {})
        self.assertEqual(status, 200)
        self.assertTrue(preview["proposed"])
        self.assertFalse((self.root / "vault" / "projects" / "demo-harbor" / "plans").exists())
        status, applied = self.request("POST", "/api/projects/demo-harbor/migration/apply", {"preview_id": preview["preview_id"]})
        self.assertEqual(status, 200)
        self.assertTrue(applied["created"])

        _, volume = self.request("POST", "/api/projects/demo-harbor/plans", {"kind": "volume", "title": "第一卷"})
        _, chapter = self.request("POST", "/api/projects/demo-harbor/plans", {"kind": "chapter", "title": "第一章", "parent_id": volume["plan_id"], "chapter_number": 1})
        _, scene = self.request("POST", "/api/projects/demo-harbor/plans", {"kind": "scene", "title": "邮局相遇", "parent_id": chapter["plan_id"]})
        status, listing = self.request("GET", "/api/projects/demo-harbor/plans")
        self.assertEqual(status, 200)
        self.assertTrue(any(item["plan_id"] == scene["plan_id"] for item in listing["plans"]))

        status, draft = self.request("GET", "/api/projects/demo-harbor/drafts/1")
        self.assertEqual(status, 200)
        original = draft["content"]
        status, candidate = self.request("POST", "/api/projects/demo-harbor/generation/scene", {"prompt": "让两人只谈工作，不解释旧事", "scene_plan_id": scene["plan_id"], "chapter_number": 1})
        self.assertEqual(status, 201)
        self.assertEqual(candidate["status"], "pending")
        status, _ = self.request("PUT", f"/api/candidates/{candidate['candidate_id']}", {"content": "候选场景正文"})
        self.assertEqual(status, 200)
        status, accepted = self.request("POST", f"/api/candidates/{candidate['candidate_id']}/apply", {"chapter_number": 1, "revision": draft["revision"]})
        self.assertEqual(status, 200)
        self.assertEqual(accepted["status"], "accepted")
        _, saved = self.request("GET", "/api/projects/demo-harbor/drafts/1")
        self.assertTrue(saved["content"].startswith(original))
        self.assertIn("候选场景正文", saved["content"])

        status, discussion = self.request("POST", "/api/chat/message", {"project_id": "demo-harbor", "task_type": "project_discussion", "content": "讨论开头应该先呈现冲突还是先写气氛？"})
        self.assertEqual(status, 200)
        self.assertIn("session", discussion)
        self.assertNotIn("candidate", discussion)

    def test_scene_candidate_can_be_generated_without_a_plan(self) -> None:
        status, candidate = self.request(
            "POST",
            "/api/projects/demo-harbor/generation/scene",
            {"prompt": "写一个简短的雨夜重逢场景", "chapter_number": 1},
        )
        self.assertEqual(status, 201)
        self.assertEqual(candidate["status"], "pending")
        self.assertIsNone(candidate.get("scene_plan_id"))
        self.assertEqual(candidate.get("chapter_number"), 1)

    def test_new_project_prompt_to_first_chapter_only_after_confirmation(self) -> None:
        status, book = self.request("POST", "/api/projects", {"title": "新作品"})
        self.assertEqual(status, 201)
        pid = book["project_id"]
        path = f"/api/projects/{pid}"
        vault = self.root / "vault"
        original = {p: p.read_bytes() for p in vault.rglob("*.md")}
        status, candidate = self.request("POST", path + "/generation/task", {"content": "写一个雨夜的开头"})
        self.assertEqual(status, 201)
        self.assertIsNone(candidate["chapter_number"])
        self.assertEqual(candidate["status"], "pending")
        apply = f"/api/candidates/{candidate['candidate_id']}/apply"
        self.assertEqual(self.request("POST", apply, {"content": "  "})[0], 400)
        self.assertEqual(self.request("POST", apply, {"project_id": "demo-harbor"})[0], 409)
        self.assertEqual({p: p.read_bytes() for p in vault.rglob("*.md")}, original)

        status, result = self.request("POST", apply, {"content": "雨停了。"})
        self.assertEqual(status, 200)
        self.assertEqual((result["status"], result["chapter_number"]), ("accepted", 1))
        self.assertEqual(self.request("POST", apply, {"content": "再次点击"})[1], result)
        _, draft = self.request("GET", path + "/drafts/1")
        self.assertEqual((draft["title"], draft["content"], draft["word_count"]), ("第一章", "雨停了。", 3))
        self.assertEqual([p for p in vault.rglob("*.md") if p not in original],
                         [vault / "drafts" / pid / "chapter-1.md"])
        self.assertTrue(all(p.read_bytes() == raw for p, raw in original.items()))
        _, overview = self.request("GET", f"/api/workspace/{pid}")
        self.assertEqual(overview["recent_chapter"], 1)
        self.assertEqual(overview["plans"], [])
        self.assertEqual(overview["stats"]["pending"], 0)

        _, more = self.request("POST", path + "/generation/task", {"prompt": "继续"})
        self.assertEqual(more["chapter_number"], 1)
        self.assertEqual(self.request("POST", f"/api/candidates/{more['candidate_id']}/apply", {})[0], 200)
        _, continued = self.request("GET", path + "/drafts/1")
        self.assertEqual(continued["content"], "雨停了。\n\n" + more["content"])

    def test_demo_quick_write_uses_recent_then_keeps_reviewed_target(self) -> None:
        path = "/api/projects/demo-harbor"
        _, first = self.request("GET", path + "/drafts/1")
        status, _ = self.request("PUT", path + "/drafts/1", {**first, "content": "最近保存的原文"})
        self.assertEqual(status, 200)
        _, overview = self.request("GET", "/api/workspace/demo-harbor")
        self.assertEqual(overview["recent_chapter"], 1)
        status, candidate = self.request("POST", path + "/generation/task", {"prompt": "继续写"})
        self.assertEqual(status, 201)
        self.assertEqual(candidate["chapter_number"], 1)
        _, second = self.request("GET", path + "/drafts/2")
        self.request("PUT", path + "/drafts/2", {**second, "content": "另一章的新内容"})
        apply = f"/api/candidates/{candidate['candidate_id']}/apply"
        self.assertEqual(self.request("POST", apply, {"chapter_number": 2})[0], 409)
        self.assertEqual(self.request("POST", apply, {"content": "续文"})[0], 200)
        self.assertEqual(self.request("GET", path + "/drafts/1")[1]["content"], "最近保存的原文\n\n续文")
        self.assertEqual(self.request("GET", path + "/drafts/2")[1]["content"], "另一章的新内容")

    def test_password_auth_blocks_api_until_login_and_allows_static_shell(self) -> None:
        with urllib.request.urlopen(self.base + "/", timeout=10) as response:
            self.assertEqual(response.status, 200)
        request = urllib.request.Request(self.base + "/api/projects")
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=10)
        error = raised.exception
        try:
            self.assertEqual(error.code, 401)
            payload = json.loads(error.read().decode("utf-8"))
        finally:
            error.close()
        self.assertEqual(payload["error"], "unauthorized")
        self.assertIn("message", payload)
        status, authenticated = self.request("GET", "/auth/status")
        self.assertEqual(status, 200)
        self.assertTrue(authenticated["authenticated"])

    def test_http_agent_error_has_stable_shape(self) -> None:
        status, payload = self.request("POST", "/api/chat/message", {"mode": "agent", "content": "测试 Agent"})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "agent_unavailable")
        self.assertTrue(payload["message"])


if __name__ == "__main__":
    unittest.main()
