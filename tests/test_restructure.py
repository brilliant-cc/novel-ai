from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literary_ai.config import AppConfig
from literary_ai.storage import WorkspaceError
from literary_ai.workflows import LiteraryAIApp


class RestructureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        shutil.copytree(Path(__file__).parents[1] / "examples" / "demo-vault", self.root / "vault")
        shutil.copytree(Path(__file__).parents[1] / "prompts", self.root / "prompts")
        self.config = AppConfig(self.root, self.root / "vault", self.root / "data", self.root / "data" / "logs",
                                self.root / "data" / "sessions.json", self.root / "prompts",
                                self.root / "src" / "literary_ai" / "web", provider_name="heuristic")
        self.app = LiteraryAIApp(self.config)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_migration_preview_is_read_only_and_apply_preserves_legacy(self) -> None:
        old_path = self.root / "vault" / "projects" / "demo-harbor" / "outline" / "outline-main.md"
        before = old_path.read_bytes()
        preview = self.app.planning.migrate("demo-harbor")
        self.assertTrue(preview["proposed"])
        self.assertFalse((self.root / "vault" / "projects" / "demo-harbor" / "plans").exists())
        applied = self.app.planning.migrate("demo-harbor", apply=True, preview_id=preview["preview_id"])
        self.assertTrue(applied["created"])
        self.assertEqual(old_path.read_bytes(), before)
        self.assertTrue((self.root / "vault" / "projects" / "demo-harbor" / "plans").exists())

    def test_plan_parent_and_draft_binding_are_validated(self) -> None:
        chapter = self.app.planning.save("demo-harbor", {"kind": "chapter", "title": "计划第一章", "chapter_number": 1})
        scene = self.app.planning.save("demo-harbor", {"kind": "scene", "title": "邮局相遇", "parent_id": chapter["plan_id"]})
        self.assertEqual(scene["parent_id"], chapter["plan_id"])
        with self.assertRaises(WorkspaceError) as raised:
            self.app.planning.save("demo-harbor", {"kind": "scene", "title": "错误场景", "parent_id": "missing"})
        self.assertEqual(raised.exception.code, "invalid_parent")

    def test_scene_candidate_is_reviewed_then_appended_without_overwrite(self) -> None:
        chapter = self.app.planning.save("demo-harbor", {"kind": "chapter", "title": "计划第一章", "chapter_number": 1})
        scene = self.app.planning.save("demo-harbor", {"kind": "scene", "title": "邮局相遇", "summary": "保留信封伏笔", "parent_id": chapter["plan_id"]})
        original = self.app.memory.get_draft_chapter("demo-harbor", 1).content
        candidate = self.app.candidates.generate("demo-harbor", {
            "operation": "generate", "prompt": "让两人只谈工作，不解释旧事",
            "scene_plan_id": scene["plan_id"], "chapter_number": 1,
        })
        self.assertEqual(candidate["status"], "pending")
        self.assertEqual(self.app.memory.get_draft_chapter("demo-harbor", 1).content, original)
        self.app.candidates.handle(candidate["candidate_id"], "edit", {"content": "候选场景正文"})
        revision = self.app.memory.draft_snapshot("demo-harbor", 1)["revision"]
        accepted = self.app.candidates.handle(candidate["candidate_id"], "apply", {"chapter_number": 1, "revision": revision})
        self.assertEqual(accepted["status"], "accepted")
        content = self.app.memory.get_draft_chapter("demo-harbor", 1).content
        self.assertTrue(content.startswith(original))
        self.assertIn("候选场景正文", content)
        again = self.app.candidates.handle(candidate["candidate_id"], "apply", {"chapter_number": 1, "revision": revision})
        self.assertEqual(again["status"], "accepted")
        self.assertEqual(self.app.memory.get_draft_chapter("demo-harbor", 1).content.count("候选场景正文"), 1)

    def test_first_chapter_rejection_and_concurrent_creation(self) -> None:
        pid = self.app.memory.create_project("未开篇").project_id
        service = self.app.candidates
        rejected = service.generate(pid, {"prompt": "第一次"})
        service.handle(rejected["candidate_id"], "reject", {})
        self.assertEqual(self.app.memory.list_draft_chapters(pid), [])
        pending = service.generate(pid, {"prompt": "第二次"})
        existing = self.app.memory.create_draft_chapter(pid, "手工开篇")
        with self.assertRaises(WorkspaceError) as error:
            service.handle(pending["candidate_id"], "apply", {})
        self.assertEqual(error.exception.code, "draft_changed")
        self.assertEqual(self.app.memory.get_draft_chapter(pid, existing.chapter_number).content, "")
        self.assertEqual(service.handle(pending["candidate_id"], "get", {})["status"], "pending")

    def test_interrupted_first_publication_can_be_retried_once(self) -> None:
        pid = self.app.memory.create_project("中断恢复").project_id
        key = self.app.candidates.generate(pid, {"prompt": "开头"})["candidate_id"]
        from literary_ai.storage import atomic_write

        def fail_first_draft(path, text, **kwargs):
            if path.suffix == ".md":
                raise OSError("interrupted")
            atomic_write(path, text, **kwargs)

        with patch("literary_ai.candidates.atomic_write", side_effect=fail_first_draft), self.assertRaises(OSError):
            self.app.candidates.handle(key, "apply", {"content": "只出现一次"})
        restarted = LiteraryAIApp(self.config)
        self.assertEqual(restarted.memory.list_draft_chapters(pid), [])
        restarted.candidates.handle(key, "apply", {})
        restarted.candidates.handle(key, "apply", {})
        self.assertEqual(restarted.memory.draft_snapshot(pid, 1)["content"], "只出现一次")

    def test_quick_write_checks_generation_revision_and_plan_binding(self) -> None:
        pid = "demo-harbor"
        chapter = self.app.planning.save(pid, {"kind": "chapter", "title": "初遇", "chapter_number": 2})
        candidate = self.app.candidates.generate(pid, {"chapter_plan_id": chapter["plan_id"], "prompt": "续写"})
        self.assertIsNone(candidate["scene_plan_id"])
        self.assertEqual(candidate["chapter_number"], 2)
        key = candidate["candidate_id"]
        self.app.memory.save_draft_chapter(pid, 2, "改名", "外部编辑")
        with self.assertRaises(WorkspaceError) as error:
            self.app.candidates.handle(key, "apply", {})
        self.assertEqual(error.exception.code, "draft_changed")
        latest = self.app.memory.draft_snapshot(pid, 2)
        self.assertEqual(latest["content"], "外部编辑")
        self.app.planning.save(pid, {"chapter_number": 1}, chapter["plan_id"])
        with self.assertRaises(WorkspaceError) as error:
            self.app.candidates.handle(key, "apply", {"revision": latest["revision"]})
        self.assertEqual(error.exception.code, "binding_changed")

    def test_draft_revision_conflict_blocks_stale_write(self) -> None:
        snapshot = self.app.memory.draft_snapshot("demo-harbor", 1)
        self.app.memory.save_draft_chapter("demo-harbor", 1, snapshot["title"], "外部修改", snapshot["revision"])
        with self.assertRaises(WorkspaceError) as raised:
            self.app.memory.save_draft_chapter("demo-harbor", 1, snapshot["title"], "旧页面覆盖", snapshot["revision"])
        self.assertEqual(raised.exception.code, "draft_changed")


if __name__ == "__main__":
    unittest.main()
