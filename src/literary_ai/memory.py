from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

from .storage import WorkspaceError, atomic_write, identifier, revision, within, write_lock
from .models import (
    utc_now_iso,
    DraftChapter,
    LiteraryProfile,
    MemoryReviewRecord,
    ObjectDraftResult,
    ObjectNote,
    ProfileEvidence,
    ProfileUpdateProposal,
    ProjectGenerationContext,
    ProjectContext,
    VaultLinkSet,
    WritingProject,
)


FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)
OBJECT_DIRECTORIES = {
    "character": "characters",
    "relation": "relations",
    "chapter": "chapters",
    "scene": "scenes",
    "outline": "outline",
    "note": "notes",
    "review": "reviews",
    "output": "outputs",
}
OBJECT_LABELS = {
    "character": "角色",
    "relation": "关系",
    "chapter": "章节",
    "scene": "场景",
    "outline": "大纲",
    "note": "笔记",
    "review": "分析",
    "output": "输出",
}
OBJECT_TEMPLATE_SECTIONS = {
    "character": ["身份定位", "核心矛盾", "关系网络", "外显特征", "禁忌与边界", "写法注意"],
    "relation": ["关系双方", "当前状态", "张力来源", "不可说破点", "关键场景", "推进方向"],
    "chapter": ["章节目标", "情绪走向", "推进内容", "涉及角色", "关联场景", "结尾落点"],
    "scene": ["场景目标", "冲突点", "参与角色", "情绪温度", "关联章节", "关联关系"],
    "note": ["观察", "待补充", "后续问题"],
    "review": ["本轮判断", "有效之处", "风险提醒", "后续建议"],
    "outline": ["主线", "支线", "节奏节点"],
    "output": ["输出摘要", "可复用片段", "注意事项"],
}


