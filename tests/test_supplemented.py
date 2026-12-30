"""补充版新增测试：drafts 路由、画像 pending、.env、示例 Vault、Agent 护栏。"""
from __future__ import annotations

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from literary_ai.agent.loop import AgentLoop, AgentPlan
from literary_ai.config import AppConfig, load_dotenv
from literary_ai.memory import MemoryRepository
from literary_ai.models import LiteraryProfile
from literary_ai.provider import OpenAICompatibleProvider
from literary_ai.server import run_server

ROOT = Path(__file__).resolve().parents[1]


class FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def tool_call_response(name: str = "list_objects") -> dict:
    return {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "function": {"name": name, "arguments": json.dumps({"object_type": "character"})},
                        }
                    ],
                },
            }
        ]
    }


class DotenvTests(unittest.TestCase):
    def test_project_model_wins_locally_but_not_in_server_mode(self) -> None:
        env = {
            "LITERARY_AI_PROVIDER": "mimo",
            "LITERARY_AI_BASE_URL": "https://deployment.invalid/v1",
            "LITERARY_AI_API_KEY": "deployment-key",
            "LITERARY_AI_MODEL": "deployment-model",
            "LITERARY_AI_WIRE_API": "openai_chat",
            "LITERARY_AI_REASONING_EFFORT": "medium",
            "LITERARY_AI_APP_PASSWORD": "deployment-password",
            "LITERARY_AI_AUTH_SECRET": "deployment-secret",
            "LITERARY_AI_VAULT_DIR": "demo-vault",
            "LITERARY_AI_DATA_DIR": "demo-data",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            root = Path(tmp)
            (root / ".env").write_text(
                "LITERARY_AI_PROVIDER=openai_compatible\n"
                "LITERARY_AI_BASE_URL=https://project.invalid/v1\n"
                "LITERARY_AI_API_KEY=project-key\n"
                "LITERARY_AI_MODEL=project-model\n"
                "LITERARY_AI_VAULT_DIR=vault\nLITERARY_AI_DATA_DIR=data\n"
                "LITERARY_AI_APP_PASSWORD=file-password\nLITERARY_AI_AUTH_SECRET=file-secret\n",
                encoding="utf-8-sig",
            )
            local = AppConfig.from_root(root)
            self.assertEqual(local.model_source, ".env")
            self.assertEqual((local.llm_wire_api, local.llm_reasoning_effort), ("responses", ""))
            self.assertEqual((local.provider_name, local.llm_base_url, local.llm_api_key, local.llm_model),
                             ("openai_compatible", "https://project.invalid/v1", "project-key", "project-model"))
            self.assertEqual(local.vault_dir, (root / "demo-vault").resolve())
            self.assertEqual(local.data_dir, (root / "demo-data").resolve())
            self.assertEqual((local.app_password, local.auth_secret), ("deployment-password", "deployment-secret"))
            self.assertEqual(os.environ["LITERARY_AI_API_KEY"], "deployment-key")

            os.environ["LITERARY_AI_DEPLOYMENT_MODE"] = "server"
            server = AppConfig.from_root(root)
            self.assertEqual(server.model_source, "environment")
            self.assertEqual((server.llm_wire_api, server.llm_reasoning_effort), ("chat", "medium"))
            self.assertEqual((server.provider_name, server.llm_base_url, server.llm_api_key, server.llm_model),
                             ("mimo", "https://deployment.invalid/v1", "deployment-key", "deployment-model"))

    def test_partial_model_settings_never_mix_address_and_key(self) -> None:
        env = {"LITERARY_AI_API_KEY": "old-key", "LITERARY_AI_AUTH_SECRET": "test-secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            root = Path(tmp)
            (root / ".env").write_text(
                "LITERARY_AI_BASE_URL=https://project.invalid/v1\nLITERARY_AI_MODEL=new-model\n",
                encoding="utf-8",
            )
            self.assertIsNone(AppConfig.from_root(root).llm_api_key)
            self.assertNotIn("LITERARY_AI_BASE_URL", os.environ)
            os.environ["LITERARY_AI_DEPLOYMENT_MODE"] = "server"
            self.assertIsNone(AppConfig.from_root(root).llm_base_url)

    def test_local_env_only_and_explicit_offline_project(self) -> None:
        env = {"LITERARY_AI_MODEL": "old-model", "LITERARY_AI_AUTH_SECRET": "test-secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            root = Path(tmp)
            self.assertEqual(AppConfig.from_root(root).llm_model, "old-model")
            (root / ".env").write_text("LITERARY_AI_PROVIDER=heuristic\n", encoding="utf-8")
            offline = AppConfig.from_root(root)
            self.assertEqual(offline.provider_name, "heuristic")
            self.assertIsNone(offline.llm_model)

    def test_relative_storage_paths_are_resolved_from_app_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            root.mkdir()
            env = {
                "LITERARY_AI_VAULT_DIR": "private-vault",
                "LITERARY_AI_DATA_DIR": "runtime/data",
                "LITERARY_AI_SESSION_FILE": "runtime/sessions/state.json",
                "LITERARY_AI_AUTH_SECRET": "test-secret",
            }
            with patch.dict(os.environ, env, clear=False):
                config = AppConfig.from_root(root)

            self.assertEqual(config.vault_dir, (root / "private-vault").resolve())
            self.assertEqual(config.data_dir, (root / "runtime/data").resolve())
            self.assertEqual(config.session_file, (root / "runtime/sessions/state.json").resolve())
            self.assertEqual(config.logs_dir, (root / "runtime/data/logs").resolve())

    def test_load_dotenv_injects_without_overriding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "# comment\nexport LITERARY_AI_TEST_NEW=from-file\n"
                'LITERARY_AI_TEST_QUOTED="quoted value"\n'
                "LITERARY_AI_TEST_EXISTING=from-file\nnot-a-pair\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"LITERARY_AI_TEST_EXISTING": "from-env"}, clear=False):
                os.environ.pop("LITERARY_AI_TEST_NEW", None)
                os.environ.pop("LITERARY_AI_TEST_QUOTED", None)
                injected = load_dotenv(env_file)
                self.assertEqual(os.environ["LITERARY_AI_TEST_NEW"], "from-file")
                self.assertEqual(os.environ["LITERARY_AI_TEST_QUOTED"], "quoted value")
                self.assertEqual(os.environ["LITERARY_AI_TEST_EXISTING"], "from-env")
                self.assertNotIn("LITERARY_AI_TEST_EXISTING", injected)
                os.environ.pop("LITERARY_AI_TEST_NEW", None)
                os.environ.pop("LITERARY_AI_TEST_QUOTED", None)

    def test_load_dotenv_missing_file_is_noop(self) -> None:
        self.assertEqual(load_dotenv(ROOT / "does-not-exist.env"), {})


class PendingProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo = MemoryRepository(Path(self.temp_dir.name) / "vault")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _profile(self) -> LiteraryProfile:
        return LiteraryProfile(
            preferences=["克制留白"],
            anti_preferences=[],
            sensitivity_points=[],
            emotional_tones=[],
            author_refs=[],
            response_patterns=[],
            confidence=0.7,
            updated_at="2026-12-24",
        )

    def test_stage_profile_update_has_single_frontmatter_and_accepts(self) -> None:
        path = self.repo.stage_profile_update(self._profile(), "session-1")
        raw = path.read_text(encoding="utf-8")
        self.assertEqual(raw.count("\n---\n"), 1, raw)
        pending = self.repo.list_pending_profiles()
        self.assertEqual(len(pending), 1)
        self.assertTrue(any("克制留白" in line for line in pending[0]["preview"]))
        accepted = self.repo.accept_pending_profile(path.name)
        self.assertEqual(accepted.preferences, ["克制留白"])
        self.assertEqual(accepted.updated_at, "2026-12-24")
        self.assertEqual(self.repo.list_pending_profiles(), [])

    def test_reject_pending_profile_removes_it(self) -> None:
        path = self.repo.stage_profile_update(self._profile(), "session-2")
        self.repo.reject_pending_profile(path.name)
        self.assertEqual(self.repo.list_pending_profiles(), [])


class DemoVaultTests(unittest.TestCase):
    def test_demo_vault_loads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            shutil.copytree(ROOT / "examples" / "demo-vault", vault)
            repo = MemoryRepository(vault)
            projects = repo.list_projects()
            self.assertEqual([p.project_id for p in projects], ["demo-harbor"])
            context = repo.load_project_context("demo-harbor")
            self.assertIn("林潮", context.characters)
            self.assertIn("沈雾", context.characters)
            self.assertTrue(context.relations)
            self.assertTrue(context.outline_notes)
            chapters = repo.list_draft_chapters("demo-harbor")
            self.assertEqual([c.chapter_number for c in chapters], [1, 2, 3])
            self.assertIn("雾", repo.get_draft_chapter("demo-harbor", 1).content)
            self.assertEqual(len(repo.list_pending_profiles()), 1)


class AgentGuardrailTests(unittest.TestCase):
    def test_plan_steps_are_capped(self) -> None:
        plan = AgentPlan.from_dict(
            {"summary": "s", "steps": [{"goal": f"step-{i}"} for i in range(9)]}
        )
        self.assertEqual(len(plan.steps), 5)
        self.assertEqual(plan.steps[-1].goal, "step-4")

    def test_empty_final_reply_falls_back_to_step_outputs(self) -> None:
        class FakeProvider:
            prompts = {"agent_planner": "", "agent_executor": "", "agent_reflector": ""}

            def _chat_json(self, prompt, payload):
                if "step_outputs" in payload:
                    return {"passed": True, "issues": [], "retry_hint": "", "final_reply": ""}
                return {"summary": "计划摘要", "steps": [{"goal": "读角色", "suggested_tools": [], "success_criteria": ""}]}

            def chat_with_tools(self, **kwargs):
                return "角色已读完", []

        class FakeRegistry:
            def to_openai_tools(self):
                return []

            def execute(self, name, args, ctx):
                return {}

        loop = AgentLoop(
            provider=FakeProvider(),  # type: ignore[arg-type]
            registry=FakeRegistry(),  # type: ignore[arg-type]
            tool_ctx=None,  # type: ignore[arg-type]
            prompts=FakeProvider.prompts,
        )
        result = loop.run("帮我看看角色")
        self.assertIn("角色已读完", result.review.final_reply)

    def _provider(self) -> OpenAICompatibleProvider:
        return OpenAICompatibleProvider(
            base_url="https://example.invalid/v1",
            api_key="test-key",
            model="test-model",
            wire_api="chat",
            prompts={},
        )

    def test_tool_round_limit_returns_partial_result(self) -> None:
        provider = self._provider()
        with patch(
            "urllib.request.urlopen",
            side_effect=lambda req, timeout=0: FakeHTTPResponse(tool_call_response()),
        ):
            reply, trace = provider.chat_with_tools(
                system_prompt="s",
                messages=[{"role": "user", "content": "hi"}],
                tools=[{"type": "function", "function": {"name": "list_objects"}}],
                tool_executor=lambda name, args: {"count": 2},
                max_steps=2,
            )
        self.assertTrue(reply)
        self.assertIn("上限", reply)
        self.assertEqual(len(trace), 2)

    def test_tool_exception_is_fed_back_not_raised(self) -> None:
        provider = self._provider()
        responses = [
            tool_call_response(),
            {"choices": [{"finish_reason": "stop", "message": {"content": "工具失败后已降级回答"}}]},
        ]
        with patch(
            "urllib.request.urlopen",
            side_effect=lambda req, timeout=0: FakeHTTPResponse(responses.pop(0)),
        ):
            def boom(name, args):
                raise KeyError("missing object")

            reply, trace = provider.chat_with_tools(
                system_prompt="s",
                messages=[{"role": "user", "content": "hi"}],
                tools=[{"type": "function", "function": {"name": "list_objects"}}],
                tool_executor=boom,
                max_steps=3,
            )
        self.assertEqual(reply, "工具失败后已降级回答")
        self.assertIn("tool_failed", trace[0]["result"]["error"])


class DraftHttpTests(unittest.TestCase):
    """回归：GET /api/projects/{id}/drafts 曾因缺尾斜杠落到项目详情路由。"""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        shutil.copytree(ROOT / "examples" / "demo-vault", self.root / "vault")
        shutil.copytree(ROOT / "prompts", self.root / "prompts")
        shutil.copytree(ROOT / "src", self.root / "src")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = int(sock.getsockname()[1])
        data_dir = self.root / "data"
        config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=data_dir,
            logs_dir=data_dir / "logs",
            session_file=data_dir / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            host="127.0.0.1",
            port=self.port,
            provider_name="heuristic",
        )
        thread = threading.Thread(target=run_server, args=(config, "127.0.0.1", self.port), daemon=True)
        thread.start()
        time.sleep(0.6)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _request(self, method: str, path: str, payload: dict | None = None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_draft_crud_over_http(self) -> None:
        status, listing = self._request("GET", "/api/projects/demo-harbor/drafts")
        self.assertEqual(status, 200)
        self.assertEqual([c["chapter_number"] for c in listing["chapters"]], [1, 2, 3])

        status, created = self._request(
            "POST", "/api/projects/demo-harbor/drafts", {"title": "第四章 雾散"}
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["chapter_number"], 4)

        status, saved = self._request(
            "PUT",
            "/api/projects/demo-harbor/drafts/4",
            {"title": "第四章 雾散", "content": "雾散的时候，渡轮鸣了一声笛。"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(saved["ok"])

        status, chapter = self._request("GET", "/api/projects/demo-harbor/drafts/4")
        self.assertEqual(status, 200)
        self.assertIn("渡轮", chapter["content"])

        status, deleted = self._request("DELETE", "/api/projects/demo-harbor/drafts/4")
        self.assertEqual(status, 200)
        self.assertTrue(deleted["ok"])

        _, listing = self._request("GET", "/api/projects/demo-harbor/drafts")
        self.assertEqual([c["chapter_number"] for c in listing["chapters"]], [1, 2, 3])

    def test_pending_profile_over_http(self) -> None:
        status, payload = self._request("GET", "/api/profile/pending")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["pending"]), 1)
        filename = payload["pending"][0]["filename"]
        status, result = self._request("POST", f"/api/profile/pending/{filename}/reject", {})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        _, payload = self._request("GET", "/api/profile/pending")
        self.assertEqual(payload["pending"], [])


if __name__ == "__main__":
    unittest.main()
