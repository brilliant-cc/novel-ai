"""Persist model results outside the Vault. Only an explicit apply may publish prose."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from .context_budget import Section, pack
from .models import ChatMessage, GenerationCandidate, utc_now_iso
from .planning import PlanningService
from .provider import OpenAICompatibleProvider
from .storage import WorkspaceError, atomic_write, identifier, revision, within, write_lock

TASKS = {"generate": "generate_scene", "rewrite": "rewrite_fragment", "analyze": "analyze_fragment",
         "brainstorm": "brainstorm"}
INSTRUCTIONS = {"generate": "按作者要求写小说正文。有草稿时衔接下文，有场景计划时遵循计划，不要标题、分析或说明。",
                "rewrite": "改写原文，保留情节和事实，仅输出改写后的文本。",
                "analyze": "分析片段中的叙事、情绪和潜台词，给出具体建议。",
                "brainstorm": "按要求提出具体可用的创作方案或规划草案。"}
DEFAULT_SOURCES = ["project_summary", "outline", "characters", "relations", "chapter", "scene", "profile", "draft_editor"]


class CandidateService:
    def __init__(self, config, planning: PlanningService, provider):
        self.root = config.data_dir / "candidates"
        self.planning = planning
        self.memory = planning.memory
        self.provider = provider
        self.budget = config.max_ctx - config.ctx_reserve

    def _path(self, candidate: GenerationCandidate) -> Path:
        return within(self.root, identifier(candidate.project_id), identifier(candidate.candidate_id) + ".json")

    def _save(self, candidate: GenerationCandidate, *, create=False) -> dict:
        candidate.updated_at = utc_now_iso()
        atomic_write(self._path(candidate), json.dumps(candidate.to_dict(), ensure_ascii=False, indent=2), create=create)
        return candidate.to_dict()

    def create(self, project_id: str, operation: str, content: str, context: dict, **targets) -> dict:
        self.memory.get_project(project_id)
        if operation not in TASKS or not isinstance(content, str) or not content.strip():
            raise WorkspaceError("invalid_candidate", "请检查任务类型和候选文本。")
        candidate = GenerationCandidate(uuid4().hex, project_id, operation, content, context, **targets)
        return self._save(candidate, create=True)

    def _read(self, path: Path) -> GenerationCandidate:
        c = GenerationCandidate(**json.loads(path.read_text(encoding="utf-8")))
        if self._path(c) != path:
            raise WorkspaceError("candidate_mismatch", "候选所属作品与文件不一致。", 409)
        # A previous process may have stopped between the two atomic publications.
        if c.status == "pending" and c.application:
            target = self.memory.draft_path(c.project_id, c.chapter_number)
            actual = revision(target.read_bytes()) if target.is_file() else None
            if actual == c.application["after"]:
                c.status = "accepted"
            elif actual == c.application["before"]:
                if actual is None:
                    c.chapter_number = None  # An interrupted first publication can be retried.
                c.application = None
            else:
                raise WorkspaceError("check_draft", "写入被中断且章节已变化，请先核对草稿，避免重复追加。", 409)
            self._save(c)
        return c

    def _find(self, candidate_id: str) -> GenerationCandidate:
        path = next(self.root.glob(f"*/{identifier(candidate_id)}.json"), None)
        if not path:
            raise WorkspaceError("candidate_not_found", "候选不存在。", 404)
        return self._read(path)

    def listing(self, project_id: str) -> list[dict]:
        with write_lock:
            items = []
            for path in within(self.root, identifier(project_id)).glob("*.json"):
                c = self._read(path)
                items.append({"candidate_id": c.candidate_id, "operation": c.operation, "status": c.status,
                              "preview": c.content[:80], "chapter_number": c.chapter_number,
                              "updated_at": c.updated_at, "scene_plan_id": c.scene_plan_id})
            return sorted(items, key=lambda x: x["updated_at"], reverse=True)

    def generate(self, project_id: str, data: dict) -> dict:
        operation = data.get("operation", "generate")
        instruction = data.get("prompt", data.get("content", "")).strip()
        if operation not in TASKS or not (instruction or (operation == "generate" and data.get("scene_plan_id"))):
            raise WorkspaceError("invalid_task", "请选择任务并填写片段或要求。")
        sources = data.get("context_sources", DEFAULT_SOURCES)
        if not isinstance(sources, list) or not all(s in DEFAULT_SOURCES + ["selected_objects"] for s in sources):
            raise WorkspaceError("invalid_context", "请选择有效的上下文来源。")
        scene_id, chapter_id = data.get("scene_plan_id"), data.get("chapter_plan_id")
        number = data.get("chapter_number")
        if number is not None and (type(number) is not int or number < 1):
            raise WorkspaceError("invalid_chapter", "请重新选择草稿。")
        details = {}
        scene, chapter = self.planning.writing_plan(project_id, scene_id, chapter_id)
        if scene and "scene" in sources:
            details["scene"] = f"{scene.title}：{scene.summary}"
        if chapter:
            chapter_id = chapter.plan_id
            if number and chapter.chapter_number and number != chapter.chapter_number:
                raise WorkspaceError("wrong_draft", "当前草稿不是章节计划绑定的草稿。", 409)
            number = chapter.chapter_number or number
            if "chapter" in sources:
                details["chapter"] = f"{chapter.title}：{chapter.summary}"
        # Freeze the destination before the model call. A later edit to another chapter
        # must not silently redirect the text the writer has already reviewed.
        if number is None and operation in ("generate", "rewrite"):
            number = self.memory.recent_chapter_number(project_id)
        draft = self.memory.draft_snapshot(project_id, number) if number else None
        if draft and "draft_editor" in sources:
            details["draft_editor"] = draft["content"]
        ids = data.get("context_object_ids", [])
        generation = self.memory.build_generation_context(project_id, sources or ["none"], ids)
        if "project_summary" in sources:
            project = self.memory.get_project(project_id)
            generation.project_summary = "\n".join([project.title, project.concept, project.style_goal, project.world_summary,
                                                    project.character_summary, project.current_stage])
        for key, value in generation.to_dict().items():
            if value and key not in ("project_id", "selected_sources"):
                details[key] = value
        profile = self.memory.load_profile() if "profile" in sources else self.memory._default_profile()
        if "profile" in sources:
            details["profile"] = profile.to_dict()
        sections = []
        for name, value in {"request": instruction, **details}.items():
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            priority = {"request": 100, "scene": 95, "chapter": 90, "draft_editor": 80}.get(name, 50)
            sections.append(Section(priority, name, text, text[-1200:] if name == "draft_editor" else None))
        payload, folded = pack(sections, self.budget)
        if "request" not in payload or ("scene" in details and "scene" not in payload):
            raise WorkspaceError("context_too_long", "场景或输入超过上下文预算，请缩短后再试。")
        if isinstance(self.provider, OpenAICompatibleProvider):
            result = self.provider.compose_candidate(INSTRUCTIONS[operation], payload)
        elif operation == "rewrite":
            result = self.provider.rewrite_editor(instruction, profile).rewrite_versions[0].rewrite_text
        else:
            text = instruction
            if operation == "generate":
                text = " ".join(filter(None, [details.get("chapter"), details.get("scene"), instruction]))
            message = ChatMessage(role="user", content=text, task_type=TASKS[operation], mode="editor")
            result, _, _ = self.provider.generate_chat_reply(message, profile, generation_context=generation)
            if operation == "generate":
                result = result.split("\n\n", 1)[-1]
        context = {"context_sources": sources, "context_object_ids": ids, "prompt": instruction,
                   "folded": folded, "draft_revision": draft["revision"] if draft else None,
                   "scene": details.get("scene"), "chapter": details.get("chapter")}
        return self.create(project_id, operation, result, context, chapter_number=number,
                           scene_plan_id=scene_id, chapter_plan_id=chapter_id)

    def handle(self, candidate_id: str, action: str, data: dict) -> dict:
        with write_lock:
            c = self._find(candidate_id)
            if data.get("project_id", c.project_id) != c.project_id:
                raise WorkspaceError("wrong_project", "请切换到该候选所属的作品。", 409)
            if action == "get" or (action, c.status) in (("apply", "accepted"), ("reject", "rejected")):
                return c.to_dict()
            if c.status != "pending":
                raise WorkspaceError("reviewed", "已处理的候选不能再次修改。", 409)
            if action not in ("edit", "apply", "reject"):
                raise WorkspaceError("invalid_action", "未知操作。")
            if action == "edit" or (action == "apply" and "content" in data):
                if not isinstance(data.get("content"), str) or not data["content"].strip():
                    raise WorkspaceError("empty_candidate", "候选内容不能为空。")
                c.content = data["content"]
            if action == "reject":
                c.status = "rejected"
            elif action == "apply":
                self._apply(c, data)
                c.status = "accepted"
            return self._save(c)

    def _apply(self, c: GenerationCandidate, data: dict) -> None:
        mode = data.get("mode", "append")
        if mode == "review":
            c.application = {"mode": "review"}
            return
        number = data.get("chapter_number", c.chapter_number)
        first = number is None and c.chapter_number is None
        if first:
            if c.operation not in ("generate", "rewrite") or mode != "append" or data.get("revision") is not None:
                raise WorkspaceError("wrong_draft", "只有正文候选可以创建第一章。", 409)
            number = 1
        elif type(number) is not int or number < 1 or (c.chapter_number and c.chapter_number != number):
            raise WorkspaceError("wrong_draft", "请选择该候选对应的目标草稿。", 409)
        _, chapter = self.planning.writing_plan(c.project_id, c.scene_plan_id, c.chapter_plan_id)
        if chapter and chapter.chapter_number and chapter.chapter_number != number:
            raise WorkspaceError("binding_changed", "章节计划关联已变化，请重新核对。", 409)

        if first:
            before = None
            rendered = self.memory.prepare_first_draft(c.project_id, c.content)
        else:
            draft = self.memory.draft_snapshot(c.project_id, number)
            before = draft["revision"]
            expected = data.get("revision", c.source_context.get("draft_revision") or before)
            if expected != before:
                raise WorkspaceError("draft_changed", "目标章节已变化，请重新加载再确认。", 409)
            text = self._merge(draft["content"], c.content, mode, data)
            rendered = self.memory.prepare_draft(c.project_id, number, draft["title"], text, before)

        # Record the intended publication before touching the Vault, including first drafts.
        c.chapter_number = number
        c.application = {"mode": mode, "before": before, "after": revision(rendered.encode())}
        self._save(c)
        path = self.memory.draft_path(c.project_id, number)
        try:
            if not first and (not path.is_file() or revision(path.read_bytes()) != before):
                raise WorkspaceError("draft_changed", "目标章节已变化，请重新加载。", 409)
            atomic_write(path, rendered, create=first)
        except (FileExistsError, WorkspaceError) as exc:
            if first:
                c.chapter_number = None
            c.application = None
            self._save(c)
            raise WorkspaceError("draft_changed", "目标章节已变化，请刷新后核对正文。", 409) from exc

    @staticmethod
    def _merge(original: str, content: str, mode: str, data: dict) -> str:
        if mode == "append":
            return original + ("\n\n" if original else "") + content
        if mode == "replace":
            start, end = data.get("start"), data.get("end")
            if (not data.get("revision") or type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(original) or original[start:end] != data.get("selected_text")):
                raise WorkspaceError("selection_changed", "请选择确切的原文，选区已变化或无效。", 409)
            return original[:start] + content + original[end:]
        raise WorkspaceError("invalid_mode", "请选择追加、替换选区或仅标为已阅。")
