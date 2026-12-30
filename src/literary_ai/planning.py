"""Project plans are Markdown, not a second index of the author's Vault."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .memory import MemoryRepository
from .models import PlanNode, utc_now_iso
from .storage import WorkspaceError, atomic_write, identifier, revision, within, write_lock

FOLDERS = {"volume": "volumes", "arc": "arcs", "chapter": "chapters", "scene": "scenes"}
PARENTS = {"volume": (), "arc": ("volume",), "chapter": ("volume", "arc"), "scene": ("chapter",)}


def _encode(node: PlanNode) -> str:
    fields = node.to_dict()
    summary = fields.pop("summary")
    title = fields.pop("title")
    header = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
    return f"---\n{header}\n---\n\n# {title}\n\n{summary}\n"


def _decode(path: Path) -> PlanNode:
    raw = path.read_text(encoding="utf-8-sig")
    header, body = raw.removeprefix("---\n").split("\n---\n", 1)
    title, _, summary = body.strip().partition("\n")
    if not raw.startswith("---\n") or not title.startswith("# "):
        raise ValueError("Invalid plan")
    fields = {}
    for line in header.splitlines():
        key, value = line.split(":", 1)
        value = value.strip()
        try:
            fields[key] = json.loads(value)
        except json.JSONDecodeError:
            fields[key] = value
    return PlanNode(**fields, title=title[2:].strip(), summary=summary.strip())


class PlanningService:
    def __init__(self, memory: MemoryRepository):
        self.memory = memory

    def _root(self, project_id: str) -> Path:
        self.memory.get_project(project_id)
        return within(self.memory.projects_dir, identifier(project_id), "plans")

    def _path(self, node: PlanNode) -> Path:
        return within(self._root(node.project_id), FOLDERS[node.kind], identifier(node.plan_id) + ".md")

    def _load(self, project_id: str) -> dict[str, PlanNode]:
        root = self._root(project_id)
        nodes = {}
        for kind, folder in FOLDERS.items():
            for path in sorted(within(root, folder).glob("*.md")):
                try:
                    node = _decode(within(root, folder, path.name))
                    if (node.kind != kind or node.project_id != project_id or node.plan_id != path.stem
                            or node.plan_id in nodes or not isinstance(node.order, int)):
                        raise ValueError
                    identifier(node.plan_id)
                    nodes[node.plan_id] = node
                except (TypeError, ValueError, WorkspaceError) as exc:
                    raise WorkspaceError("invalid_plan", f"请检查规划文件 {folder}/{path.name} 的属性、ID 和标题。", 409) from exc
        return nodes

    def legacy(self, project_id: str) -> list[PlanNode]:
        """Project legacy objects without mutating their directories or guessing links from prose."""
        self.memory.get_project(project_id)
        chapters = self.memory.list_draft_chapters(project_id)
        bound = {ch.chapter_note_id: ch.chapter_number for ch in chapters if ch.chapter_note_id}
        result = []
        chapter_ids = set()
        for old_type, kind in (("outline", "arc"), ("chapter", "chapter"), ("scene", "scene")):
            for note in self.memory.list_object_notes(project_id, old_type):
                if kind == "chapter":
                    chapter_ids.add(note.object_id)
                parent = note.links.chapter_id if kind == "scene" and note.links.chapter_id in chapter_ids else None
                result.append(PlanNode(note.object_id, project_id, kind, note.title, parent, note.summary,
                                       order=len(result) + 1, linked_object_ids=note.links.linked_object_ids,
                                       chapter_number=bound.get(note.object_id) if kind == "chapter" else None,
                                       source=f"{old_type}/{note.object_id}"))
        for ch in chapters:
            if ch.chapter_note_id not in chapter_ids:
                result.append(PlanNode(f"draft-{ch.chapter_number}", project_id, "chapter", ch.title,
                                       order=len(result) + 1, chapter_number=ch.chapter_number,
                                       source=f"drafts/chapter-{ch.chapter_number}"))
        return result

    def listing(self, project_id: str) -> dict:
        with write_lock:
            nodes = self._load(project_id)
            ordered = sorted(nodes.values(), key=lambda n: (n.order, n.plan_id))
            tree = {n.plan_id: dict(n.to_dict(), children=[]) for n in ordered}
            roots = []
            for node in ordered:
                parent = nodes.get(node.parent_id)
                if parent and parent.kind in PARENTS[node.kind]:
                    tree[parent.plan_id]["children"].append(tree[node.plan_id])
                else:
                    roots.append(tree[node.plan_id])
            return {"plans": [n.to_dict() for n in ordered], "tree": roots,
                    "legacy": [dict(n.to_dict(), read_only=True) for n in self.legacy(project_id)]}

    def save(self, project_id: str, values: dict, plan_id: str | None = None) -> dict:
        with write_lock:
            nodes = self._load(project_id)
            if plan_id and plan_id not in nodes:
                raise WorkspaceError("plan_not_found", "未找到规划。", 404)
            if plan_id:
                node = nodes[plan_id]
                if values.get("kind", node.kind) != node.kind:
                    raise WorkspaceError("invalid_kind", "已有规划不能更改类型。")
            else:
                kind = values.get("kind")
                if kind not in FOLDERS:
                    raise WorkspaceError("invalid_kind", "请选择卷、篇章、章节或场景。")
                node = PlanNode(uuid4().hex, project_id, kind, "", order=max((n.order for n in nodes.values()), default=0) + 1)
            changes = {key: values[key] for key in ("title", "summary", "parent_id", "order", "status",
                                                    "linked_object_ids", "chapter_number") if key in values}
            node = replace(node, **changes, updated_at=utc_now_iso())
            if not isinstance(node.title, str) or not node.title.strip() or len(node.title.splitlines()) != 1:
                raise WorkspaceError("invalid_title", "请输入单行规划标题。")
            node.title = node.title.strip()
            if (not isinstance(node.summary, str) or type(node.order) is not int or not isinstance(node.status, str)
                    or not isinstance(node.linked_object_ids, list) or not all(isinstance(s, str) for s in node.linked_object_ids)):
                raise WorkspaceError("invalid_plan", "请检查规划内容、顺序及关联对象。")
            if node.parent_id is not None:
                parent = nodes.get(identifier(node.parent_id))
                if not parent or parent.kind not in PARENTS[node.kind]:
                    raise WorkspaceError("invalid_parent", "上级类型不匹配，场景只能关联章节计划。")
            elif node.kind == "scene" and not node.source:
                raise WorkspaceError("missing_chapter", "请先创建并选择章节计划。")
            if node.chapter_number is not None:
                if node.kind != "chapter" or type(node.chapter_number) is not int or node.chapter_number < 1:
                    raise WorkspaceError("invalid_chapter", "仅章节计划可绑定草稿。")
                self.memory.get_draft_chapter(project_id, node.chapter_number)
            atomic_write(self._path(node), _encode(node), create=not plan_id)
            return node.to_dict()

    def delete(self, project_id: str, plan_id: str) -> dict:
        with write_lock:
            nodes = self._load(project_id)
            if any(n.parent_id == plan_id for n in nodes.values()):
                raise WorkspaceError("has_children", "请先移走或删除下级规划。", 409)
            if plan_id not in nodes:
                raise WorkspaceError("plan_not_found", "未找到规划。", 404)
            self._path(nodes[plan_id]).unlink()
            return {"ok": True}

    def writing_plan(self, project_id: str, scene_id: str | None,
                     chapter_id: str | None) -> tuple[PlanNode | None, PlanNode | None]:
        if scene_id:
            return self.scene(project_id, scene_id, chapter_id)
        if not chapter_id:
            return None, None
        chapter = self._load(project_id).get(identifier(chapter_id))
        if not chapter or chapter.kind != "chapter":
            raise WorkspaceError("invalid_chapter", "未找到当前作品的章节计划。", 404)
        return None, chapter

    def scene(self, project_id: str, scene_id: str, chapter_id: str | None) -> tuple[PlanNode, PlanNode]:
        nodes = self._load(project_id)
        scene = nodes.get(identifier(scene_id))
        if not scene or scene.kind != "scene":
            raise WorkspaceError("scene_not_found", "请选择当前作品的场景计划。", 404)
        chapter = nodes.get(scene.parent_id)
        if not chapter or chapter.kind != "chapter" or (chapter_id and chapter.plan_id != chapter_id):
            raise WorkspaceError("invalid_chapter", "请将场景关联到正确的章节计划。")
        return scene, chapter

    def migrate(self, project_id: str, *, apply: bool = False, preview_id: str | None = None) -> dict:
        with write_lock:
            existing = self._load(project_id)
            proposed, conflicts, skipped = [], [], []
            known = {n.plan_id.casefold(): n for n in existing.values()}
            for node in self.legacy(project_id):
                try:
                    identifier(node.plan_id)
                except WorkspaceError:
                    conflicts.append(node.source)
                    continue
                key = node.plan_id.casefold()
                if key in known:
                    (skipped if known[key].source == node.source else conflicts).append(node.source)
                    continue
                if node.parent_id and (node.parent_id.casefold() not in known or
                                       known[node.parent_id.casefold()].source != f"chapter/{node.parent_id}"):
                    node.parent_id = None
                known[key] = node
                proposed.append(node)
            items = [{k: v for k, v in n.to_dict().items() if k not in ("created_at", "updated_at")} for n in proposed]
            report = {"project_id": project_id, "proposed": items, "conflicts": conflicts, "skipped": skipped}
            fingerprint = revision(json.dumps(report, sort_keys=True).encode())
            report.update(preview_id=fingerprint, created=[])
            if apply:
                if not preview_id or preview_id != fingerprint:
                    raise WorkspaceError("preview_changed", "请重新预览迁移清单，再确认写入。", 409)
                for node in proposed:
                    try:
                        atomic_write(self._path(node), _encode(node), create=True)
                        report["created"].append(node.plan_id)
                    except FileExistsError:
                        conflicts.append(node.source)
            return report
