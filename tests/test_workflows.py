from __future__ import annotations

import io
import json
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
from literary_ai.models import ArchivePolicy, ChatMessage, ChatSession
from literary_ai.server import run_server
from literary_ai.workflows import LiteraryAIApp


def build_fixture_root() -> Path:
    return Path(__file__).resolve().parents[1]


def copy_fixture_vault(source_root: Path, dest: Path) -> None:
    """优先用仓库 vault/，干净克隆没有真实 vault 时回退到脱敏示例 Vault。"""
    vault = source_root / "vault"
    if not vault.is_dir():
        vault = source_root / "examples" / "demo-vault"
    shutil.copytree(vault, dest)
    # 示例 Vault 带一条待审阅候选画像供演示；旧测试按干净状态断言，夹具里清掉。
    for pending in (dest / "profile" / "pending").glob("profile-*.md"):
        pending.unlink()


class FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        source_root = build_fixture_root()
        copy_fixture_vault(source_root, self.root / "vault")
        shutil.copytree(source_root / "prompts", self.root / "prompts")
        shutil.copytree(source_root / "src", self.root / "src")
        self.data_dir = self.root / "data"
        self.config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=self.data_dir,
            logs_dir=self.data_dir / "logs",
            session_file=self.data_dir / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            provider_name="mimo",
            llm_base_url="https://token-plan-cn.xiaomimimo.com/v1",
        )
        self.app = LiteraryAIApp(self.config)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_reader_prefers_restrained_text(self) -> None:
        result = self.app.analyze_text("她没接他的话，只把窗帘拉严了一点。")
        self.assertEqual(result.data["alignment"], "对齐")
        self.assertIn("克制", result.data["literary_texture"])

    def test_editor_returns_three_versions(self) -> None:
        result = self.app.rewrite_text("他说没事，把杯子放回桌上。")
        versions = result.data["rewrite_versions"]
        self.assertEqual(len(versions), 3)
        self.assertEqual({item["label"] for item in versions}, {"克制版", "留白版", "张力强化版"})

    def test_default_mimo_falls_back_to_heuristic_without_credentials(self) -> None:
        self.assertEqual(self.app.provider_runtime.configured_provider, "mimo")
        self.assertTrue(self.app.provider_runtime.used_fallback)
        self.assertEqual(self.app.provider_runtime.active_provider, "heuristic")
        self.assertEqual(self.app.provider_runtime.runtime_mode, "fallback")

    def test_session_persistence_survives_restart(self) -> None:
        response = self.app.sessions.send_message("我喜欢那种留白很多、情绪不说破的段落。")
        session_id = response.session.session_id
        restarted = LiteraryAIApp(self.config)
        loaded = restarted.sessions.get_session(session_id)
        self.assertEqual(loaded.messages[0].content, "我喜欢那种留白很多、情绪不说破的段落。")

    def test_session_store_loads_empty_utf8_bom_file(self) -> None:
        bom_payload = b"\xef\xbb\xbf{\n  \"sessions\": []\n}\n"
        self.config.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.config.session_file.write_bytes(bom_payload)

        restarted = LiteraryAIApp(self.config)

        self.assertEqual(restarted.sessions.list_sessions(), [])

    def test_session_persistence_survives_restart_with_utf8_bom_file(self) -> None:
        session = ChatSession(
            session_id="bom-session",
            title="带 BOM 的会话",
            archive_policy=ArchivePolicy(),
            messages=[
                ChatMessage(
                    role="user",
                    content="这是一条带 BOM 状态文件里的消息。",
                    input_type="literature_chat",
                    mode="reader",
                )
            ],
        )
        bom_payload = ("\ufeff" + json.dumps({"sessions": [session.to_dict()]}, ensure_ascii=False, indent=2)).encode("utf-8")
        self.config.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.config.session_file.write_bytes(bom_payload)

        restarted = LiteraryAIApp(self.config)
        loaded = restarted.sessions.get_session("bom-session")

        self.assertEqual(loaded.title, "带 BOM 的会话")
        self.assertEqual(loaded.messages[0].content, "这是一条带 BOM 状态文件里的消息。")

    def test_load_profile_returns_empty_default_when_profile_file_is_missing(self) -> None:
        for profile_path in (
            self.config.vault_dir / "profile" / "literary_profile.md",
            self.config.vault_dir / "profile" / "author_profile.md",
        ):
            if profile_path.exists():
                profile_path.unlink()

        profile = self.app.memory.load_profile()

        self.assertEqual(profile.preferences, [])
        self.assertEqual(profile.anti_preferences, [])
        self.assertEqual(profile.confidence, 0.0)
        self.assertEqual(profile.updated_at, "")

    def test_close_session_recreates_profile_file_after_clean_start(self) -> None:
        for profile_path in (
            self.config.vault_dir / "profile" / "literary_profile.md",
            self.config.vault_dir / "profile" / "author_profile.md",
        ):
            if profile_path.exists():
                profile_path.unlink()

        response = self.app.sessions.send_message("我喜欢留白和关系张力。")
        closed = self.app.sessions.close_session(response.session.session_id)

        self.assertTrue(closed.latest_vault_write.success)
        self.assertTrue((self.config.vault_dir / "profile" / "memory_reviews.md").exists())

        # 新流程：归档时不自动写主画像，而是落到 profile/pending/ 待审阅
        pending = self.app.memory.list_pending_profiles()
        self.assertEqual(len(pending), 1)
        self.assertFalse((self.config.vault_dir / "profile" / "author_profile.md").exists())

        # 接受候选画像后，主画像才生成
        self.app.memory.accept_pending_profile(pending[0]["filename"])
        self.assertTrue((self.config.vault_dir / "profile" / "author_profile.md").exists())
        profile = self.app.memory.load_profile()
        self.assertIn("留白", profile.preferences)
        self.assertGreater(profile.confidence, 0.0)
        self.assertEqual(self.app.memory.list_pending_profiles(), [])

    def test_close_session_writes_vault_but_runtime_state_stays_in_data(self) -> None:
        response = self.app.sessions.send_message("她没接他的话，只把窗帘拉严了一点。", input_type="text_fragment", allow_rewrite=True)
        closed = self.app.sessions.close_session(response.session.session_id)
        self.assertTrue(closed.latest_vault_write.success)
        self.assertTrue(self.config.session_file.exists())
        self.assertFalse((self.config.vault_dir / "sessions.json").exists())

    def test_create_project_and_load_context(self) -> None:
        project = self.app.memory.create_project(
            title="雾港",
            concept="一个关于失联多年后重逢的故事。",
            style_goal="克制、留白、慢热关系张力",
            current_stage="准备第一章重逢场景",
        )

        loaded = self.app.memory.get_project(project.project_id)
        context = self.app.memory.load_project_context(project.project_id)

        self.assertEqual(loaded.title, "雾港")
        self.assertEqual(context.project.style_goal, "克制、留白、慢热关系张力")
        self.assertTrue((self.config.vault_dir / "projects" / project.project_id / "project.md").exists())
        self.assertTrue((self.config.vault_dir / "projects" / project.project_id / "relations").exists())
        self.assertTrue((self.config.vault_dir / "projects" / project.project_id / "chapters").exists())

    def test_project_aware_session_archives_into_project_directory(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")

        response = self.app.sessions.send_message(
            "写一段两个人重逢后都不肯先提旧事的场景。",
            input_type="writing_block",
            mode="editor",
            task_type="generate_scene",
            project_id=project.project_id,
            goal="重逢场景起稿",
            constraints=["更克制", "不要说破"],
        )
        closed = self.app.sessions.close_session(response.session.session_id)

        self.assertTrue(closed.latest_vault_write.success)
        self.assertEqual(closed.project_id, project.project_id)
        self.assertTrue((self.config.vault_dir / "projects" / project.project_id / "scenes" / f"{closed.session_id}.md").exists())
        objects = self.app.memory.list_object_notes(project.project_id)
        self.assertTrue(any(item.object_type == "scene" for item in objects))
        self.assertTrue(any(item.object_type == "review" for item in objects))
        refreshed = self.app.memory.get_project(project.project_id)
        self.assertIn("本轮目标：重逢场景起稿", refreshed.recent_focus)

    def test_project_discussion_reply_is_writer_facing_and_skips_evidence(self) -> None:
        response = self.app.sessions.send_message(
            "我想先聊这部小说的开局，要不要一开始就让两个人重逢。",
            task_type="project_discussion",
            goal="确定第一章开局",
            constraints=["不要解释太满", "先有关系张力"],
        )

        self.assertIn("作品讨论模式", response.assistant_message.content)
        self.assertIn("不会拿去更新画像", response.assistant_message.content)
        self.assertEqual(response.session.messages[0].evidence_candidates, [])

    def test_project_discussion_uses_prior_turn_history(self) -> None:
        first = self.app.sessions.send_message(
            "这个故事先定成多年后重逢，地点在港口，开局不要先解释过去发生了什么。",
            task_type="project_discussion",
            goal="确定第一章开局",
            constraints=["不要解释太满", "先有关系张力"],
        )
        second = self.app.sessions.send_message(
            "那第二场我该不该马上把旧事挑明？",
            task_type="project_discussion",
            session_id=first.session.session_id,
            goal="确定第一章开局",
            constraints=["不要解释太满", "先有关系张力"],
        )

        self.assertIn("前面已经聊到", second.assistant_message.content)
        self.assertTrue(any(keyword in second.assistant_message.content for keyword in ("多年后重逢", "港口", "不要先解释过去")))

    def test_project_discussion_without_project_archives_into_inbox_and_does_not_touch_profile(self) -> None:
        author_profile = self.config.vault_dir / "profile" / "author_profile.md"
        literary_profile = self.config.vault_dir / "profile" / "literary_profile.md"
        before_author = author_profile.read_text(encoding="utf-8") if author_profile.exists() else ""
        before_literary = literary_profile.read_text(encoding="utf-8") if literary_profile.exists() else ""

        response = self.app.sessions.send_message(
            "先聊一个还没定名的故事设定，重点想找开局入口。",
            task_type="project_discussion",
            goal="讨论开局入口",
            constraints=["更悬疑", "不要解释太满"],
        )
        closed = self.app.sessions.close_session(response.session.session_id)

        self.assertTrue(closed.latest_vault_write.success)
        self.assertTrue((self.config.vault_dir / "inbox" / f"discussion-{closed.session_id}.md").exists())
        self.assertFalse((self.config.vault_dir / "evidence" / f"{time.strftime('%Y-%m-%d')}-{closed.session_id}.md").exists())
        self.assertEqual(closed.latest_digest.pending_understandings, [])
        self.assertIsNone(closed.latest_digest.profile_update)
        self.assertEqual(author_profile.read_text(encoding="utf-8") if author_profile.exists() else "", before_author)
        self.assertEqual(literary_profile.read_text(encoding="utf-8") if literary_profile.exists() else "", before_literary)

    def test_project_discussion_with_project_archives_into_project_notes(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        response = self.app.sessions.send_message(
            "想聊《雾港》的第一章开局，是先重逢还是先铺码头日常。",
            task_type="project_discussion",
            project_id=project.project_id,
            goal="确定第一章开局",
        )
        closed = self.app.sessions.close_session(response.session.session_id)

        note_path = self.config.vault_dir / "projects" / project.project_id / "notes" / f"discussion-{closed.session_id}.md"
        self.assertTrue(note_path.exists())
        raw = note_path.read_text(encoding="utf-8")
        self.assertIn("## 候选方案", raw)
        self.assertIn("## 下一步问题", raw)
        self.assertIn("[[雾港]]", raw)

    def test_project_discussion_generates_outline_draft_and_requirements(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        response = self.app.sessions.send_message(
            "我要先把这部小说的大纲和开局聊清楚，希望第一章先有重逢，不要解释太满。",
            task_type="project_discussion",
            project_id=project.project_id,
            goal="确定大纲和开局",
            constraints=["不要解释太满", "先有重逢"],
            target_object_type="auto",
        )
        closed = self.app.sessions.close_session(response.session.session_id)

        self.assertTrue(closed.latest_vault_write.success)
        self.assertTrue(closed.latest_digest.discussion_requirements)
        self.assertTrue(closed.latest_digest.discussion_object_drafts)
        self.assertTrue(any(item["object_type"] in {"outline", "chapter"} for item in closed.latest_digest.discussion_object_drafts))

    def test_discussion_draft_references_existing_object_without_overwrite(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        outline = self.app.memory.create_object_note(project.project_id, "outline", "总纲", "原始总纲")
        original_path = self.config.vault_dir / "projects" / project.project_id / "outline" / f"{outline.object_id}.md"
        original_raw = original_path.read_text(encoding="utf-8")

        response = self.app.sessions.send_message(
            "我想基于现有总纲讨论一个更收束的开局方案。",
            task_type="project_discussion",
            project_id=project.project_id,
            goal="收束开局",
            target_object_type="outline",
            target_object_id=outline.object_id,
        )
        closed = self.app.sessions.close_session(response.session.session_id)

        self.assertEqual(original_raw, original_path.read_text(encoding="utf-8"))
        self.assertTrue(closed.latest_digest.discussion_object_drafts)
        draft = closed.latest_digest.discussion_object_drafts[0]
        draft_path = self.config.vault_dir / "projects" / project.project_id / "outline" / f"{draft['object_id']}.md"
        self.assertTrue(draft_path.exists())
        self.assertIn(f"来源对象：[[{outline.title}]]", draft_path.read_text(encoding="utf-8"))

    def test_generation_context_can_be_built_from_selected_objects(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        character = self.app.memory.create_object_note(project.project_id, "character", "林潮", "不把话说满")
        context = self.app.memory.build_generation_context(
            project.project_id,
            context_sources=["selected_objects"],
            context_object_ids=[character.object_id],
        )

        self.assertEqual(context.selected_sources, ["selected_objects"])
        self.assertEqual(context.selected_objects[0]["title"], "林潮")

    def test_create_object_note_writes_frontmatter_and_links(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        character = self.app.memory.create_object_note(project.project_id, "character", "林潮", "她习惯不把话说满。")
        relation = self.app.memory.create_object_note(
            project.project_id,
            "relation",
            "林潮与周屿",
            "两个人多年后重逢，谁都不肯先提旧事。",
            linked_object_ids=[character.object_id],
        )

        raw = (self.config.vault_dir / "projects" / project.project_id / "relations" / f"{relation.object_id}.md").read_text(encoding="utf-8")

        self.assertIn("id:", raw)
        self.assertIn("[[雾港]]", raw)
        self.assertIn("linked_object_ids:", raw)
        self.assertIn("[[林潮]]", raw)
        self.assertIn("## 当前状态", raw)
        self.assertIn("## 张力来源", raw)

    def test_relation_backfills_character_networks(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        character_a = self.app.memory.create_object_note(project.project_id, "character", "林潮", "她习惯不把话说满。")
        character_b = self.app.memory.create_object_note(project.project_id, "character", "周屿", "他说话总留半句。")

        relation = self.app.memory.create_object_note(
            project.project_id,
            "relation",
            "林潮与周屿",
            "两个人多年后重逢，谁都不肯先提旧事。",
            linked_object_ids=[character_a.object_id, character_b.object_id],
        )

        refreshed_a = self.app.memory.get_object_note(project.project_id, "character", character_a.object_id)
        refreshed_b = self.app.memory.get_object_note(project.project_id, "character", character_b.object_id)
        refreshed_relation = self.app.memory.get_object_note(project.project_id, "relation", relation.object_id)

        self.assertTrue(any("[[周屿]]" in item and "[[林潮与周屿]]" in item for item in refreshed_a.template_fields["关系网络"]))
        self.assertTrue(any("[[林潮]]" in item and "[[林潮与周屿]]" in item for item in refreshed_b.template_fields["关系网络"]))
        self.assertIn("[[林潮]]", refreshed_relation.template_fields["关系双方"])
        self.assertIn("[[周屿]]", refreshed_relation.template_fields["关系双方"])

    def test_scene_backfills_chapter_and_relation(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        chapter = self.app.memory.create_object_note(project.project_id, "chapter", "第一章：重逢", "码头夜里重逢。")
        relation = self.app.memory.create_object_note(project.project_id, "relation", "林潮与周屿", "旧人重逢。")

        scene = self.app.memory.create_object_note(
            project.project_id,
            "scene",
            "码头夜谈",
            "两个人在码头试探着说话。",
            linked_object_ids=[chapter.object_id, relation.object_id],
        )

        refreshed_chapter = self.app.memory.get_object_note(project.project_id, "chapter", chapter.object_id)
        refreshed_relation = self.app.memory.get_object_note(project.project_id, "relation", relation.object_id)
        refreshed_scene = self.app.memory.get_object_note(project.project_id, "scene", scene.object_id)

        self.assertIn("[[第一章：重逢]]", refreshed_scene.template_fields["关联章节"])
        self.assertIn("[[林潮与周屿]]", refreshed_scene.template_fields["关联关系"])
        self.assertIn("[[码头夜谈]]", refreshed_chapter.template_fields["关联场景"])
        self.assertIn("[[码头夜谈]]", refreshed_relation.template_fields["关键场景"])

    def test_object_auto_link_dedupes_repeated_save(self) -> None:
        project = self.app.memory.create_project(title="雾港", style_goal="克制关系流")
        character_a = self.app.memory.create_object_note(project.project_id, "character", "林潮", "她习惯不把话说满。")
        character_b = self.app.memory.create_object_note(project.project_id, "character", "周屿", "他说话总留半句。")
        relation = self.app.memory.create_object_note(
            project.project_id,
            "relation",
            "林潮与周屿",
            "两个人多年后重逢，谁都不肯先提旧事。",
            linked_object_ids=[character_a.object_id, character_b.object_id],
        )

        relation_again = self.app.memory.get_object_note(project.project_id, "relation", relation.object_id)
        self.app.memory.save_object_note(relation_again)

        refreshed_a = self.app.memory.get_object_note(project.project_id, "character", character_a.object_id)
        matches = [item for item in refreshed_a.template_fields["关系网络"] if "[[林潮与周屿]]" in item]
        self.assertEqual(len(matches), 1)

    def test_memory_review_can_be_confirmed_and_revised(self) -> None:
        response = self.app.sessions.send_message("我最近更想写那种情绪压着不说破的关系。")
        self.app.sessions.close_session(response.session.session_id)

        bundle = self.app.memory.load_profile_bundle()
        pending = bundle["pending_understandings"]

        self.assertTrue(pending)
        first = pending[0]
        confirmed = self.app.memory.review_memory_record(first["review_id"], "confirm")
        self.assertEqual(confirmed.status, "confirmed")

        second = self.app.memory.append_memory_reviews(["待确认：这类理解只适用于某个作品"], "manual-session", "fog-harbor")[0]
        revised = self.app.memory.review_memory_record(second.review_id, "revise", "这条理解只适用于《雾港》。")
        self.assertEqual(revised.status, "revised")
        self.assertEqual(revised.revised_note, "这条理解只适用于《雾港》。")

    def test_profile_bundle_returns_compact_deduped_summary(self) -> None:
        profile = self.app.memory.load_profile()
        profile.preferences = ["克制表达", "克制表达", "留白"]
        profile.narrative_preferences = ["留白"]
        profile.anti_preferences = ["强解释", "强解释"]
        profile.relationship_patterns = []
        profile.preferred_themes = []
        profile.writing_weaknesses = []
        profile.rewrite_preferences = ["克制版", "克制版"]
        self.app.memory.save_profile(profile)
        self.app.memory.append_memory_reviews(
            ["待确认：你最近更偏好“克制表达”", "待确认：你最近更偏好“克制表达”", "待确认：你最近更偏好“留白”"],
            "session-a",
            None,
        )

        bundle = self.app.memory.load_profile_bundle()

        self.assertEqual(bundle["core_preferences"], ["克制表达", "留白"])
        self.assertEqual(bundle["core_anti_preferences"], ["强解释"])
        self.assertEqual(bundle["core_style_signals"], ["克制版"])
        self.assertLessEqual(len(bundle["recent_pending_understandings"]), 2)

    def test_frontend_chinese_copy_is_readable(self) -> None:
        html = (self.config.static_dir / "index.html").read_text(encoding="utf-8")
        js = (self.config.static_dir / "app.js").read_text(encoding="utf-8")
        for phrase in ("小说创作工作台", "快速创作", "正文", "作品资料", "结构规划（可选）", "资料与归档", "Obsidian Vault", "简单三步"):
            self.assertIn(phrase, html)
        for phrase in ("/api/workspace/", "/api/candidates/", "draft_editor", "Agent 需要远程模型", "targetDraft.revision", "正文有未保存修改"):
            self.assertIn(phrase, js)



class OpenAICompatibleProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        source_root = build_fixture_root()
        copy_fixture_vault(source_root, self.root / "vault")
        shutil.copytree(source_root / "prompts", self.root / "prompts")
        shutil.copytree(source_root / "src", self.root / "src")
        self.data_dir = self.root / "data"
        self.config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=self.data_dir,
            logs_dir=self.data_dir / "logs",
            session_file=self.data_dir / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            provider_name="mimo",
            llm_base_url="https://token-plan-cn.xiaomimimo.com/v1",
            llm_api_key="test-key",
            llm_model="mimo-test-model",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_remote_provider_is_selected_when_configured(self) -> None:
        app = LiteraryAIApp(self.config)
        self.assertFalse(app.provider_runtime.used_fallback)
        self.assertEqual(app.provider_runtime.active_provider, "mimo")
        self.assertEqual(app.provider_runtime.runtime_mode, "remote")

    def test_remote_provider_handles_all_workflows(self) -> None:
        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "emotion_core": "克制背后的失落",
                                    "literary_texture": "克制 / 关系张力",
                                    "alignment": "对齐",
                                    "subtext": "两人都在回避真正要说的话。",
                                    "deviation_points": ["片段略短"],
                                    "evidence_based_profile_signals": ["偏好动作承载情绪"],
                                    "summary": "这段文字与当前画像较为贴合。",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "rewrite_versions": [
                                        {
                                            "label": "克制版",
                                            "rewrite_text": "她没说话，只把窗帘又拉紧了一点。",
                                            "what_changed": "弱化了情绪说明。",
                                            "what_preserved": "保留人物动作和关系状态。",
                                            "risk_note": "语气更冷。",
                                        },
                                        {
                                            "label": "留白版",
                                            "rewrite_text": "她把窗帘拉严了一点，没接那句话。",
                                            "what_changed": "把解释留空。",
                                            "what_preserved": "保留了原始场景。",
                                            "risk_note": "信息更隐。",
                                        },
                                        {
                                            "label": "张力强化版",
                                            "rewrite_text": "她没接话，只把窗帘拉严了一点，像是把什么也一起隔开了。",
                                            "what_changed": "增加了关系压力感。",
                                            "what_preserved": "没有改动事件事实。",
                                            "risk_note": "语义张力更强。",
                                        },
                                    ],
                                    "summary": "已给出三版改写。",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "assistant_reply": "这段让我先注意到动作里的克制，它不像在解释，更像在遮掩。",
                                    "lightweight_signals": ["动作承载情绪", "关系张力可感"],
                                    "profile_signals": ["偏好留白推进情绪"],
                                    "evidence_candidates": [
                                        {
                                            "evidence_id": "CANDIDATE-001",
                                            "input_type": "text_fragment",
                                            "stance": "like",
                                            "tags": ["克制表达", "留白"],
                                            "trigger_text": "她没接他的话，只把窗帘拉严了一点。",
                                            "reason": "用户输入片段明显呈现克制与留白取向。",
                                            "created_at": "2026-05-20",
                                            "session_id": None,
                                            "weight": "high",
                                        }
                                    ],
                                    "summary": "已提炼当前输入里的审美信号。",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "stable_preferences": ["克制表达", "关系张力"],
                                    "emerging_preferences": ["留白"],
                                    "conflicts": [],
                                    "anti_preferences": ["强解释"],
                                    "confidence_notes": ["近期证据较集中。"],
                                    "summary": "画像建议可以继续保持克制与张力导向。",
                                    "narrative_preferences": ["留白叙事"],
                                    "relationship_patterns": ["关系拉扯"],
                                    "preferred_themes": ["重逢"],
                                    "writing_weaknesses": ["强解释"],
                                    "rewrite_preferences": ["克制版"],
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
        ]

        def fake_urlopen(request: urllib.request.Request, timeout: int = 60) -> FakeHTTPResponse:
            return FakeHTTPResponse(responses.pop(0))

        app = LiteraryAIApp(self.config)
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            analyze = app.analyze_text("她没接他的话，只把窗帘拉严了一点。")
            rewrite = app.rewrite_text("她没接他的话，只把窗帘拉严了一点。")
            chat = app.sessions.send_message("她没接他的话，只把窗帘拉严了一点。", input_type="text_fragment")
            refresh = app.refresh_profile()

        self.assertEqual(analyze.data["alignment"], "对齐")
        self.assertEqual(len(rewrite.data["rewrite_versions"]), 3)
        self.assertIn("克制", chat.assistant_message.content)
        self.assertIn("留白", refresh.data["emerging_preferences"])

    def test_remote_provider_invalid_json_raises_clear_error(self) -> None:
        payload = {"choices": [{"message": {"content": "not json"}}]}

        app = LiteraryAIApp(self.config)
        with patch("urllib.request.urlopen", return_value=FakeHTTPResponse(payload)):
            with self.assertRaises(RuntimeError) as ctx:
                app.analyze_text("她没接他的话，只把窗帘拉严了一点。")
        self.assertIn("无法解析的 JSON", str(ctx.exception))

    def test_remote_provider_network_failure_raises_clear_error(self) -> None:
        app = LiteraryAIApp(self.config)
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("network down")):
            with self.assertRaises(RuntimeError) as ctx:
                app.analyze_text("她没接他的话，只把窗帘拉严了一点。")
        self.assertIn("云模型请求失败", str(ctx.exception))

    def test_remote_provider_includes_conversation_history_for_project_discussion(self) -> None:
        captured_bodies: list[dict] = []
        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "assistant_reply": "先把多年后重逢这条线定住。",
                                    "lightweight_signals": ["承接前文讨论"],
                                    "profile_signals": [],
                                    "evidence_candidates": [],
                                    "summary": "已按作品讨论模式承接前文。",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "assistant_reply": "顺着前面定下的多年后重逢和港口场景，第二场先不要把旧事挑明。",
                                    "lightweight_signals": ["承接前文讨论"],
                                    "profile_signals": [],
                                    "evidence_candidates": [],
                                    "summary": "已按作品讨论模式承接前文。",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
        ]

        def fake_urlopen(request: urllib.request.Request, timeout: int = 60) -> FakeHTTPResponse:
            captured_bodies.append(json.loads(request.data.decode("utf-8")))
            return FakeHTTPResponse(responses.pop(0))

        app = LiteraryAIApp(self.config)
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            first = app.sessions.send_message(
                "这个故事先定成多年后重逢，地点在港口。",
                task_type="project_discussion",
                goal="确定第一章开局",
            )
            second = app.sessions.send_message(
                "第二场要不要马上挑明旧事？",
                task_type="project_discussion",
                session_id=first.session.session_id,
                goal="确定第一章开局",
            )

        second_payload = json.loads(captured_bodies[1]["messages"][1]["content"])
        self.assertEqual(second_payload["task_type"], "project_discussion")
        self.assertGreaterEqual(len(second_payload["recent_conversation"]), 2)
        self.assertEqual(second_payload["recent_conversation"][0]["role"], "user")
        self.assertIn("多年后重逢", second.assistant_message.content)


class ServerLocalModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        source_root = build_fixture_root()
        copy_fixture_vault(source_root, self.root / "vault")
        shutil.copytree(source_root / "prompts", self.root / "prompts")
        shutil.copytree(source_root / "src", self.root / "src")
        self.data_dir = self.root / "data"
        self.port = self._get_free_port()
        self.config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=self.data_dir,
            logs_dir=self.data_dir / "logs",
            session_file=self.data_dir / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            host="127.0.0.1",
            port=self.port,
            provider_name="heuristic",
        )
        self.thread = threading.Thread(target=run_server, args=(self.config, "127.0.0.1", self.port), daemon=True)
        self.thread.start()
        time.sleep(1.0)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_profile_access_works_without_login(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/profile/current", timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertIn("profile", payload)
        self.assertIn("preferences", payload["profile"])

    def test_agent_mode_without_remote_provider_returns_clear_client_error(self) -> None:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/chat/message",
            data=json.dumps({"content": "测试 Agent", "mode": "agent"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=10)

        error = raised.exception
        try:
            self.assertEqual(error.code, 400)
            payload = json.loads(error.read().decode("utf-8"))
        finally:
            error.close()
        self.assertEqual(payload["error"], "agent_unavailable")
        self.assertIn("agent 模式需要远程模型", payload["message"])

    def test_auth_status_reports_single_user_local_mode(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/auth/status", timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(payload["authenticated"])
        self.assertFalse(payload["password_configured"])
        self.assertEqual(payload["mode"], "single_user_local")

    def test_startup_summary_reports_provider_mode(self) -> None:
        output = io.StringIO()
        config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=self.data_dir,
            logs_dir=self.data_dir / "logs",
            session_file=self.data_dir / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            provider_name="mimo",
            llm_base_url="https://token-plan-cn.xiaomimimo.com/v1",
        )
        with patch("sys.stdout", output):
            app = LiteraryAIApp(config)
            from literary_ai.server import _print_startup_summary

            _print_startup_summary(config, "127.0.0.1", 8765, app)
        self.assertIn("Provider:", output.getvalue())
        self.assertIn("single-user local workspace", output.getvalue())

    def test_profile_endpoint_handles_missing_profile_file(self) -> None:
        for profile_path in (
            self.config.vault_dir / "profile" / "literary_profile.md",
            self.config.vault_dir / "profile" / "author_profile.md",
        ):
            if profile_path.exists():
                profile_path.unlink()

        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/profile/current", timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        self.assertEqual(payload["profile"]["preferences"], [])
        self.assertEqual(payload["profile"]["confidence"], 0.0)

    def test_project_endpoints_create_and_fetch_context(self) -> None:
        create_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects",
            data=json.dumps({"title": "雾港", "style_goal": "克制慢热"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(create_req, timeout=10) as resp:
            created = json.loads(resp.read().decode("utf-8"))

        list_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects",
        )
        with urllib.request.urlopen(list_req, timeout=10) as resp:
            listing = json.loads(resp.read().decode("utf-8"))

        detail_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects/{created['project_id']}",
        )
        with urllib.request.urlopen(detail_req, timeout=10) as resp:
            detail = json.loads(resp.read().decode("utf-8"))

        self.assertEqual(created["title"], "雾港")
        self.assertIn(created["project_id"], [item["project_id"] for item in listing["projects"]])
        self.assertEqual(detail["project"]["style_goal"], "克制慢热")

    def test_object_endpoints_create_and_fetch_notes(self) -> None:
        create_project_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects",
            data=json.dumps({"title": "雾港", "style_goal": "克制慢热"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(create_project_req, timeout=10) as resp:
            project = json.loads(resp.read().decode("utf-8"))

        create_object_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects/{project['project_id']}/objects",
            data=json.dumps(
                {
                    "object_type": "character",
                    "title": "林潮",
                    "summary": "习惯把情绪藏起来。",
                    "template_inputs": {"身份定位": ["旧日恋人"], "核心矛盾": ["想靠近又不敢提过去"]},
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(create_object_req, timeout=10) as resp:
            obj = json.loads(resp.read().decode("utf-8"))

        list_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects/{project['project_id']}/objects/character",
        )
        with urllib.request.urlopen(list_req, timeout=10) as resp:
            listing = json.loads(resp.read().decode("utf-8"))

        detail_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/projects/{project['project_id']}/objects/character/{obj['object_id']}",
        )
        with urllib.request.urlopen(detail_req, timeout=10) as resp:
            detail = json.loads(resp.read().decode("utf-8"))

        self.assertEqual(obj["title"], "林潮")
        self.assertEqual(listing["objects"][0]["object_type"], "character")
        self.assertEqual(detail["summary"], "习惯把情绪藏起来。")
        self.assertIn("身份定位", detail["template_fields"])
        self.assertIn("关系网络", detail["template_fields"])

    def test_profile_review_endpoint_updates_status(self) -> None:
        chat_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/chat/message",
            data=json.dumps({"content": "我最近更偏好留白和关系拉扯。"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(chat_req, timeout=10) as resp:
            chat = json.loads(resp.read().decode("utf-8"))

        close_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/chat/session/{chat['session']['session_id']}/close",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(close_req, timeout=10).read()

        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/profile/current", timeout=10) as resp:
            profile = json.loads(resp.read().decode("utf-8"))
        pending = profile["pending_understandings"]
        self.assertTrue(pending)

        review_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/profile/reviews/{pending[0]['review_id']}",
            data=json.dumps({"action": "revise", "revised_note": "这条理解更偏全局审美，不只是一时状态。"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(review_req, timeout=10) as resp:
            reviewed = json.loads(resp.read().decode("utf-8"))

        self.assertEqual(reviewed["status"], "revised")
        self.assertEqual(reviewed["revised_note"], "这条理解更偏全局审美，不只是一时状态。")

    def _get_free_port(self) -> int:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])


class ContextBudgetTests(unittest.TestCase):
    def test_estimate_tokens_returns_positive(self):
        from literary_ai.context_budget import estimate_tokens
        self.assertGreater(estimate_tokens("hello world"), 0)
        self.assertEqual(estimate_tokens(""), 1)

    def test_pack_fits_within_budget(self):
        from literary_ai.context_budget import Section, pack
        sections = [
            Section(priority=90, name="profile", text='{"preferences": ["克制"]}'),
            Section(priority=50, name="characters", text='["角色A", "角色B"]'),
        ]
        packed, folded = pack(sections, budget=10000)
        self.assertIn("profile", packed)
        self.assertIn("characters", packed)
        self.assertEqual(folded, [])

    def test_pack_drops_low_priority_when_over_budget(self):
        from literary_ai.context_budget import Section, pack, estimate_tokens
        big_text = "x" * 6000
        profile_cost = estimate_tokens(big_text)
        budget = profile_cost + 10
        sections = [
            Section(priority=90, name="profile", text=big_text),
            Section(priority=30, name="old_history", text=big_text),
        ]
        packed, folded = pack(sections, budget=budget)
        self.assertIn("profile", packed)
        self.assertNotIn("old_history", packed)
        self.assertTrue(any("old_history" in f for f in folded))

    def test_pack_uses_compact_text_when_full_text_exceeds_budget(self):
        from literary_ai.context_budget import Section, pack
        sections = [
            Section(priority=50, name="characters", text="x" * 6000, compact_text="compact_version"),
        ]
        packed, folded = pack(sections, budget=200)
        self.assertEqual(packed["characters"], "compact_version")
        self.assertEqual(folded, [])


if __name__ == "__main__":
    unittest.main()
