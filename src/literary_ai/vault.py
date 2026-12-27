from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .memory import MemoryRepository
from .models import ChatSession, ProfileEvidence, SessionDigest, VaultWriteResult


def _yaml_frontmatter(meta: dict) -> str:
    """生成 YAML frontmatter 块，手写实现，避免引入 pyyaml 依赖。"""
    lines = ["---"]
    for k, v in meta.items():
        if v is None or v == "":
            continue
        if isinstance(v, list):
            rendered = ", ".join(json.dumps(str(x), ensure_ascii=False) for x in v)
            lines.append(f"{k}: [{rendered}]")
        elif isinstance(v, bool):
            lines.append(f"{k}: {'true' if v else 'false'}")
        elif isinstance(v, (int, float)):
            lines.append(f"{k}: {v}")
        else:
            lines.append(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines)


class VaultAdapter:
    def __init__(self, repository: MemoryRepository) -> None:
        self.repository = repository

    def preview(self, session: ChatSession, digest: SessionDigest | None) -> dict:
        if self._is_project_discussion(session):
            planned_note = self._discussion_target_path(session)
            planned_files = [str(planned_note)]
            if digest:
                planned_files.extend(self._discussion_object_paths(session, digest))
            note = "会话尚未归档，讨论结果会沉淀为讨论笔记和对象草稿，不会更新作者画像。"
            if session.project_id:
                project = self.repository.get_project(session.project_id)
                note = f"会话尚未归档，讨论结果将写入《{project.title}》的 notes，并生成对象草稿。"
            return {
                "session_id": session.session_id,
                "title": session.title,
                "project_id": session.project_id,
                "planned_files": planned_files,
                "note": note if digest is None else "",
                "summary": digest.summary if digest is not None else "",
                "discussion_goal": digest.discussion_goal if digest else "",
                "discussion_constraints": digest.discussion_constraints if digest else [],
                "discussion_requirements": digest.discussion_requirements if digest else [],
                "discussion_object_drafts": digest.discussion_object_drafts if digest else [],
                "suggested_revision_summary": digest.discussion_summary if digest else "",
            }

        planned_files = [
            str(self.repository.sessions_dir / f"{session.session_id}.md"),
            str(self.repository.outputs_dir / f"{session.session_id}.json"),
            str(self.repository.evidence_dir / f"{date.today().isoformat()}-{session.session_id}.md"),
            str(self.repository.profile_dir / "pending" / f"profile-{session.session_id}.md"),
            str(self.repository.profile_dir / "profile_updates.md"),
            str(self.repository.profile_dir / "memory_reviews.md"),
        ]
        if session.project_id:
            project_root = self.repository.projects_dir / session.project_id
            planned_files.extend(
                [
                    str(project_root / "project.md"),
                    str(project_root / "scenes" / f"{session.session_id}.md"),
                    str(project_root / "outputs" / f"{session.session_id}.json"),
                ]
            )
        if digest and digest.object_drafts:
            planned_files.extend(self._object_paths(session.project_id or "", digest.object_drafts))
        if digest is None:
            return {
                "session_id": session.session_id,
                "title": session.title,
                "project_id": session.project_id,
                "planned_files": planned_files,
                "note": "会话尚未归档，没有可预览的写入内容。",
            }
        return {
            "session_id": session.session_id,
            "title": session.title,
            "project_id": session.project_id,
            "planned_files": planned_files,
            "summary": digest.summary,
        }

    def write_session_artifacts(self, session: ChatSession, digest: SessionDigest) -> VaultWriteResult:
        if self._is_project_discussion(session):
            return self._write_project_discussion_artifacts(session, digest)

        errors: list[str] = []
        written_files: list[str] = []
        try:
            session_path = self.repository.sessions_dir / f"{session.session_id}.md"
            session_path.write_text(self._render_session_digest(session, digest), encoding="utf-8")
            written_files.append(str(session_path))
        except OSError as exc:
            errors.append(f"写入会话总结失败：{exc}")
        try:
            output_path = self.repository.outputs_dir / f"{session.session_id}.json"
            output_path.write_text(json.dumps(digest.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            written_files.append(str(output_path))
        except OSError as exc:
            errors.append(f"写入结构化输出失败：{exc}")
        try:
            evidence_path = self.repository.evidence_dir / f"{date.today().isoformat()}-{session.session_id}.md"
            evidence_path.write_text(self._render_evidence(session), encoding="utf-8")
            written_files.append(str(evidence_path))
        except OSError as exc:
            errors.append(f"写入证据记录失败：{exc}")
        try:
            merged = self.repository.merge_profile_update(digest.profile_update)
            pending_path = self.repository.stage_profile_update(merged, session.session_id)
            written_files.append(str(pending_path))
        except OSError as exc:
            errors.append(f"暂存候选画像失败：{exc}")
        try:
            update_path = self.repository.profile_dir / "profile_updates.md"
            update_path.write_text(self._append_profile_update(update_path, digest), encoding="utf-8")
            written_files.append(str(update_path))
        except OSError as exc:
            errors.append(f"写入画像更新建议失败：{exc}")
        if session.project_id:
            try:
                project_root = self.repository.projects_dir / session.project_id
                scene_path = project_root / "scenes" / f"{session.session_id}.md"
                scene_path.write_text(self._render_project_scene(session, digest), encoding="utf-8")
                written_files.append(str(scene_path))
            except OSError as exc:
                errors.append(f"写入作品场景记录失败：{exc}")
            try:
                project_output = self.repository.projects_dir / session.project_id / "outputs" / f"{session.session_id}.json"
                project_output.write_text(json.dumps(digest.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
                written_files.append(str(project_output))
            except OSError as exc:
                errors.append(f"写入作品结构化输出失败：{exc}")
            written_files.extend(self._existing_object_paths(session.project_id, digest.object_drafts, errors))
        success = not errors
        summary = "已把结构化会话结果写入 vault。" if success else "写入 vault 时出现部分失败。"
        return VaultWriteResult(
            session_id=session.session_id,
            success=success,
            written_files=written_files,
            skipped_full_conversation=not session.archive_policy.store_full_conversation,
            summary=summary,
            errors=errors,
        )

    def _write_project_discussion_artifacts(self, session: ChatSession, digest: SessionDigest) -> VaultWriteResult:
        errors: list[str] = []
        written_files: list[str] = []
        target_path = self._discussion_target_path(session)
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(self._render_discussion_note(session, digest), encoding="utf-8")
            written_files.append(str(target_path))
        except OSError as exc:
            errors.append(f"写入作品讨论草稿失败：{exc}")
        if session.project_id:
            written_files.extend(self._existing_object_paths(session.project_id, digest.discussion_object_drafts, errors))
        success = not errors
        summary = "已把作品讨论结果写入草稿区。" if success else "写入作品讨论草稿时出现部分失败。"
        return VaultWriteResult(
            session_id=session.session_id,
            success=success,
            written_files=written_files,
            skipped_full_conversation=True,
            summary=summary,
            errors=errors,
        )

    def _render_session_digest(self, session: ChatSession, digest: SessionDigest) -> str:
        frontmatter = _yaml_frontmatter(
            {
                "type": "session_digest",
                "session_id": session.session_id,
                "project_id": session.project_id or "",
                "input_type": digest.dominant_input_type,
                "created_at": date.today().isoformat(),
                "status": session.status,
                "tags": ["literary-ai", "session", digest.dominant_input_type or "unspecified"],
            }
        )
        lines = [
            f"# {digest.title}",
            "",
            f"- 会话：{session.session_id}",
            f"- 状态：{session.status}",
            f"- 主输入类型：{digest.dominant_input_type}",
            f"- 关联作品：{session.project_id or '无'}",
            "",
            "## 关键信号",
            "",
        ]
        lines.extend([f"- {signal}" for signal in digest.key_signals] or ["- 暂无"])
        lines.extend(["", "## 高权重摘录", ""])
        lines.extend([f"> {quote}" for quote in digest.selected_quotes] or ["> 暂无"])
        lines.extend(["", "## 写作收获", ""])
        lines.extend([f"- {item}" for item in digest.writing_takeaways] or ["- 暂无"])
        lines.extend(["", "## 待确认理解", ""])
        lines.extend([f"- {item}" for item in digest.pending_understandings] or ["- 暂无"])
        lines.extend(["", "## 沉淀对象", ""])
        lines.extend([f"- {item.get('object_type')} / [[{item.get('title', '未命名对象')}]]" for item in digest.object_drafts] or ["- 暂无"])
        lines.extend(["", "## 最终总结", "", digest.summary, ""])
        return frontmatter + "\n".join(lines)

    def _render_evidence(self, session: ChatSession) -> str:
        frontmatter = _yaml_frontmatter(
            {
                "type": "evidence",
                "session_id": session.session_id,
                "project_id": session.project_id or "",
                "created_at": date.today().isoformat(),
                "tags": ["literary-ai", "evidence"],
            }
        )
        evidence: list[ProfileEvidence] = []
        for message in session.messages:
            evidence.extend(message.evidence_candidates)
        lines = ["# 证据记录", "", f"## {date.today().isoformat()}", ""]
        if not evidence:
            lines.append("- 本次会话没有生成明确的证据候选。")
            return frontmatter + "\n".join(lines)
        for item in evidence:
            evidence_id = item.evidence_id if item.evidence_id.startswith("EVIDENCE-") else f"EVIDENCE-{item.evidence_id}"
            lines.extend(
                [
                    f"### {evidence_id}",
                    "",
                    f"- 日期：{item.created_at}",
                    f"- 会话：{session.session_id}",
                    f"- 类型：{item.input_type}",
                    f"- 立场：{item.stance}",
                    f"- 标签：{', '.join(item.tags)}",
                    f"- 权重：{item.weight}",
                    f"- 触发文本：{item.trigger_text}",
                    f"- 原因：{item.reason}",
                    "",
                ]
            )
        return frontmatter + "\n".join(lines).strip() + "\n"

    def _append_profile_update(self, update_path: Path, digest: SessionDigest) -> str:
        if update_path.exists():
            existing = update_path.read_text(encoding="utf-8")
        else:
            existing = (
                _yaml_frontmatter(
                    {
                        "type": "profile_update_log",
                        "tags": ["literary-ai", "profile-log"],
                    }
                )
                + "# 画像更新记录\n"
            )
        proposal = digest.profile_update
        if proposal is None:
            return existing
        block = [
            "",
            f"## {date.today().isoformat()} / {digest.session_id}",
            "",
            f"- 会话标题：{digest.title}",
            f"- 稳定偏好：{', '.join(proposal.stable_preferences) or '暂无'}",
            f"- 新浮现偏好：{', '.join(proposal.emerging_preferences) or '暂无'}",
            f"- 反向偏好：{', '.join(proposal.anti_preferences) or '暂无'}",
            f"- 冲突项：{', '.join(proposal.conflicts) or '暂无'}",
            f"- 叙事偏好：{', '.join(proposal.narrative_preferences) or '暂无'}",
            f"- 关系偏好：{', '.join(proposal.relationship_patterns) or '暂无'}",
            f"- 常写主题：{', '.join(proposal.preferred_themes) or '暂无'}",
            f"- 写作弱点：{', '.join(proposal.writing_weaknesses) or '暂无'}",
            f"- 改写偏好：{', '.join(proposal.rewrite_preferences) or '暂无'}",
            f"- 置信说明：{'；'.join(proposal.confidence_notes) or '暂无'}",
            f"- 摘要：{proposal.summary}",
            "",
        ]
        return existing.rstrip() + "\n" + "\n".join(block)

    def _render_discussion_note(self, session: ChatSession, digest: SessionDigest) -> str:
        project_title = "未绑定作品"
        related_line = "- 当前未绑定具体作品，先作为待整理创意保存。"
        if session.project_id:
            project = self.repository.get_project(session.project_id)
            project_title = project.title
            related_line = f"- 关联作品：[[{project.title}]]"
        linked_ids = [
            str(item.get("object_id", ""))
            for item in digest.discussion_object_drafts
            if item.get("object_id")
        ]
        frontmatter = _yaml_frontmatter(
            {
                "type": "work_discussion",
                "session_id": session.session_id,
                "project_id": session.project_id or "",
                "created_at": date.today().isoformat(),
                "discussion_goal": digest.discussion_goal,
                "linked_object_ids": linked_ids,
                "tags": [
                    "literary-ai",
                    "discussion",
                    f"project:{session.project_id}" if session.project_id else "inbox",
                ],
            }
        )
        lines = [
            f"# {digest.title}",
            "",
            f"- 会话：{session.session_id}",
            related_line,
            "",
            "## 本轮讨论主题",
            "",
            f"- {digest.discussion_summary or digest.summary}",
            "",
            "## 本轮目标需求",
            "",
        ]
        lines.extend([f"- {item}" for item in digest.discussion_requirements] or ["- 暂无"])
        lines.extend(["", "## 当前讨论对象", ""])
        current_object = " / ".join(
            [
                item
                for item in [
                    digest.discussion_goal,
                    *digest.discussion_constraints,
                ]
                if item
            ]
        )
        lines.append(f"- {current_object or '暂无'}")
        lines.extend(["", "## 当前设定摘要", ""])
        lines.extend([f"> {quote}" for quote in digest.selected_quotes] or ["> 暂无"])
        lines.extend(["", "## 讨论后的建议版本", ""])
        lines.append(f"- {digest.discussion_summary or '暂无'}")
        lines.extend(["", "## 候选方案", ""])
        lines.extend([f"- {item}" for item in digest.discussion_options] or ["- 暂无"])
        lines.extend(["", "## 风险与取舍", ""])
        lines.extend([f"- {item}" for item in digest.writing_takeaways] or ["- 暂无"])
        lines.extend(["", "## 下一步问题", ""])
        lines.extend([f"- {item}" for item in digest.discussion_next_questions] or ["- 暂无"])
        lines.extend(["", "## 已生成草稿对象", ""])
        lines.extend(
            [f"- {item.get('object_type', 'note')} / [[{item.get('title', '未命名对象')}]]" for item in digest.discussion_object_drafts]
            or ["- 暂无"]
        )
        lines.extend(["", "## 讨论备注", "", f"- 归档位置：{project_title}", ""])
        return frontmatter + "\n".join(lines)

    def _render_project_scene(self, session: ChatSession, digest: SessionDigest) -> str:
        frontmatter = _yaml_frontmatter(
            {
                "type": "project_scene",
                "session_id": session.session_id,
                "project_id": session.project_id or "",
                "created_at": date.today().isoformat(),
                "tags": [
                    "literary-ai",
                    "scene",
                    f"project:{session.project_id}" if session.project_id else "unscoped",
                ],
            }
        )
        lines = [
            f"# {digest.title}",
            "",
            f"- 作品：{session.project_id}",
            f"- 会话：{session.session_id}",
            f"- 任务摘要：{digest.summary}",
            "",
            "## 写作收获",
            "",
        ]
        lines.extend([f"- {item}" for item in digest.writing_takeaways] or ["- 暂无"])
        lines.extend(["", "## 关键片段", ""])
        lines.extend([f"> {quote}" for quote in digest.selected_quotes] or ["> 暂无"])
        return frontmatter + "\n".join(lines).rstrip() + "\n"

    def _dir_for_type(self, object_type: str) -> str:
        mapping = {
            "character": "characters",
            "relation": "relations",
            "chapter": "chapters",
            "scene": "scenes",
            "outline": "outline",
            "note": "notes",
            "review": "reviews",
            "output": "outputs",
        }
        return mapping.get(object_type, "notes")

    def _object_paths(self, project_id: str, object_items: list[dict]) -> list[str]:
        paths: list[str] = []
        for item in object_items:
            object_type = str(item.get("object_type", "note"))
            object_id = str(item.get("object_id", "draft"))
            paths.append(str(self.repository.projects_dir / project_id / self._dir_for_type(object_type) / f"{object_id}.md"))
        return paths

    def _existing_object_paths(self, project_id: str, object_items: list[dict], errors: list[str]) -> list[str]:
        written_files: list[str] = []
        for item in object_items:
            try:
                note = self.repository.get_object_note(project_id, str(item.get("object_type")), str(item.get("object_id")))
                written_files.append(str(self.repository.projects_dir / project_id / self._dir_for_type(note.object_type) / f"{note.object_id}.md"))
            except (OSError, KeyError) as exc:
                errors.append(f"登记对象草稿写入失败：{exc}")
        return written_files

    def _discussion_object_paths(self, session: ChatSession, digest: SessionDigest) -> list[str]:
        if not session.project_id:
            return []
        return self._object_paths(session.project_id, digest.discussion_object_drafts)

    def _is_project_discussion(self, session: ChatSession) -> bool:
        return any(message.role == "user" and message.task_type == "project_discussion" for message in session.messages)

    def _discussion_target_path(self, session: ChatSession) -> Path:
        filename = f"discussion-{session.session_id}.md"
        if session.project_id:
            return self.repository.projects_dir / session.project_id / "notes" / filename
        return self.repository.inbox_dir / filename