class MemoryRepository:
    PROFILE_SECTIONS = {
        "偏好表达": "preferences",
        "反感表达": "anti_preferences",
        "敏感点": "sensitivity_points",
        "情绪关键词": "emotional_tones",
        "参考作家与气质": "author_refs",
        "常见审美反应": "response_patterns",
        "叙事偏好": "narrative_preferences",
        "关系偏好": "relationship_patterns",
        "常写主题": "preferred_themes",
        "常见写作弱点": "writing_weaknesses",
        "改写偏好": "rewrite_preferences",
    }
    PROFILE_SECTION_ALIASES = {
        "鍋忓ソ琛ㄨ揪": "偏好表达",
        "鍙嶆劅琛ㄨ揪": "反感表达",
        "鏁忔劅鐐?": "敏感点",
        "鎯呯华鍏抽敭璇?": "情绪关键词",
        "鍙傝€冧綔瀹朵笌姘旇川": "参考作家与气质",
        "甯歌瀹＄編鍙嶅簲": "常见审美反应",
    }
    EVIDENCE_KEY_ALIASES = {
        "类型": "类型",
        "绫诲瀷": "类型",
        "立场": "立场",
        "绔嬪満": "立场",
        "标签": "标签",
        "鏍囩": "标签",
        "触发文本": "触发文本",
        "瑙﹀彂鏂囨湰": "触发文本",
        "原因": "原因",
        "鍘熷洜": "原因",
        "日期": "日期",
        "鏃ユ湡": "日期",
        "会话": "会话",
        "浼氳瘽": "会话",
        "权重": "权重",
        "鏉冮噸": "权重",
    }

    def __init__(self, vault_dir: Path) -> None:
        self.vault_dir = vault_dir
        self.profile_dir = vault_dir / "profile"
        self.evidence_dir = vault_dir / "evidence"
        self.sessions_dir = vault_dir / "sessions"
        self.outputs_dir = vault_dir / "outputs"
        self.inbox_dir = vault_dir / "inbox"
        self.projects_dir = vault_dir / "projects"
        self.drafts_dir = vault_dir / "drafts"
        self.ensure_structure()

    def ensure_structure(self) -> None:
        for path in (
            self.vault_dir,
            self.profile_dir,
            self.evidence_dir,
            self.sessions_dir,
            self.outputs_dir,
            self.inbox_dir,
            self.projects_dir,
            self.drafts_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def load_profile(self) -> LiteraryProfile:
        profile_path = self._resolve_profile_path()
        if profile_path is None or not profile_path.exists():
            return self._default_profile()
        raw = self._read(profile_path)
        metadata, body = self._split_frontmatter(raw)
        return self._build_profile_from_markdown(metadata, body)

    def _build_profile_from_markdown(self, metadata: dict[str, str], body: str) -> LiteraryProfile:
        sections = self._parse_sections(body)
        values: dict[str, list[str]] = {field: [] for field in self.PROFILE_SECTIONS.values()}
        for section_name, field_name in self.PROFILE_SECTIONS.items():
            values[field_name] = sections.get(section_name, [])
        return LiteraryProfile(
            preferences=values["preferences"],
            anti_preferences=values["anti_preferences"],
            sensitivity_points=values["sensitivity_points"],
            emotional_tones=values["emotional_tones"],
            author_refs=values["author_refs"],
            response_patterns=values["response_patterns"],
            narrative_preferences=values["narrative_preferences"],
            relationship_patterns=values["relationship_patterns"],
            preferred_themes=values["preferred_themes"],
            writing_weaknesses=values["writing_weaknesses"],
            rewrite_preferences=values["rewrite_preferences"],
            confidence=float(metadata.get("confidence", 0.0) or 0.0),
            updated_at=str(metadata.get("updated_at", "")),
        )

    def load_profile_bundle(self) -> dict[str, object]:
        profile = self.load_profile()
        updates = self._read_markdown(self.profile_dir / "profile_updates.md", "# 画像更新记录\n")
        reviews = self.load_memory_reviews()
        pending = [record.to_dict() for record in reviews if record.status == "pending"]
        confirmed = [record.to_dict() for record in reviews if record.status == "confirmed"][:5]
        revised = [record.to_dict() for record in reviews if record.status == "revised"][:5]
        core_preferences = self._compact_profile_items(
            profile.preferences,
            profile.narrative_preferences,
            profile.relationship_patterns,
            profile.preferred_themes,
        )
        core_anti_preferences = self._compact_profile_items(
            profile.anti_preferences,
            profile.writing_weaknesses,
        )
        core_style_signals = self._compact_profile_items(
            profile.rewrite_preferences,
        )
        recent_pending = self._dedupe_review_notes(reviews, status="pending", exclude=core_preferences + core_anti_preferences)[:4]
        recent_changes = self._dedupe_review_notes(reviews, status="confirmed")[:2]
        if not recent_changes:
            recent_changes = self._dedupe_review_notes(reviews, status="revised")[:2]
        profile_updates_excerpt = self._tail_lines(updates, 12)
        return {
            "profile": profile.to_dict(),
            "pending_understandings": pending,
            "recent_confirmed": confirmed,
            "recent_revised": revised,
            "profile_updates_excerpt": profile_updates_excerpt,
            "core_preferences": core_preferences[:6],
            "core_anti_preferences": core_anti_preferences[:5],
            "core_style_signals": core_style_signals[:5],
            "recent_pending_understandings": recent_pending,
            "recent_profile_changes": recent_changes or profile_updates_excerpt[-1:],
        }

    def load_memory_reviews(self) -> list[MemoryReviewRecord]:
        path = self.profile_dir / "memory_reviews.md"
        if not path.exists():
            return []
        records: list[MemoryReviewRecord] = []
        for block in self._split_records(self._read(path)):
            header = block[0]
            review_id = header.replace("## ", "").strip()
            fields = self._parse_bullet_fields(block[1:])
            records.append(
                MemoryReviewRecord(
                    review_id=review_id,
                    status=fields.get("状态", ""),
                    note=fields.get("内容", ""),
                    revised_note=fields.get("修正内容", ""),
                    related_session_id=fields.get("会话") or None,
                    related_project_id=fields.get("作品") or None,
                    created_at=fields.get("日期", ""),
                )
            )
        return records

    def append_memory_reviews(self, notes: list[str], session_id: str, project_id: str | None) -> list[MemoryReviewRecord]:
        records = [
            MemoryReviewRecord(
                review_id=f"review-{session_id}-{index + 1}",
                status="pending",
                note=note,
                related_session_id=session_id,
                related_project_id=project_id,
                created_at=date.today().isoformat(),
            )
            for index, note in enumerate(notes)
        ]
        if not records:
            return []
        path = self.profile_dir / "memory_reviews.md"
        existing = self._read_markdown(path, "# 记忆审阅记录\n")
        blocks: list[str] = []
        for record in records:
            blocks.extend(
                [
                    "",
                    f"## {record.review_id}",
                    "",
                    f"- 日期：{record.created_at}",
                    f"- 状态：{record.status}",
                    f"- 会话：{record.related_session_id or '无'}",
                    f"- 作品：{record.related_project_id or '无'}",
                    f"- 内容：{record.note}",
                    f"- 修正内容：{record.revised_note or '无'}",
                    "",
                ]
            )
        path.write_text(existing.rstrip() + "\n" + "\n".join(blocks), encoding="utf-8")
        return records

    def review_memory_record(self, review_id: str, action: str, revised_note: str = "") -> MemoryReviewRecord:
        records = self.load_memory_reviews()
        updated: MemoryReviewRecord | None = None
        for record in records:
            if record.review_id != review_id:
                continue
            if action == "confirm":
                record.status = "confirmed"
            elif action == "delete":
                record.status = "deleted"
            elif action == "revise":
                record.status = "revised"
                record.revised_note = revised_note.strip() or record.note
            else:
                raise KeyError(f"Unsupported review action: {action}")
            updated = record
            break
        if updated is None:
            raise KeyError(f"Review not found: {review_id}")
        self._write_memory_reviews(records)
        return updated

    def load_evidence(self) -> list[ProfileEvidence]:
        evidence_items: list[ProfileEvidence] = []
        for file_path in sorted(self.evidence_dir.glob("*.md")):
            evidence_items.extend(self._parse_evidence_file(file_path))
        return evidence_items

    def list_projects(self) -> list[WritingProject]:
        return [self._load_project_from_file(file_path) for file_path in sorted(self.projects_dir.glob("*/project.md"))]

    def get_project(self, project_id: str) -> WritingProject:
        file_path = within(self.projects_dir, identifier(project_id), "project.md")
        if not file_path.exists():
            raise KeyError(f"Project not found: {project_id}")
        return self._load_project_from_file(file_path)

    def create_project(
        self,
        title: str,
        concept: str = "",
        style_goal: str = "",
        world_summary: str = "",
        character_summary: str = "",
        outline_summary: str = "",
        current_stage: str = "",
    ) -> WritingProject:
        project_id = self._unique_slug(title)
        project = WritingProject(
            project_id=project_id,
            title=title.strip() or "未命名作品",
            concept=concept.strip(),
            style_goal=style_goal.strip(),
            world_summary=world_summary.strip(),
            character_summary=character_summary.strip(),
            outline_summary=outline_summary.strip(),
            current_stage=current_stage.strip(),
            updated_at=date.today().isoformat(),
        )
        self.save_project(project)
        for folder in ("volumes", "arcs", "chapters", "scenes"):
            (self.projects_dir / project_id / "plans" / folder).mkdir(parents=True, exist_ok=True)
        return project

    def save_project(self, project: WritingProject) -> None:
        project_root = self.projects_dir / project.project_id
        for path in (
            project_root,
            project_root / "characters",
            project_root / "relations",
            project_root / "chapters",
            project_root / "scenes",
            project_root / "outline",
            project_root / "notes",
            project_root / "reviews",
            project_root / "outputs",
        ):
            path.mkdir(parents=True, exist_ok=True)
        (project_root / "project.md").write_text(self._render_project(project), encoding="utf-8")

    def load_project_context(self, project_id: str) -> ProjectContext:
        project = self.get_project(project_id)
        project_root = self.projects_dir / project_id
        return ProjectContext(
            project=project,
            characters=self._collect_note_titles(project_root / "characters"),
            relations=self._collect_note_titles(project_root / "relations"),
            chapters=self._collect_note_titles(project_root / "chapters"),
            outline_notes=self._collect_note_titles(project_root / "outline"),
            scene_notes=self._collect_note_titles(project_root / "scenes"),
            reviews=self._collect_note_titles(project_root / "reviews"),
        )

    def update_project_from_session(self, project_id: str, digest, takeaways: list[str]) -> WritingProject:
        project = self.get_project(project_id)
        project.recent_focus = self._merge_unique(project.recent_focus, takeaways)
        project.updated_at = date.today().isoformat()
        if digest.project_updates:
            updates = digest.project_updates
            project.style_goal = updates.get("style_goal", project.style_goal)
            project.current_stage = updates.get("current_stage", project.current_stage)
            project.character_summary = updates.get("character_summary", project.character_summary)
            project.outline_summary = updates.get("outline_summary", project.outline_summary)
        if getattr(digest, "object_drafts", None):
            project.character_summary = self._append_summary(project.character_summary, self._titles_for_type(digest.object_drafts, "character"))
            project.outline_summary = self._append_summary(project.outline_summary, self._titles_for_type(digest.object_drafts, "chapter"))
        self.save_project(project)
        return project

    def list_draft_chapters(self, project_id: str) -> list[DraftChapter]:
        project_dir = within(self.drafts_dir, identifier(project_id))
        if not project_dir.exists():
            return []
        chapters: list[DraftChapter] = []
        for file_path in sorted(project_dir.glob("chapter-*.md")):
            chapters.append(self._parse_draft_chapter(file_path, project_id))
        return sorted(chapters, key=lambda item: item.chapter_number)

    def recent_chapter_number(self, project_id: str, drafts: list[DraftChapter] | None = None) -> int | None:
        if drafts is None:
            drafts = self.list_draft_chapters(project_id)
        recent = max(drafts, key=lambda d: (d.updated_at, d.chapter_number), default=None)
        return recent.chapter_number if recent else None

    def prepare_first_draft(self, project_id: str, content: str) -> str:
        """Render without writing a placeholder, changing project.md or requiring an outline note."""
        self.get_project(project_id)
        if self.list_draft_chapters(project_id):
            raise WorkspaceError("draft_changed", "作品已有章节，请刷新并核对写入位置后再确认。", 409)
        chapter = DraftChapter(project_id=project_id, chapter_number=1, title="第一章",
                               content=content, word_count=self._count_words(content))
        return self._render_draft_chapter(chapter)

    def get_draft_chapter(self, project_id: str, chapter_number: int) -> DraftChapter:
        file_path = self.draft_path(project_id, chapter_number)
        if not file_path.exists():
            raise KeyError(f"Draft chapter not found: {project_id}/chapter-{chapter_number}")
        return self._parse_draft_chapter(file_path, project_id, include_content=True)

    def draft_path(self, project_id: str, number: int) -> Path:
        return within(self.drafts_dir, identifier(project_id), f"chapter-{number}.md")

    def draft_snapshot(self, project_id: str, number: int) -> dict:
        path = self.draft_path(project_id, number)
        if not path.is_file():
            raise KeyError("chapter_not_found")
        raw = path.read_bytes()
        chapter = self._parse_draft_chapter(path, project_id, True, raw.decode("utf-8").replace("\r\n", "\n"))
        return {**chapter.to_dict(), "revision": revision(raw)}

    def prepare_draft(self, project_id: str, number: int, title: str, content: str, expected: str | None) -> str:
        path = self.draft_path(project_id, number)
        if not path.is_file():
            raise KeyError("chapter_not_found")
        data = path.read_bytes()
        if expected and revision(data) != expected:
            raise WorkspaceError("draft_changed", "草稿已在其他窗口或 Obsidian 中修改，请先保留本地内容并重新加载。", 409)
        raw = data.decode("utf-8").replace("\r\n", "\n")
        header = FRONTMATTER_RE.match(raw)
        if not header:
            raise WorkspaceError("unknown_draft", "无法安全更新此格式的草稿，请先导入为新章节。", 409)
        body = raw[header.end():].lstrip("\n")
        if not body.startswith("# ") or "\n" in title or "\r" in title:
            raise WorkspaceError("invalid_title", "请检查草稿的一级标题，标题必须为单行。")
        title = title.strip() or body.splitlines()[0][2:]
        # Preserve custom Obsidian properties instead of regenerating the entire header.
        fields = {"title": title, "word_count": self._count_words(content), "updated_at": utc_now_iso()}
        lines = []
        for line in header[1].splitlines():
            key = line.partition(":")[0]
            lines.append(f"{key}: {fields.pop(key)}" if key in fields else line)
        lines.extend(f"{key}: {value}" for key, value in fields.items())
        return "---\n" + "\n".join(lines) + f"\n---\n\n# {title}\n\n{content}\n"

    def save_draft_chapter(self, project_id: str, chapter_number: int, title: str, content: str,
                           expected: str | None = None) -> DraftChapter:
        with write_lock:
            text = self.prepare_draft(project_id, chapter_number, title, content, expected)
            atomic_write(self.draft_path(project_id, chapter_number), text)
            return self.get_draft_chapter(project_id, chapter_number)

    def create_draft_chapter(self, project_id: str, title: str) -> DraftChapter:
        project_dir = self.drafts_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)
        existing_numbers = [
            int(m.group(1))
            for f in project_dir.glob("chapter-*.md")
            if (m := re.match(r"chapter-(\d+)\.md", f.name))
        ]
        next_number = max(existing_numbers, default=0) + 1
        chapter = DraftChapter(
            project_id=project_id,
            chapter_number=next_number,
            title=title.strip() or f"第{next_number}章",
            content="",
            word_count=0,
            status="drafting",
        )
        note = self.create_object_note(
            project_id=project_id,
            object_type="chapter",
            title=chapter.title,
            summary=f"草稿文件：[[drafts/{project_id}/chapter-{next_number}]]",
            tags=["chapter", "draft"],
        )
        chapter.chapter_note_id = note.object_id
        file_path = project_dir / f"chapter-{next_number}.md"
        atomic_write(file_path, self._render_draft_chapter(chapter), create=True)
        return chapter

    def delete_draft_chapter(self, project_id: str, chapter_number: int) -> None:
        file_path = self.draft_path(project_id, chapter_number)
        if not file_path.exists():
            raise KeyError(f"Draft chapter not found: {project_id}/chapter-{chapter_number}")
        file_path.unlink()

    def import_draft_from_file(self, project_id: str, source_path: str) -> DraftChapter:
        source = Path(source_path)
        if not source.is_absolute():
            source = (self.vault_dir / source_path).resolve()
        source = source.resolve()
        if not source.is_relative_to(self.vault_dir.resolve()) or source.suffix.lower() != ".md":
            raise KeyError("Source path must be inside the vault directory.")
        if not source.exists() or not source.is_file():
            raise KeyError(f"Source file not found: {source_path}")
        raw = source.read_text(encoding="utf-8")
        metadata, body = self._split_frontmatter(raw)
        title_from_body = next(
            (line[2:].strip() for line in body.splitlines() if line.startswith("# ")),
            source.stem,
        )
        content = body.strip()
        if content.startswith("# "):
            content = "\n".join(content.splitlines()[1:]).strip()
        project_dir = self.drafts_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)
        existing_numbers = [
            int(m.group(1))
            for f in project_dir.glob("chapter-*.md")
            if (m := re.match(r"chapter-(\d+)\.md", f.name))
        ]
        next_number = max(existing_numbers, default=0) + 1
        chapter = DraftChapter(
            project_id=project_id,
            chapter_number=next_number,
            title=title_from_body,
            content=content,
            word_count=self._count_words(content),
            status="drafting",
        )
        note = self.create_object_note(
            project_id=project_id,
            object_type="chapter",
            title=chapter.title,
            summary=f"草稿文件：[[drafts/{project_id}/chapter-{next_number}]] | 导入自 {source.name}",
            tags=["chapter", "draft", "imported"],
        )
        chapter.chapter_note_id = note.object_id
        file_path = project_dir / f"chapter-{next_number}.md"
        atomic_write(file_path, self._render_draft_chapter(chapter), create=True)
        return chapter

    def scan_vault_markdown_files(self) -> list[dict[str, str]]:
        skip_dirs = {"drafts", "sessions", "outputs", "evidence", "profile", "inbox"}
        results: list[dict[str, str]] = []
        for root, dirs, files in os.walk(self.vault_dir):
            rel_root = Path(root).relative_to(self.vault_dir)
            top_dir = rel_root.parts[0] if rel_root.parts else ""
            if top_dir in skip_dirs:
                dirs.clear()
                continue
            for f in files:
                if not f.endswith(".md"):
                    continue
                full_path = Path(root) / f
                rel_path = str(full_path.relative_to(self.vault_dir))
                raw = full_path.read_text(encoding="utf-8", errors="replace")
                lines = [line.strip() for line in raw.splitlines() if line.strip()]
                preview = next((line[2:].strip() for line in lines if line.startswith("# ")), f.replace(".md", ""))
                results.append({"path": rel_path, "title": preview})
        return sorted(results, key=lambda x: x["path"])

    def _render_draft_chapter(self, chapter: DraftChapter) -> str:
        lines = [
            "---",
            f"project_id: {chapter.project_id}",
            f"chapter_number: {chapter.chapter_number}",
            f"title: {chapter.title}",
            f"word_count: {chapter.word_count}",
            f"status: {chapter.status}",
            f"chapter_note_id: {chapter.chapter_note_id or ''}",
            f"created_at: {chapter.created_at}",
            f"updated_at: {chapter.updated_at}",
            "---",
            "",
            f"# {chapter.title}",
            "",
        ]
        if chapter.content:
            lines.append(chapter.content)
            lines.append("")
        return "\n".join(lines)

    def _parse_draft_chapter(self, file_path: Path, project_id: str, include_content: bool = False,
                             raw: str | None = None) -> DraftChapter:
        raw = self._read(file_path) if raw is None else raw
        metadata, body = self._split_frontmatter(raw)
        title_from_body = next(
            (line[2:].strip() for line in body.splitlines() if line.startswith("# ")),
            str(metadata.get("title", file_path.stem)),
        )
        content = ""
        if include_content:
            body_lines = body.splitlines()
            start = 0
            for i, line in enumerate(body_lines):
                if line.startswith("# "):
                    start = i + 1
                    break
            content = "\n".join(body_lines[start:]).strip()
        chapter_number_str = metadata.get("chapter_number", "")
        if not chapter_number_str:
            m = re.match(r"chapter-(\d+)", file_path.stem)
            chapter_number_str = m.group(1) if m else "1"
        return DraftChapter(
            project_id=str(metadata.get("project_id", project_id)),
            chapter_number=int(chapter_number_str),
            title=title_from_body,
            content=content,
            word_count=int(metadata.get("word_count", 0)),
            status=str(metadata.get("status", "drafting")),
            chapter_note_id=metadata.get("chapter_note_id") or None,
            created_at=str(metadata.get("created_at", "")),
            updated_at=str(metadata.get("updated_at", "")),
        )

    def _count_words(self, text: str) -> int:
        chinese = len(re.findall(r"[一-鿿]", text))
        non_chinese = len(re.findall(r"[a-zA-Z]+", text))
        return chinese + non_chinese

    def _sync_draft_object_note(self, chapter: DraftChapter) -> None:
        if not chapter.chapter_note_id:
            return
        try:
            note = self.get_object_note(chapter.project_id, "chapter", chapter.chapter_note_id)
            note.updated_at = chapter.updated_at
            note.summary = f"草稿文件：[[drafts/{chapter.project_id}/chapter-{chapter.chapter_number}]] | {chapter.word_count} 字 | {chapter.status}"
            self.save_object_note(note, sync_related=False)
        except KeyError:
            pass

    def list_object_notes(self, project_id: str, object_type: str | None = None) -> list[ObjectNote]:
        types = [object_type] if object_type else list(OBJECT_DIRECTORIES)
        notes: list[ObjectNote] = []
        for note_type in types:
            directory = self._object_dir(project_id, note_type)
            for file_path in sorted(directory.glob("*.md")):
                notes.append(self._load_object_note(file_path, note_type, project_id))
        return notes

    def get_object_note(self, project_id: str, object_type: str, object_id: str) -> ObjectNote:
        file_path = self._object_dir(project_id, object_type) / f"{object_id}.md"
        if not file_path.exists():
            raise KeyError(f"Object not found: {object_type}/{object_id}")
        return self._load_object_note(file_path, object_type, project_id)

    def create_object_note(
        self,
        project_id: str,
        object_type: str,
        title: str,
        summary: str = "",
        linked_object_ids: list[str] | None = None,
        tags: list[str] | None = None,
        template_inputs: dict[str, list[str]] | None = None,
    ) -> ObjectNote:
        project = self.get_project(project_id)
        object_id = self._unique_object_id(project_id, object_type, title)
        links = self._guess_links(
            project_id,
            project.title,
            summary,
            linked_object_ids or [],
            object_type=object_type,
            template_inputs=template_inputs,
        )
        note = ObjectNote(
            object_id=object_id,
            object_type=object_type,
            title=title.strip() or f"未命名{OBJECT_LABELS.get(object_type, '对象')}",
            project_id=project_id,
            summary=summary.strip(),
            tags=tags or [object_type],
            ai_notes=[f"该对象来自作品 [[{project.title}]] 的协作整理。"],
            template_fields=self._normalize_template_fields(object_type, template_inputs, summary),
            links=links,
        )
        self.save_object_note(note)
        return note

    def create_object_drafts_from_session(self, session, takeaways: list[str]) -> ObjectDraftResult:
        if not session.project_id:
            return ObjectDraftResult(created=[], skipped=["session_without_project"], summary="当前会话没有绑定作品，未生成对象草稿。")
        user_messages = [message for message in session.messages if message.role == "user"]
        latest = user_messages[-1] if user_messages else None
        if latest is None:
            return ObjectDraftResult(created=[], skipped=["empty_session"], summary="当前会话没有可提炼的用户输入。")
        target_type = latest.target_object_type or self._infer_object_type(latest.task_type, latest.content)
        title = self._draft_title(target_type, latest.content, latest.goal)
        created = [
            self.create_object_note(
                project_id=session.project_id,
                object_type=target_type,
                title=title,
                summary=latest.content,
                linked_object_ids=latest.linked_object_ids,
                tags=[target_type, latest.task_type],
                template_inputs=self._draft_template_inputs(target_type, latest.content, latest.goal, takeaways),
            )
        ]
        if latest.goal and target_type != "review":
            created.append(
                self.create_object_note(
                    project_id=session.project_id,
                    object_type="review",
                    title=f"{title}-分析",
                    summary=f"目标：{latest.goal}\n收获：{'；'.join(takeaways) or '暂无'}",
                    linked_object_ids=[item.object_id for item in created],
                    tags=["review", latest.task_type],
                    template_inputs={"本轮判断": [latest.goal], "后续建议": takeaways[:3]},
                )
            )
        return ObjectDraftResult(created=created, summary=f"已从当前会话沉淀 {len(created)} 个对象草稿。")

    def create_discussion_object_drafts(
        self,
        project_id: str,
        content: str,
        goal: str,
        constraints: list[str],
        requirements: list[str],
        discussion_summary: str,
        options: list[str],
        target_object_type: str | None = None,
        target_object_id: str | None = None,
        linked_object_ids: list[str] | None = None,
    ) -> ObjectDraftResult:
        draft_type = self._infer_discussion_object_type(target_object_type or "auto", goal, content)
        reference = self._resolve_reference_note(project_id, target_object_id)
        title = self._draft_title(draft_type, goal or content, goal)
        project = self.get_project(project_id)
        summary_lines = [discussion_summary.strip() or content.strip()]
        if requirements:
            summary_lines.append(f"目标需求：{' / '.join(requirements[:4])}")
        if reference:
            summary_lines.append(f"来源对象：[[{reference.title}]]")
        template_inputs = self._discussion_template_inputs(
            draft_type=draft_type,
            goal=goal,
            constraints=constraints,
            options=options,
            requirements=requirements,
            reference=reference,
        )
        linked_ids = self._merge_unique(linked_object_ids or [], [reference.object_id] if reference else [])
        note = ObjectNote(
            object_id=self._unique_object_id(project_id, draft_type, title),
            object_type=draft_type,
            title=title,
            project_id=project_id,
            summary="\n".join(summary_lines),
            tags=self._merge_unique([draft_type, "discussion"], [f"project:{project.project_id}"]),
            ai_notes=[
                f"该对象来自作品 [[{project.title}]] 的讨论沉淀。",
                f"讨论后的建议版本：{discussion_summary.strip() or goal or '待补充'}",
                *(f"候选方案：{item}" for item in options[:3]),
                *(f"目标需求：{item}" for item in requirements[:4]),
            ],
            template_fields=self._normalize_template_fields(draft_type, template_inputs, discussion_summary or content),
            links=self._guess_links(
                project_id,
                project.title,
                "\n".join(summary_lines),
                linked_ids,
                object_type=draft_type,
                template_inputs=template_inputs,
            ),
        )
        if reference:
            note.links.linked_object_ids = self._merge_unique(note.links.linked_object_ids, [reference.object_id])
        self.save_object_note(note)
        return ObjectDraftResult(created=[note], summary="已根据作品讨论生成对象草稿。")

    def build_generation_context(
        self,
        project_id: str,
        context_sources: list[str] | None = None,
        context_object_ids: list[str] | None = None,
        draft_context: str | None = None,
    ) -> ProjectGenerationContext:
        sources = self._resolve_context_sources(context_sources or [], bool(draft_context))
        project = self.get_project(project_id)
        all_objects = self.list_object_notes(project_id)
        index = {item.object_id: item for item in all_objects}
        selected_notes = [index[item_id] for item_id in (context_object_ids or []) if item_id in index]
        return ProjectGenerationContext(
            project_id=project_id,
            selected_sources=sources,
            project_summary=self._project_summary_block(project) if "project_summary" in sources else "",
            outline_summary=project.outline_summary if "outline" in sources else "",
            outline_objects=self._notes_as_context([item for item in all_objects if item.object_type == "outline"]) if "outline" in sources else [],
            characters=self._notes_as_context([item for item in all_objects if item.object_type == "character"]) if "characters" in sources else [],
            relations=self._notes_as_context([item for item in all_objects if item.object_type == "relation"]) if "relations" in sources else [],
            chapters=self._notes_as_context([item for item in all_objects if item.object_type == "chapter"]) if "chapters" in sources else [],
            scenes=self._notes_as_context([item for item in all_objects if item.object_type == "scene"]) if "scenes" in sources else [],
            selected_objects=self._notes_as_context(selected_notes) if "selected_objects" in sources else [],
            draft_context=draft_context or "",
        )

    def save_object_note(self, note: ObjectNote, sync_related: bool = True) -> None:
        path = self._object_dir(note.project_id, note.object_type) / f"{note.object_id}.md"
        atomic_write(path, self._render_object_note(note))
        if note.object_type == "output":
            json_path = self._object_dir(note.project_id, note.object_type) / f"{note.object_id}.json"
            json_path.write_text(json.dumps(note.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        if sync_related:
            self._sync_related_notes(note)
            self._update_project_from_object(note)

    def merge_profile_update(self, proposal: ProfileUpdateProposal | None) -> LiteraryProfile:
        current = self.load_profile()
        if proposal is None:
            return current
        conflicts = set(proposal.conflicts)
        merged_preferences = self._merge_unique(
            current.preferences,
            [item for item in proposal.stable_preferences if item not in conflicts],
            [item for item in proposal.emerging_preferences if item not in conflicts],
        )
        merged_anti_preferences = self._merge_unique(
            current.anti_preferences,
            [item for item in proposal.anti_preferences if item not in conflicts],
        )
        return LiteraryProfile(
            preferences=merged_preferences,
            anti_preferences=merged_anti_preferences,
            sensitivity_points=current.sensitivity_points,
            emotional_tones=current.emotional_tones,
            author_refs=current.author_refs,
            response_patterns=current.response_patterns,
            narrative_preferences=self._merge_unique(current.narrative_preferences, proposal.narrative_preferences),
            relationship_patterns=self._merge_unique(current.relationship_patterns, proposal.relationship_patterns),
            preferred_themes=self._merge_unique(current.preferred_themes, proposal.preferred_themes),
            writing_weaknesses=self._merge_unique(current.writing_weaknesses, proposal.writing_weaknesses),
            rewrite_preferences=self._merge_unique(current.rewrite_preferences, proposal.rewrite_preferences),
            confidence=self._next_confidence(current.confidence, proposal),
            updated_at=date.today().isoformat(),
        )

    def save_profile(self, profile: LiteraryProfile) -> None:
        author_profile = self.profile_dir / "author_profile.md"
        author_profile.write_text(self._render_profile(profile), encoding="utf-8")
        legacy = self.profile_dir / "literary_profile.md"
        legacy.write_text(self._render_profile(profile, title="文学偏好画像"), encoding="utf-8")

    def _pending_profile_dir(self) -> Path:
        path = self.profile_dir / "pending"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def stage_profile_update(self, profile: LiteraryProfile, session_id: str) -> Path:
        """把候选画像写到 profile/pending/，等待人工审阅后才合入主画像。"""
        pending_dir = self._pending_profile_dir()
        filename = f"profile-{session_id}.md"
        path = pending_dir / filename
        header = (
            "---\n"
            f"type: profile_pending\n"
            f"status: pending\n"
            f"session_id: {session_id}\n"
            f"created_at: {date.today().isoformat()}\n"
            f"confidence: {profile.confidence:.2f}\n"
            f"updated_at: {profile.updated_at}\n"
            "tags: [\"literary-ai\", \"profile-pending\"]\n"
            "---\n\n"
        )
        # _render_profile 默认自带 frontmatter；待审阅文件已有文件头，
        # 这里只取正文，避免双重 frontmatter 让 accept 时解析错位。
        body = self._render_profile(profile, title="候选画像（待审阅）", include_frontmatter=False)
        path.write_text(header + body, encoding="utf-8")
        return path

    def list_pending_profiles(self) -> list[dict]:
        pending_dir = self.profile_dir / "pending"
        if not pending_dir.exists():
            return []
        entries: list[dict] = []
        for path in sorted(pending_dir.glob("profile-*.md")):
            try:
                raw = path.read_text(encoding="utf-8")
            except OSError:
                continue
            metadata, body = self._split_frontmatter(raw)
            preview_lines = [line.strip() for line in body.splitlines() if line.strip().startswith("- ") and "暂无" not in line]
            entries.append(
                {
                    "filename": path.name,
                    "session_id": str(metadata.get("session_id", "")),
                    "created_at": str(metadata.get("created_at", "")),
                    "confidence": str(metadata.get("confidence", "")),
                    "preview": preview_lines[:6],
                }
            )
        return entries

    def accept_pending_profile(self, filename: str) -> LiteraryProfile:
        path = self._resolve_pending_profile_path(filename)
        raw = path.read_text(encoding="utf-8")
        metadata, body = self._split_frontmatter(raw)
        profile = self._build_profile_from_markdown(metadata, body)
        self.save_profile(profile)
        try:
            path.unlink()
        except OSError:
            pass
        return profile

    def reject_pending_profile(self, filename: str) -> None:
        path = self._resolve_pending_profile_path(filename)
        try:
            path.unlink()
        except OSError:
            pass

    def _resolve_pending_profile_path(self, filename: str) -> Path:
        safe_name = Path(filename).name
        if not safe_name.startswith("profile-") or not safe_name.endswith(".md"):
            raise KeyError("invalid_pending_profile_filename")
        path = self._pending_profile_dir() / safe_name
        if not path.exists():
            raise KeyError("pending_profile_not_found")
        return path

    def read_update_log(self) -> str:
        return self._read_markdown(self.profile_dir / "profile_updates.md", "# 画像更新记录\n")

    def _resolve_profile_path(self) -> Path | None:
        for candidate in (self.profile_dir / "author_profile.md", self.profile_dir / "literary_profile.md"):
            if candidate.exists():
                return candidate
        return self.profile_dir / "author_profile.md"

    def _load_project_from_file(self, file_path: Path) -> WritingProject:
        raw = self._read(file_path)
        metadata, body = self._split_frontmatter(raw)
        sections = self._parse_sections(body)
        concept = sections.get("作品简介", []) or sections.get("摘要", [])
        style_goal = sections.get("风格目标", [])
        world = sections.get("世界观摘要", [])
        character = sections.get("角色摘要", [])
        outline = sections.get("大纲摘要", [])
        stage = sections.get("当前阶段", [])
        return WritingProject(
            project_id=str(metadata.get("project_id", file_path.parent.name)),
            title=str(metadata.get("title", "未命名作品")),
            status=str(metadata.get("status", "active")),
            concept="\n".join(concept),
            style_goal="\n".join(style_goal),
            world_summary="\n".join(world),
            character_summary="\n".join(character),
            outline_summary="\n".join(outline),
            current_stage="\n".join(stage),
            recent_focus=sections.get("最近关注", []),
            updated_at=str(metadata.get("updated_at", "")),
        )

    def _load_object_note(self, file_path: Path, object_type: str, project_id: str) -> ObjectNote:
        raw = self._read(file_path)
        metadata, body = self._split_frontmatter(raw)
        sections = self._parse_sections(body)
        title = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), file_path.stem)
        summary_lines = sections.get("摘要", [])
        ai_notes = sections.get("AI 结论", [])
        template_fields = {
            key: value
            for key, value in sections.items()
            if key not in {"摘要", "关联", "AI 结论"}
        }
        links = VaultLinkSet.from_dict(
            {
                "project_id": metadata.get("project_id", project_id),
                "character_ids": self._parse_csv(metadata.get("character_ids", "")),
                "relation_ids": self._parse_csv(metadata.get("relation_ids", "")),
                "chapter_id": metadata.get("chapter_id"),
                "scene_ids": self._parse_csv(metadata.get("scene_ids", "")),
                "linked_object_ids": self._parse_csv(metadata.get("linked_object_ids", "")),
            }
        )
        return ObjectNote(
            object_id=str(metadata.get("id", file_path.stem)),
            object_type=str(metadata.get("type", object_type)),
            title=title,
            project_id=str(metadata.get("project_id", project_id)),
            status=str(metadata.get("status", "draft")),
            tags=self._parse_csv(metadata.get("tags", "")),
            summary="\n".join(summary_lines),
            ai_notes=ai_notes,
            template_fields=template_fields,
            links=links,
            created_at=str(metadata.get("created_at", "")),
            updated_at=str(metadata.get("updated_at", "")),
        )

    def _parse_evidence_file(self, file_path: Path) -> list[ProfileEvidence]:
        raw = self._read(file_path)
        chunks = raw.split("### ")
        items: list[ProfileEvidence] = []
        for chunk in chunks:
            chunk = chunk.strip()
            if not chunk.startswith("EVIDENCE-"):
                continue
            lines = [line.strip() for line in chunk.splitlines() if line.strip()]
            evidence_id = lines[0]
            fields: dict[str, str] = {}
            for line in lines[1:]:
                if not line.startswith("- "):
                    continue
                marker = "：" if "：" in line else (":" if ":" in line else None)
                if marker is None:
                    continue
                key, value = line[2:].split(marker, 1)
                normalized_key = self.EVIDENCE_KEY_ALIASES.get(key.strip(), key.strip())
                fields[normalized_key] = value.strip()
            items.append(
                ProfileEvidence(
                    evidence_id=evidence_id,
                    input_type=fields.get("类型", ""),
                    stance=fields.get("立场", ""),
                    tags=[item.strip() for item in fields.get("标签", "").split(",") if item.strip()],
                    trigger_text=fields.get("触发文本", ""),
                    reason=fields.get("原因", ""),
                    created_at=fields.get("日期", ""),
                    session_id=fields.get("会话", "") or None,
                    weight=fields.get("权重", "medium"),
                )
            )
        return items

    def _read(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    def _read_markdown(self, path: Path, fallback: str) -> str:
        return self._read(path) if path.exists() else fallback

    def _default_profile(self) -> LiteraryProfile:
        return LiteraryProfile(
            preferences=[],
            anti_preferences=[],
            sensitivity_points=[],
            emotional_tones=[],
            author_refs=[],
            response_patterns=[],
            narrative_preferences=[],
            relationship_patterns=[],
            preferred_themes=[],
            writing_weaknesses=[],
            rewrite_preferences=[],
            confidence=0.0,
            updated_at="",
        )

    def _render_profile(
        self, profile: LiteraryProfile, title: str = "作者画像", include_frontmatter: bool = True
    ) -> str:
        lines: list[str] = []
        if include_frontmatter:
            lines.extend(
                [
                    "---",
                    f"confidence: {profile.confidence:.2f}",
                    f"updated_at: {profile.updated_at}",
                    "---",
                    "",
                ]
            )
        lines.extend([f"# {title}", ""])
        for section_name, field_name in self.PROFILE_SECTIONS.items():
            lines.extend([f"## {section_name}", ""])
            items = getattr(profile, field_name)
            lines.extend([f"- {item}" for item in items] or ["- 暂无"])
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _render_project(self, project: WritingProject) -> str:
        lines = [
            "---",
            f"project_id: {project.project_id}",
            f"title: {project.title}",
            f"status: {project.status}",
            f"updated_at: {project.updated_at}",
            "type: project",
            "---",
            "",
            f"# {project.title}",
            "",
            "## 摘要",
            "",
            f"- {project.concept or '暂无'}",
            "",
            "## 风格目标",
            "",
            f"- {project.style_goal or '暂无'}",
            "",
            "## 世界观摘要",
            "",
            f"- {project.world_summary or '暂无'}",
            "",
            "## 角色摘要",
            "",
            f"- {project.character_summary or '暂无'}",
            "",
            "## 大纲摘要",
            "",
            f"- {project.outline_summary or '暂无'}",
            "",
            "## 当前阶段",
            "",
            f"- {project.current_stage or '暂无'}",
            "",
            "## 最近关注",
            "",
        ]
        lines.extend([f"- {item}" for item in project.recent_focus] or ["- 暂无"])
        lines.append("")
        return "\n".join(lines)

    def _render_object_note(self, note: ObjectNote) -> str:
        project = self.get_project(note.project_id)
        linked_titles = self._linked_titles(note.project_id, note.links.linked_object_ids)
        link_line = " / ".join(f"[[{title}]]" for title in [project.title, *linked_titles] if title)
        lines = [
            "---",
            f"id: {note.object_id}",
            f"type: {note.object_type}",
            f"project_id: {note.project_id}",
            f"status: {note.status}",
            f"created_at: {note.created_at}",
            f"updated_at: {note.updated_at}",
            f"tags: {', '.join(note.tags)}",
            f"character_ids: {', '.join(note.links.character_ids)}",
            f"relation_ids: {', '.join(note.links.relation_ids)}",
            f"chapter_id: {note.links.chapter_id or ''}",
            f"scene_ids: {', '.join(note.links.scene_ids)}",
            f"linked_object_ids: {', '.join(note.links.linked_object_ids)}",
            "---",
            "",
            f"# {note.title}",
            "",
            "## 摘要",
            "",
            f"- {note.summary or '暂无'}",
            "",
            "## 关联",
            "",
            f"- [[{project.title}]]",
            f"- {link_line or '暂无'}",
            "",
        ]
        for section in OBJECT_TEMPLATE_SECTIONS.get(note.object_type, []):
            lines.extend([f"## {section}", ""])
            lines.extend([f"- {item}" for item in note.template_fields.get(section, [])] or ["- 暂无"])
            lines.append("")
        lines.extend([
            "## AI 结论",
            "",
        ])
        lines.extend([f"- {item}" for item in note.ai_notes] or ["- 暂无"])
        lines.append("")
        return "\n".join(lines)

    def _split_frontmatter(self, raw: str) -> tuple[dict[str, str], str]:
        match = FRONTMATTER_RE.match(raw)
        if not match:
            return {}, raw
        metadata_block = match.group(1)
        metadata: dict[str, str] = {}
        for line in metadata_block.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            metadata[key.strip()] = value.strip()
        return metadata, raw[match.end():]

    def _parse_sections(self, body: str) -> dict[str, list[str]]:
        sections: dict[str, list[str]] = {}
        current: str | None = None
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if line.startswith("## "):
                section_name = line[3:].strip()
                current = self.PROFILE_SECTION_ALIASES.get(section_name, section_name)
                sections[current] = []
                continue
            if current and line.startswith("- "):
                sections[current].append(line[2:].strip())
        return sections

    def _collect_note_titles(self, directory: Path, limit: int = 8) -> list[str]:
        if not directory.exists():
            return []
        results: list[str] = []
        for file_path in sorted(directory.glob("*.md"))[:limit]:
            raw = self._read(file_path)
            title = next((line[2:].strip() for line in raw.splitlines() if line.startswith("# ")), file_path.stem)
            results.append(title)
        return results

    def _merge_unique(self, *groups: list[str]) -> list[str]:
        merged: list[str] = []
        for group in groups:
            for item in group:
                normalized = item.strip()
                if normalized and normalized not in merged:
                    merged.append(normalized)
        return merged

    def _compact_profile_items(self, *groups: list[str]) -> list[str]:
        merged: list[str] = []
        seen: set[str] = set()
        for group in groups:
            for item in group:
                if item.strip() == "暂无":
                    continue
                normalized = self._normalize_summary_text(item)
                if not normalized or normalized in seen:
                    continue
                seen.add(normalized)
                merged.append(item.strip())
        return merged

    def _dedupe_review_notes(self, reviews: list[MemoryReviewRecord], status: str, exclude: list[str] | None = None) -> list[str]:
        blocked = {self._normalize_summary_text(item) for item in (exclude or []) if self._normalize_summary_text(item)}
        results: list[str] = []
        seen: set[str] = set()
        for record in reviews:
            if record.status != status:
                continue
            source = record.revised_note.strip() or record.note.strip()
            normalized = self._normalize_summary_text(source)
            if not normalized or normalized in blocked or normalized in seen:
                continue
            seen.add(normalized)
            results.append(source)
        return results

    def _normalize_summary_text(self, value: str) -> str:
        return re.sub(r"\s+", "", value).strip("：:；;，,。.!！?？“”\"'()（）[]【】").lower()

    def _next_confidence(self, current_confidence: float, proposal: ProfileUpdateProposal) -> float:
        evidence_strength = (
            len(proposal.stable_preferences)
            + len(proposal.emerging_preferences)
            + len(proposal.anti_preferences)
            + len(proposal.narrative_preferences)
            + len(proposal.relationship_patterns)
            + len(proposal.preferred_themes)
        )
        if evidence_strength <= 0:
            return current_confidence
        target = min(0.9, 0.35 + 0.08 * evidence_strength)
        return round(max(current_confidence, target), 2)

    def _unique_slug(self, value: str) -> str:
        project_id = self._slugify(value)
        candidate = project_id
        suffix = 2
        while (self.projects_dir / candidate).exists():
            candidate = f"{project_id}-{suffix}"
            suffix += 1
        return candidate

    def _slugify(self, value: str) -> str:
        lowered = value.strip().lower()
        slug = re.sub(r"[^0-9a-z]+", "-", lowered).strip("-")
        if slug:
            return slug
        compact = re.sub(r"\s+", "", value.strip())
        fallback = "".join(f"{ord(char):x}" for char in compact[:6])
        return f"project-{fallback or 'untitled'}"

    def _object_dir(self, project_id: str, object_type: str) -> Path:
        if object_type not in OBJECT_DIRECTORIES:
            raise KeyError(f"Unsupported object type: {object_type}")
        return within(self.projects_dir, identifier(project_id), OBJECT_DIRECTORIES[object_type])

    def _unique_object_id(self, project_id: str, object_type: str, title: str) -> str:
        base = self._slugify(title) if title.strip() else object_type
        candidate = f"{object_type}-{base}"
        suffix = 2
        directory = self._object_dir(project_id, object_type)
        while (directory / f"{candidate}.md").exists():
            candidate = f"{object_type}-{base}-{suffix}"
            suffix += 1
        return candidate

    def _guess_links(
        self,
        project_id: str,
        project_title: str,
        summary: str,
        linked_object_ids: list[str],
        object_type: str = "note",
        template_inputs: dict[str, list[str]] | None = None,
    ) -> VaultLinkSet:
        object_index = {item.object_id: item for item in self.list_object_notes(project_id)}
        searchable = [summary, *(item for values in (template_inputs or {}).values() for item in values)]
        linked_notes = [object_index[item_id] for item_id in linked_object_ids if item_id in object_index]
        character_ids = [item.object_id for item in object_index.values() if item.object_type == "character" and self._contains_title(searchable, item.title)]
        relation_ids = [item.object_id for item in object_index.values() if item.object_type == "relation" and self._contains_title(searchable, item.title)]
        chapter_id = next((item.object_id for item in object_index.values() if item.object_type == "chapter" and self._contains_title(searchable, item.title)), None)
        scene_ids = [item.object_id for item in object_index.values() if item.object_type == "scene" and self._contains_title(searchable, item.title)]
        character_ids = self._merge_unique(character_ids, [item.object_id for item in linked_notes if item.object_type == "character"])
        relation_ids = self._merge_unique(relation_ids, [item.object_id for item in linked_notes if item.object_type == "relation"])
        scene_ids = self._merge_unique(scene_ids, [item.object_id for item in linked_notes if item.object_type == "scene"])
        if chapter_id is None:
            chapter_id = next((item.object_id for item in linked_notes if item.object_type == "chapter"), None)
        if object_type == "relation" and len(character_ids) < 2:
            character_ids = self._merge_unique(character_ids, [item.object_id for item in linked_notes if item.object_type == "character"])
        return VaultLinkSet(
            project_id=project_id,
            character_ids=self._merge_unique(character_ids),
            relation_ids=self._merge_unique(relation_ids),
            chapter_id=chapter_id,
            scene_ids=self._merge_unique(scene_ids),
            linked_object_ids=self._merge_unique(linked_object_ids),
        )

    def _linked_titles(self, project_id: str, linked_object_ids: list[str]) -> list[str]:
        if not linked_object_ids:
            return []
        index = {item.object_id: item.title for item in self.list_object_notes(project_id)}
        return [index[item_id] for item_id in linked_object_ids if item_id in index]

    def _sync_related_notes(self, note: ObjectNote) -> None:
        related_notes = self._resolve_related_notes(note)
        if note.object_type == "character":
            for relation in related_notes["relations"]:
                updated = self._append_template_value(relation, "关系双方", f"[[{note.title}]]")
                if updated:
                    self.save_object_note(relation, sync_related=False)
            for scene in related_notes["scenes"]:
                updated = self._append_template_value(scene, "参与角色", f"[[{note.title}]]")
                if updated:
                    self.save_object_note(scene, sync_related=False)
        elif note.object_type == "relation":
            participant_titles = [f"[[{item.title}]]" for item in related_notes["characters"]]
            for title in participant_titles:
                self._append_template_value(note, "关系双方", title)
            for character in related_notes["characters"]:
                updated = self._append_template_value(character, "关系网络", f"与 {self._other_character_titles(note, character.object_id)} 存在 [[{note.title}]]")
                if updated:
                    self.save_object_note(character, sync_related=False)
            for scene in related_notes["scenes"]:
                updated = self._append_template_value(scene, "关联关系", f"[[{note.title}]]")
                if updated:
                    self.save_object_note(scene, sync_related=False)
            self.save_object_note(note, sync_related=False)
        elif note.object_type == "chapter":
            for scene in related_notes["scenes"]:
                updated = self._append_template_value(scene, "关联章节", f"[[{note.title}]]")
                if updated:
                    scene.links.chapter_id = note.object_id
                    self.save_object_note(scene, sync_related=False)
        elif note.object_type == "scene":
            for chapter in related_notes["chapters"]:
                self._append_template_value(note, "关联章节", f"[[{chapter.title}]]")
            for relation in related_notes["relations"]:
                self._append_template_value(note, "关联关系", f"[[{relation.title}]]")
            if related_notes["characters"]:
                for character in related_notes["characters"]:
                    self._append_template_value(note, "参与角色", f"[[{character.title}]]")
            self.save_object_note(note, sync_related=False)
            for chapter in related_notes["chapters"]:
                updated = self._append_template_value(chapter, "关联场景", f"[[{note.title}]]")
                if updated:
                    self.save_object_note(chapter, sync_related=False)
            for relation in related_notes["relations"]:
                updated = self._append_template_value(relation, "关键场景", f"[[{note.title}]]")
                if updated:
                    self.save_object_note(relation, sync_related=False)
            if related_notes["relations"]:
                for character in related_notes["characters"]:
                    related_relation_titles = " / ".join(f"[[{item.title}]]" for item in related_notes["relations"])
                    updated = self._append_template_value(character, "关系网络", f"在 [[{note.title}]] 中牵动 {related_relation_titles}")
                    if updated:
                        self.save_object_note(character, sync_related=False)
        elif note.object_type in {"review", "note"}:
            advice_section = "后续建议" if note.object_type == "review" else "写法注意"
            value = f"参考 [[{note.title}]]"
            for character in related_notes["characters"]:
                updated = self._append_template_value(character, "写法注意", value)
                if updated:
                    self.save_object_note(character, sync_related=False)
            for relation in related_notes["relations"]:
                target_section = "推进方向" if note.object_type == "review" else "关键场景"
                updated = self._append_template_value(relation, target_section, value)
                if updated:
                    self.save_object_note(relation, sync_related=False)

    def _resolve_related_notes(self, note: ObjectNote) -> dict[str, list[ObjectNote]]:
        index = {item.object_id: item for item in self.list_object_notes(note.project_id)}
        linked = [index[item_id] for item_id in note.links.linked_object_ids if item_id in index]
        characters = self._merge_note_list(
            [index[item_id] for item_id in note.links.character_ids if item_id in index],
            [item for item in linked if item.object_type == "character"],
        )
        relations = self._merge_note_list(
            [index[item_id] for item_id in note.links.relation_ids if item_id in index],
            [item for item in linked if item.object_type == "relation"],
        )
        chapters = self._merge_note_list(
            [index[note.links.chapter_id]] if note.links.chapter_id and note.links.chapter_id in index else [],
            [item for item in linked if item.object_type == "chapter"],
        )
        scenes = self._merge_note_list(
            [index[item_id] for item_id in note.links.scene_ids if item_id in index],
            [item for item in linked if item.object_type == "scene"],
        )
        return {"characters": characters, "relations": relations, "chapters": chapters, "scenes": scenes}

    def _append_template_value(self, note: ObjectNote, section: str, value: str) -> bool:
        normalized = value.strip()
        if not normalized:
            return False
        existing = note.template_fields.setdefault(section, [])
        if any(item == normalized or self._same_link_target(item, normalized) for item in existing):
            return False
        existing.append(normalized)
        note.updated_at = date.today().isoformat()
        return True

    def _update_project_from_object(self, note: ObjectNote) -> None:
        project = self.get_project(note.project_id)
        if note.object_type in {"character", "relation"}:
            project.character_summary = self._append_summary(project.character_summary, [note.title])
        if note.object_type in {"chapter", "scene", "relation"}:
            project.outline_summary = self._append_summary(project.outline_summary, [note.title])
        if note.object_type == "scene":
            project.recent_focus = self._merge_unique(project.recent_focus, [f"场景联动：[[{note.title}]]"])
        project.updated_at = date.today().isoformat()
        self.save_project(project)

    def _contains_title(self, texts: list[str], title: str) -> bool:
        return any(title and title in text for text in texts if text)

    def _merge_note_list(self, *groups: list[ObjectNote]) -> list[ObjectNote]:
        merged: list[ObjectNote] = []
        seen: set[str] = set()
        for group in groups:
            for note in group:
                if note.object_id in seen:
                    continue
                seen.add(note.object_id)
                merged.append(note)
        return merged

    def _other_character_titles(self, relation: ObjectNote, character_id: str) -> str:
        index = {item.object_id: item.title for item in self.list_object_notes(relation.project_id)}
        others = [f"[[{index[item_id]}]]" for item_id in relation.links.character_ids if item_id in index and item_id != character_id]
        return " / ".join(others) or "相关角色"

    def _same_link_target(self, existing: str, incoming: str) -> bool:
        existing_links = set(re.findall(r"\[\[(.*?)\]\]", existing))
        incoming_links = set(re.findall(r"\[\[(.*?)\]\]", incoming))
        return bool(existing_links and incoming_links and existing_links == incoming_links)

    def _infer_object_type(self, task_type: str, content: str) -> str:
        if "角色" in content:
            return "character"
        if "关系" in content:
            return "relation"
        if "章节" in content:
            return "chapter"
        if "场景" in content or task_type == "generate_scene":
            return "scene"
        return "note"

    def _infer_discussion_object_type(self, selected_type: str, goal: str, content: str) -> str:
        if selected_type and selected_type != "auto":
            return selected_type
        text = f"{goal}\n{content}"
        if any(word in text for word in ("大纲", "主线", "结构", "开局")):
            return "outline"
        if any(word in text for word in ("章节", "推进")):
            return "chapter"
        if any(word in text for word in ("角色", "人物")):
            return "character"
        if any(word in text for word in ("关系", "拉扯", "误解", "对手戏")):
            return "relation"
        if any(word in text for word in ("场景", "一段戏", "重逢", "对话场")):
            return "scene"
        return "note"

    def _draft_title(self, object_type: str, content: str, goal: str) -> str:
        basis = goal.strip() or content.strip().splitlines()[0]
        basis = re.sub(r"\s+", " ", basis)[:18].strip() or OBJECT_LABELS.get(object_type, "对象")
        return f"{OBJECT_LABELS.get(object_type, '对象')}-{basis}"

    def _append_summary(self, existing: str, titles: list[str]) -> str:
        merged = self._merge_unique([item for item in existing.split("；") if item], [f"[[{title}]]" for title in titles])
        return "；".join(merged)

    def _titles_for_type(self, drafts: list[dict[str, str]], object_type: str) -> list[str]:
        return [str(item.get("title", "")) for item in drafts if item.get("object_type") == object_type and item.get("title")]

    def _resolve_context_sources(self, context_sources: list[str], has_draft_context: bool) -> list[str]:
        sources = self._merge_unique(context_sources)
        if not sources:
            sources = ["project_summary", "outline"]
        if has_draft_context and "draft_editor" not in sources:
            sources.append("draft_editor")
        return sources

    def _notes_as_context(self, notes: list[ObjectNote], compact: bool = False) -> list[dict[str, str | list[str] | dict[str, list[str]]]]:
        if compact:
            return [
                {
                    "object_id": note.object_id,
                    "object_type": note.object_type,
                    "title": note.title,
                    "summary": note.summary[:120],
                }
                for note in notes[:12]
            ]
        return [
            {
                "object_id": note.object_id,
                "object_type": note.object_type,
                "title": note.title,
                "summary": note.summary,
                "tags": note.tags,
                "template_fields": note.template_fields,
            }
            for note in notes[:12]
        ]

    def _project_summary_block(self, project: WritingProject) -> str:
        parts = [project.concept.strip(), project.style_goal.strip(), project.current_stage.strip()]
        return " / ".join([part for part in parts if part])

    def _resolve_reference_note(self, project_id: str, object_id: str | None) -> ObjectNote | None:
        if not object_id:
            return None
        for note in self.list_object_notes(project_id):
            if note.object_id == object_id:
                return note
        return None

    def _discussion_template_inputs(
        self,
        draft_type: str,
        goal: str,
        constraints: list[str],
        options: list[str],
        requirements: list[str],
        reference: ObjectNote | None,
    ) -> dict[str, list[str]]:
        if draft_type == "outline":
            return {
                "主线": [goal or "待补充"],
                "支线": options[:2],
                "节奏节点": constraints[:3] or requirements[:3],
            }
        if draft_type == "chapter":
            return {
                "章节目标": [goal or "待补充"],
                "推进内容": options[:3],
                "结尾落点": requirements[:2],
            }
        if draft_type == "character":
            return {
                "身份定位": [goal or "讨论中提炼"],
                "核心矛盾": requirements[:2],
                "写法注意": constraints[:3],
            }
        if draft_type == "relation":
            relation_side = [f"来源对象：[[{reference.title}]]"] if reference else []
            return {
                "关系双方": relation_side,
                "张力来源": requirements[:2],
                "推进方向": options[:3],
            }
        if draft_type == "scene":
            return {
                "场景目标": [goal or "待补充"],
                "冲突点": requirements[:2],
                "关联关系": [f"来源对象：[[{reference.title}]]"] if reference else [],
            }
        return {
            "观察": [goal or "讨论沉淀"],
            "待补充": options[:2],
            "后续问题": constraints[:2] or requirements[:2],
        }

    def _parse_csv(self, raw: str) -> list[str]:
        return [item.strip() for item in raw.split(",") if item.strip()]

    def _tail_lines(self, raw: str, count: int) -> list[str]:
        lines = [line for line in raw.splitlines() if line.strip()]
        return lines[-count:]

    def _split_records(self, raw: str) -> list[list[str]]:
        blocks: list[list[str]] = []
        current: list[str] = []
        for line in raw.splitlines():
            if line.startswith("## "):
                if current:
                    blocks.append(current)
                current = [line]
            elif current:
                current.append(line)
        if current:
            blocks.append(current)
        return blocks

    def _parse_bullet_fields(self, lines: list[str]) -> dict[str, str]:
        fields: dict[str, str] = {}
        for line in lines:
            stripped = line.strip()
            if not stripped.startswith("- ") or "：" not in stripped:
                continue
            key, value = stripped[2:].split("：", 1)
            fields[key.strip()] = value.strip()
        return fields

    def _write_memory_reviews(self, records: list[MemoryReviewRecord]) -> None:
        path = self.profile_dir / "memory_reviews.md"
        lines = ["# 记忆审阅记录", ""]
        for record in records:
            lines.extend(
                [
                    f"## {record.review_id}",
                    "",
                    f"- 日期：{record.created_at}",
                    f"- 状态：{record.status}",
                    f"- 会话：{record.related_session_id or '无'}",
                    f"- 作品：{record.related_project_id or '无'}",
                    f"- 内容：{record.note}",
                    f"- 修正内容：{record.revised_note or '无'}",
                    "",
                ]
            )
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    def _normalize_template_fields(
        self,
        object_type: str,
        template_inputs: dict[str, list[str]] | None,
        summary: str,
    ) -> dict[str, list[str]]:
        normalized = {section: [] for section in OBJECT_TEMPLATE_SECTIONS.get(object_type, [])}
        if template_inputs:
            for key, value in template_inputs.items():
                if key in normalized:
                    normalized[key] = [item.strip() for item in value if item.strip()]
        if object_type == "character":
            normalized["身份定位"] = normalized["身份定位"] or [summary[:60] or "待补充"]
            normalized["写法注意"] = normalized["写法注意"] or ["优先通过动作和留白暴露情绪。"]
        elif object_type == "relation":
            normalized["当前状态"] = normalized["当前状态"] or [summary[:60] or "待补充"]
            normalized["张力来源"] = normalized["张力来源"] or ["双方各自压抑真实诉求。"]
        elif object_type == "chapter":
            normalized["章节目标"] = normalized["章节目标"] or [summary[:60] or "待补充"]
            normalized["情绪走向"] = normalized["情绪走向"] or ["从克制进入更明显的波动。"]
        elif object_type == "scene":
            normalized["场景目标"] = normalized["场景目标"] or [summary[:60] or "待补充"]
            normalized["冲突点"] = normalized["冲突点"] or ["表面平静下的关系拉扯。"]
        return normalized

    def _draft_template_inputs(self, object_type: str, content: str, goal: str, takeaways: list[str]) -> dict[str, list[str]]:
        if object_type == "character":
            return {
                "身份定位": [goal or "待确认身份定位"],
                "核心矛盾": [content[:60]],
                "写法注意": takeaways[:2] or ["保持表达克制，不要解释过满。"],
            }
        if object_type == "relation":
            return {
                "当前状态": [goal or "待确认关系状态"],
                "张力来源": [content[:60]],
                "推进方向": takeaways[:2],
            }
        if object_type == "chapter":
            return {
                "章节目标": [goal or "待确认章节目标"],
                "推进内容": [content[:60]],
                "结尾落点": takeaways[:1],
            }
        if object_type == "scene":
            return {
                "场景目标": [goal or "待确认场景目标"],
                "冲突点": [content[:60]],
                "情绪温度": takeaways[:1] or ["克制但有暗流。"],
            }
        return {"观察": [content[:60]], "待补充": takeaways[:2]}
