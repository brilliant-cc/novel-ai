"""工具注册表：为 agent 模式提供可调用的工具集。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..memory import MemoryRepository
from ..models import ProjectContext
from ..provider import ProviderProtocol

MAX_STEPS = int(os.getenv("LITERARY_AI_AGENT_MAX_STEPS", "6"))
MAX_RETRIES = int(os.getenv("LITERARY_AI_AGENT_MAX_RETRIES", "2"))


class Tool(Protocol):
    name: str
    description: str
    json_schema: dict[str, Any]

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]: ...


@dataclass
class ToolContext:
    memory: MemoryRepository
    provider: ProviderProtocol
    project_id: str | None = None


@dataclass
class ToolCall:
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""


class ReadObjectTool:
    name = "read_object"
    description = "读取 vault 中指定类型的对象笔记，返回其完整内容。"
    json_schema = {
        "type": "object",
        "properties": {
            "object_type": {"type": "string", "description": "对象类型：character / relation / chapter / scene / outline / note / review"},
            "object_id": {"type": "string", "description": "对象 ID"},
        },
        "required": ["object_type", "object_id"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        note = ctx.memory.get_object_note(ctx.project_id, args["object_type"], args["object_id"])
        return note.to_dict()


class ListObjectsTool:
    name = "list_objects"
    description = "列出指定作品下某类型的所有对象，返回标题和摘要列表。"
    json_schema = {
        "type": "object",
        "properties": {
            "object_type": {"type": "string", "description": "对象类型：character / relation / chapter / scene / outline / note / review"},
            "query": {"type": "string", "description": "可选的关键词过滤"},
        },
        "required": ["object_type"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        notes = ctx.memory.list_object_notes(ctx.project_id, args["object_type"])
        query = args.get("query", "").strip()
        if query:
            notes = [n for n in notes if query in n.title or query in n.summary]
        return {
            "count": len(notes),
            "objects": [
                {"object_id": n.object_id, "title": n.title, "summary": n.summary[:120]}
                for n in notes[:20]
            ],
        }


class ReadChapterDraftTool:
    name = "read_chapter_draft"
    description = "读取指定章节的草稿全文。"
    json_schema = {
        "type": "object",
        "properties": {
            "chapter_number": {"type": "integer", "description": "章节编号"},
        },
        "required": ["chapter_number"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        chapter = ctx.memory.get_draft_chapter(ctx.project_id, int(args["chapter_number"]))
        return {
            "chapter_number": chapter.chapter_number,
            "title": chapter.title,
            "content": chapter.content,
            "word_count": chapter.word_count,
        }


class ReadRecentChaptersTool:
    name = "read_recent_chapters"
    description = "读取最近 N 个章节的草稿（默认 3 个）。"
    json_schema = {
        "type": "object",
        "properties": {
            "n": {"type": "integer", "description": "要读取的章节数量，默认 3"},
        },
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        n = int(args.get("n", 3))
        chapters = ctx.memory.list_draft_chapters(ctx.project_id)
        recent = chapters[-n:]
        result = []
        for ch in recent:
            full = ctx.memory.get_draft_chapter(ctx.project_id, ch.chapter_number)
            result.append({
                "chapter_number": full.chapter_number,
                "title": full.title,
                "content": full.content,
                "word_count": full.word_count,
            })
        return {"count": len(result), "chapters": result}


class CheckForeshadowingTool:
    name = "check_foreshadowing"
    description = "检查指定章节的伏笔铺设与回收情况。"
    json_schema = {
        "type": "object",
        "properties": {
            "chapter_numbers": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "要检查的章节编号列表",
            },
        },
        "required": ["chapter_numbers"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        project_ctx = ctx.memory.load_project_context(ctx.project_id)
        chapters = []
        for num in args["chapter_numbers"]:
            try:
                ch = ctx.memory.get_draft_chapter(ctx.project_id, int(num))
                chapters.append({"chapter_number": num, "content": ch.content})
            except KeyError:
                pass
        return ctx.provider.check_foreshadowing(project_ctx, chapters)


class AnalyzePacingTool:
    name = "analyze_pacing"
    description = "分析指定章节的叙事节奏。"
    json_schema = {
        "type": "object",
        "properties": {
            "chapter_number": {"type": "integer", "description": "章节编号"},
        },
        "required": ["chapter_number"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        project_ctx = ctx.memory.load_project_context(ctx.project_id)
        chapter = ctx.memory.get_draft_chapter(ctx.project_id, int(args["chapter_number"]))
        return ctx.provider.analyze_pacing(chapter.content, args["chapter_number"], project_ctx)


class ProposeObjectDraftTool:
    name = "propose_object_draft"
    description = "生成一个对象草稿（角色/关系/场景/笔记等），写入对应目录。不会覆盖已有对象。"
    json_schema = {
        "type": "object",
        "properties": {
            "object_type": {"type": "string", "description": "对象类型：character / relation / scene / note / outline"},
            "title": {"type": "string", "description": "对象标题"},
            "summary": {"type": "string", "description": "对象摘要/内容"},
        },
        "required": ["object_type", "title", "summary"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        if not ctx.project_id:
            return {"error": "未绑定作品"}
        note = ctx.memory.create_object_note(
            project_id=ctx.project_id,
            object_type=args["object_type"],
            title=args["title"],
            summary=args["summary"],
            tags=[args["object_type"], "agent_draft"],
        )
        return {
            "object_id": note.object_id,
            "object_type": note.object_type,
            "title": note.title,
            "created": True,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.json_schema,
                },
            }
            for tool in self._tools.values()
        ]

    def execute(self, name: str, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            return {"error": f"未知工具：{name}"}
        try:
            return tool.run(args, ctx)
        except Exception as exc:
            return {"error": f"工具执行失败：{exc}"}


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(ReadObjectTool())
    registry.register(ListObjectsTool())
    registry.register(ReadChapterDraftTool())
    registry.register(ReadRecentChaptersTool())
    registry.register(CheckForeshadowingTool())
    registry.register(AnalyzePacingTool())
    registry.register(ProposeObjectDraftTool())
    return registry
