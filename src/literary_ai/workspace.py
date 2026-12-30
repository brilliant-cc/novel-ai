"""Read models and orchestration shared by the six workspaces."""
from __future__ import annotations

import json
from dataclasses import replace

from .memory import OBJECT_TEMPLATE_SECTIONS
from .models import utc_now_iso
from .provider import OpenAICompatibleProvider
from .storage import WorkspaceError, identifier, revision, within, write_lock

SETTINGS = ("concept", "style_goal", "world_summary", "character_summary", "outline_summary", "current_stage")


class WorkspaceService:
    def __init__(self, app):
        self.memory, self.sessions = app.memory, app.sessions
        self.planning, self.candidates = app.planning, app.candidates
        self.runtime = app.provider_runtime
        self.model = app.config.llm_model if self.runtime.runtime_mode == "remote" else None
        self.model_source = app.config.model_source
        self.wire_api = app.config.llm_wire_api if self.model else None
        self.responses_stream = isinstance(self.runtime.provider, OpenAICompatibleProvider) and self.runtime.provider.responses_stream

    def test_model(self) -> dict:
        # A manual check must never include a project, start a session or save a candidate.
        provider = self.runtime.provider
        if not isinstance(provider, OpenAICompatibleProvider):
            raise WorkspaceError("model_unavailable", "当前为本地模式，请先配置远程模型。")
        provider.chat("这是连接测试。", "请只回复 OK。", structured=False)
        return {"ok": True, "message": "模型已返回文本。测试未发送作品内容；如写作仍失败，请检查本次要求和所选上下文。"}

    def overview(self, project_id: str) -> dict:
        project = self.memory.get_project(project_id)
        plans = self.planning.listing(project_id)
        drafts = self.memory.list_draft_chapters(project_id)
        recent = self.memory.recent_chapter_number(project_id, drafts)
        candidates = self.candidates.listing(project_id)
        sessions = [{"session_id": s.session_id, "title": s.title, "status": s.status,
                     "task_type": s.messages[0].task_type, "updated_at": s.updated_at}
                    for s in self.sessions.list_sessions() if s.project_id == project_id and s.messages]
        counts = {kind: sum(n["kind"] == kind for n in plans["plans"]) for kind in ("volume", "arc", "chapter", "scene")}
        counts.update(drafts=len(drafts), words=sum(d.word_count for d in drafts),
                      pending=sum(c["status"] == "pending" for c in candidates),
                      completed=sum(n["status"] == "done" for n in plans["plans"]))
        return {"project": project.to_dict(), "stats": counts, **plans, "candidates": candidates,
                "drafts": [d.to_dict() for d in drafts], "recent_chapter": recent,
                "objects": [n.to_dict() for n in self.memory.list_object_notes(project_id)],
                "templates": OBJECT_TEMPLATE_SECTIONS, "provider": self.runtime.active_provider,
                "model": self.model, "model_source": self.model_source, "wire_api": self.wire_api,
                "responses_stream": self.responses_stream,
                "agent_available": self.runtime.runtime_mode == "remote",
                "sessions": sorted(sessions, key=lambda s: s["updated_at"], reverse=True)}

    def project(self, data: dict, project_id: str | None = None) -> dict:
        fields = {k: data[k].strip() for k in SETTINGS if k in data}
        with write_lock:
            if not project_id:
                title = data.get("title", "").strip()
                if not title or len(title.splitlines()) != 1:
                    raise WorkspaceError("invalid_title", "请输入作品名称。")
                return self.memory.create_project(title, **fields).to_dict()
            project = self.memory.get_project(project_id)
            if project.project_id != project_id:
                raise WorkspaceError("project_mismatch", "作品属性与目录名称不一致，请检查 project.md。", 409)
            updated = replace(project, **fields, updated_at=utc_now_iso())
            self.memory.save_project(updated)
            return updated.to_dict()

    def create_object(self, project_id: str, data: dict) -> dict:
        with write_lock:
            return self.memory.create_object_note(
                project_id, data.get("object_type", "note"), data.get("title", ""), data.get("summary", ""),
                data.get("linked_object_ids", []), data.get("tags", []), data.get("template_inputs", {}),
            ).to_dict()

    def draft(self, project_id: str, action: str, data: dict, number: int | None = None) -> dict:
        with write_lock:
            self.memory.get_project(project_id)
            if action == "create":
                return self.memory.create_draft_chapter(project_id, data.get("title", "")).to_dict()
            if action == "import":
                return self.memory.import_draft_from_file(project_id, data.get("source_path", "")).to_dict()
            if action == "delete":
                self.memory.delete_draft_chapter(project_id, number)
                return {"ok": True}
            if not isinstance(data.get("content"), str):
                raise WorkspaceError("missing_content", "缺少草稿正文。")
            chapter = self.memory.save_draft_chapter(project_id, number, data.get("title", ""),
                                                     data["content"], data.get("revision"))
            return {"ok": True, "word_count": chapter.word_count, "updated_at": chapter.updated_at,
                    "revision": revision(self.memory.draft_path(project_id, number).read_bytes())}

    def _attach(self, response: dict, data: dict, operation: str, content: str, source: str) -> dict:
        project_id = data.get("project_id")
        if project_id:
            context = {"tool": source, "session_id": response.get("session", {}).get("session_id")}
            response["candidate"] = self.candidates.create(project_id, operation, content, context,
                                                          chapter_number=data.get("chapter_number"))
        return response

    def chat(self, data: dict) -> dict:
        project_id = data.get("project_id") or None
        if project_id:
            self.memory.get_project(project_id)
        if data.get("session_id"):
            session_id = identifier(data["session_id"])
            session = self.sessions.sessions.get(session_id)
            if session and (session.project_id != project_id or session.status != "active"):
                raise WorkspaceError("inactive_session", "会话已归档或属于另一作品，请新建会话。", 409)
        if data.get("mode") == "agent":
            result = self.sessions.send_message_agent(data.get("content", ""), data.get("session_id"),
                                                      project_id, data.get("goal", ""))
            if result.get("error"):
                raise WorkspaceError("agent_unavailable", result["error"])
            if not result.get("session", {}).get("session_id") or not result.get("agent_result"):
                raise WorkspaceError("agent_invalid_response", "Agent 返回不完整，请重试。", 502)
            return self._attach(result, data, "brainstorm", result["session"]["messages"][-1]["content"], "agent")
        keys = ("input_type", "mode", "task_type", "session_id", "allow_rewrite", "goal", "constraints",
                "target_object_type", "target_object_id", "linked_object_ids", "context_sources",
                "context_object_ids", "draft_context")
        reply = self.sessions.send_message(data.get("content", ""), project_id=project_id,
                                           **{k: data[k] for k in keys if k in data})
        task = reply.assistant_message.task_type
        # 作品讨论和作者画像对话属于会话工具，不是正文生成结果。
        # 它们必须保留在 session 中，避免在候选区出现一份无法安全写入章节的“候选”。
        if task in {"project_discussion", "discuss"}:
            return reply.to_dict()
        op = {"rewrite_fragment": "rewrite", "generate_scene": "generate", "analyze_fragment": "analyze"}
        return self._attach(reply.to_dict(), data, op.get(task, "brainstorm"), reply.assistant_message.content, task)

    def tool(self, tool: str, data: dict) -> dict:
        project_id = data.get("project_id")
        context = self.memory.load_project_context(project_id) if project_id else None
        if tool == "rewrite":
            result = self.sessions.rewrite(data.get("content", ""), data.get("styles"), project_id).to_dict()
            if result["rewrite_versions"]:
                return self._attach(result, data, "rewrite", result["rewrite_versions"][0]["rewrite_text"], tool)
            return result
        if tool == "foreshadowing":
            chapters = []
            for number in data.get("chapter_numbers", []):
                ch = self.memory.get_draft_chapter(project_id, int(number))
                chapters.append({"chapter_number": ch.chapter_number, "content": ch.content})
            result = self.runtime.provider.check_foreshadowing(context, chapters)
        else:
            number = data.get("chapter_number")
            text = data.get("chapter_text", "")
            if not text and number and project_id:
                text = self.memory.get_draft_chapter(project_id, int(number)).content
            result = self.runtime.provider.analyze_pacing(text, number, context)
        return self._attach(result, data, "analyze", json.dumps(result, indent=2, ensure_ascii=False), tool)

    def close(self, session_id: str) -> dict:
        session = self.sessions.get_session(session_id)
        if session.status != "archived":
            session = self.sessions.close_session(session_id)
        if not session.latest_vault_write or not session.latest_vault_write.success:
            raise WorkspaceError("vault_write_failed", "归档未全部写入，请检查归档记录。", 500)
        return session.to_dict()

    def read_file(self, path: str) -> dict:
        file = within(self.memory.vault_dir, path)
        if file.suffix.lower() != ".md" or not file.is_file():
            raise WorkspaceError("file_not_found", "未找到该 Markdown 文件。", 404)
        return {"content": file.read_text(encoding="utf-8")}
