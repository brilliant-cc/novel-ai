from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class LiteraryProfile:
    preferences: list[str]
    anti_preferences: list[str]
    sensitivity_points: list[str]
    emotional_tones: list[str]
    author_refs: list[str]
    response_patterns: list[str]
    narrative_preferences: list[str] = field(default_factory=list)
    relationship_patterns: list[str] = field(default_factory=list)
    preferred_themes: list[str] = field(default_factory=list)
    writing_weaknesses: list[str] = field(default_factory=list)
    rewrite_preferences: list[str] = field(default_factory=list)
    confidence: float = 0.0
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProfileEvidence:
    evidence_id: str
    input_type: str
    stance: str
    tags: list[str]
    trigger_text: str
    reason: str
    created_at: str = field(default_factory=lambda: date.today().isoformat())
    session_id: str | None = None
    weight: str = "medium"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProfileEvidence":
        return cls(
            evidence_id=str(data.get("evidence_id", "")),
            input_type=str(data.get("input_type", "")),
            stance=str(data.get("stance", "")),
            tags=[str(item) for item in data.get("tags", [])],
            trigger_text=str(data.get("trigger_text", "")),
            reason=str(data.get("reason", "")),
            created_at=str(data.get("created_at", date.today().isoformat())),
            session_id=data.get("session_id"),
            weight=str(data.get("weight", "medium")),
        )


@dataclass
class ReaderAnalysis:
    emotion_core: str
    literary_texture: str
    alignment: str
    subtext: str
    deviation_points: list[str]
    evidence_based_profile_signals: list[str]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RewriteVersion:
    label: str
    rewrite_text: str
    what_changed: str
    what_preserved: str
    risk_note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EditorRewrite:
    rewrite_versions: list[RewriteVersion]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rewrite_versions": [version.to_dict() for version in self.rewrite_versions],
            "summary": self.summary,
        }


@dataclass
class ProfileUpdateProposal:
    stable_preferences: list[str]
    emerging_preferences: list[str]
    conflicts: list[str]
    anti_preferences: list[str]
    confidence_notes: list[str]
    summary: str
    narrative_preferences: list[str] = field(default_factory=list)
    relationship_patterns: list[str] = field(default_factory=list)
    preferred_themes: list[str] = field(default_factory=list)
    writing_weaknesses: list[str] = field(default_factory=list)
    rewrite_preferences: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProfileUpdateProposal":
        return cls(
            stable_preferences=[str(item) for item in data.get("stable_preferences", [])],
            emerging_preferences=[str(item) for item in data.get("emerging_preferences", [])],
            conflicts=[str(item) for item in data.get("conflicts", [])],
            anti_preferences=[str(item) for item in data.get("anti_preferences", [])],
            confidence_notes=[str(item) for item in data.get("confidence_notes", [])],
            summary=str(data.get("summary", "")),
            narrative_preferences=[str(item) for item in data.get("narrative_preferences", [])],
            relationship_patterns=[str(item) for item in data.get("relationship_patterns", [])],
            preferred_themes=[str(item) for item in data.get("preferred_themes", [])],
            writing_weaknesses=[str(item) for item in data.get("writing_weaknesses", [])],
            rewrite_preferences=[str(item) for item in data.get("rewrite_preferences", [])],
        )


@dataclass
class WritingProject:
    project_id: str
    title: str
    status: str = "active"
    concept: str = ""
    style_goal: str = ""
    world_summary: str = ""
    character_summary: str = ""
    outline_summary: str = ""
    current_stage: str = ""
    recent_focus: list[str] = field(default_factory=list)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WritingProject":
        return cls(
            project_id=str(data.get("project_id", uuid4().hex)),
            title=str(data.get("title", "未命名作品")),
            status=str(data.get("status", "active")),
            concept=str(data.get("concept", "")),
            style_goal=str(data.get("style_goal", "")),
            world_summary=str(data.get("world_summary", "")),
            character_summary=str(data.get("character_summary", "")),
            outline_summary=str(data.get("outline_summary", "")),
            current_stage=str(data.get("current_stage", "")),
            recent_focus=[str(item) for item in data.get("recent_focus", [])],
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )


@dataclass
class ProjectContext:
    project: WritingProject
    characters: list[str] = field(default_factory=list)
    relations: list[str] = field(default_factory=list)
    chapters: list[str] = field(default_factory=list)
    outline_notes: list[str] = field(default_factory=list)
    scene_notes: list[str] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project": self.project.to_dict(),
            "characters": self.characters,
            "relations": self.relations,
            "chapters": self.chapters,
            "outline_notes": self.outline_notes,
            "scene_notes": self.scene_notes,
            "reviews": self.reviews,
        }


@dataclass
class ProjectGenerationContext:
    project_id: str
    selected_sources: list[str] = field(default_factory=list)
    project_summary: str = ""
    outline_summary: str = ""
    outline_objects: list[dict[str, Any]] = field(default_factory=list)
    characters: list[dict[str, Any]] = field(default_factory=list)
    relations: list[dict[str, Any]] = field(default_factory=list)
    chapters: list[dict[str, Any]] = field(default_factory=list)
    scenes: list[dict[str, Any]] = field(default_factory=list)
    selected_objects: list[dict[str, Any]] = field(default_factory=list)
    draft_context: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VaultLinkSet:
    project_id: str | None = None
    character_ids: list[str] = field(default_factory=list)
    relation_ids: list[str] = field(default_factory=list)
    chapter_id: str | None = None
    scene_ids: list[str] = field(default_factory=list)
    linked_object_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VaultLinkSet":
        return cls(
            project_id=data.get("project_id"),
            character_ids=[str(item) for item in data.get("character_ids", [])],
            relation_ids=[str(item) for item in data.get("relation_ids", [])],
            chapter_id=data.get("chapter_id"),
            scene_ids=[str(item) for item in data.get("scene_ids", [])],
            linked_object_ids=[str(item) for item in data.get("linked_object_ids", [])],
        )


@dataclass
class ObjectNote:
    object_id: str
    object_type: str
    title: str
    project_id: str
    status: str = "draft"
    tags: list[str] = field(default_factory=list)
    summary: str = ""
    ai_notes: list[str] = field(default_factory=list)
    template_fields: dict[str, list[str]] = field(default_factory=dict)
    links: VaultLinkSet = field(default_factory=VaultLinkSet)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["links"] = self.links.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ObjectNote":
        return cls(
            object_id=str(data.get("object_id", uuid4().hex)),
            object_type=str(data.get("object_type", "note")),
            title=str(data.get("title", "未命名对象")),
            project_id=str(data.get("project_id", "")),
            status=str(data.get("status", "draft")),
            tags=[str(item) for item in data.get("tags", [])],
            summary=str(data.get("summary", "")),
            ai_notes=[str(item) for item in data.get("ai_notes", [])],
            template_fields={str(key): [str(item) for item in value] for key, value in data.get("template_fields", {}).items()},
            links=VaultLinkSet.from_dict(data.get("links", {})),
            created_at=str(data.get("created_at", utc_now_iso())),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )


@dataclass
class DraftChapter:
    project_id: str
    chapter_number: int
    title: str
    content: str
    word_count: int = 0
    status: str = "drafting"
    chapter_note_id: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DraftChapter":
        return cls(
            project_id=str(data.get("project_id", "")),
            chapter_number=int(data.get("chapter_number", 1)),
            title=str(data.get("title", "")),
            content=str(data.get("content", "")),
            word_count=int(data.get("word_count", 0)),
            status=str(data.get("status", "drafting")),
            chapter_note_id=data.get("chapter_note_id"),
            created_at=str(data.get("created_at", utc_now_iso())),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )


@dataclass
class ObjectDraftResult:
    created: list[ObjectNote]
    skipped: list[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "created": [item.to_dict() for item in self.created],
            "skipped": self.skipped,
            "summary": self.summary,
        }


@dataclass
class MemoryReviewRecord:
    review_id: str
    status: str
    note: str
    revised_note: str = ""
    related_session_id: str | None = None
    related_project_id: str | None = None
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ArchivePolicy:
    store_full_conversation: bool = False
    store_high_weight_quotes_only: bool = True
    store_rewrite_full_text: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ArchivePolicy":
        return cls(
            store_full_conversation=bool(data.get("store_full_conversation", False)),
            store_high_weight_quotes_only=bool(data.get("store_high_weight_quotes_only", True)),
            store_rewrite_full_text=bool(data.get("store_rewrite_full_text", False)),
        )


@dataclass
class ChatMessage:
    role: str
    content: str
    input_type: str = "literature_chat"
    mode: str = "reader"
    task_type: str = "discuss"
    goal: str = ""
    constraints: list[str] = field(default_factory=list)
    project_id: str | None = None
    target_object_type: str | None = None
    target_object_id: str | None = None
    linked_object_ids: list[str] = field(default_factory=list)
    context_sources: list[str] = field(default_factory=list)
    context_object_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    message_id: str = field(default_factory=lambda: uuid4().hex)
    extracted_signals: list[str] = field(default_factory=list)
    evidence_candidates: list[ProfileEvidence] = field(default_factory=list)
    draft_context: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["evidence_candidates"] = [item.to_dict() for item in self.evidence_candidates]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChatMessage":
        return cls(
            role=str(data.get("role", "user")),
            content=str(data.get("content", "")),
            input_type=str(data.get("input_type", "literature_chat")),
            mode=str(data.get("mode", "reader")),
            task_type=str(data.get("task_type", "discuss")),
            goal=str(data.get("goal", "")),
            constraints=[str(item) for item in data.get("constraints", [])],
            project_id=data.get("project_id"),
            target_object_type=data.get("target_object_type"),
            target_object_id=data.get("target_object_id"),
            linked_object_ids=[str(item) for item in data.get("linked_object_ids", [])],
            context_sources=[str(item) for item in data.get("context_sources", [])],
            context_object_ids=[str(item) for item in data.get("context_object_ids", [])],
            created_at=str(data.get("created_at", utc_now_iso())),
            message_id=str(data.get("message_id", uuid4().hex)),
            extracted_signals=[str(item) for item in data.get("extracted_signals", [])],
            evidence_candidates=[ProfileEvidence.from_dict(item) for item in data.get("evidence_candidates", [])],
            draft_context=data.get("draft_context"),
        )


@dataclass
class SessionDigest:
    session_id: str
    title: str
    dominant_input_type: str
    project_id: str | None
    key_signals: list[str]
    selected_quotes: list[str]
    final_analysis: dict[str, Any]
    profile_update: ProfileUpdateProposal | None
    rewrite_summary: dict[str, Any] | None
    writing_takeaways: list[str]
    project_updates: dict[str, Any] | None
    summary: str
    object_drafts: list[dict[str, Any]] = field(default_factory=list)
    pending_understandings: list[str] = field(default_factory=list)
    discussion_summary: str = ""
    discussion_options: list[str] = field(default_factory=list)
    discussion_next_questions: list[str] = field(default_factory=list)
    discussion_goal: str = ""
    discussion_constraints: list[str] = field(default_factory=list)
    discussion_requirements: list[str] = field(default_factory=list)
    discussion_object_drafts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.profile_update:
            data["profile_update"] = self.profile_update.to_dict()
        if self.rewrite_summary and "rewrite_versions" in self.rewrite_summary:
            data["rewrite_summary"] = self.rewrite_summary
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionDigest":
        profile_update = data.get("profile_update")
        rewrite_summary = data.get("rewrite_summary")
        return cls(
            session_id=str(data.get("session_id", "")),
            title=str(data.get("title", "")),
            dominant_input_type=str(data.get("dominant_input_type", "literature_chat")),
            project_id=data.get("project_id"),
            key_signals=[str(item) for item in data.get("key_signals", [])],
            selected_quotes=[str(item) for item in data.get("selected_quotes", [])],
            final_analysis=dict(data.get("final_analysis", {})),
            profile_update=ProfileUpdateProposal.from_dict(profile_update) if isinstance(profile_update, dict) else None,
            rewrite_summary=dict(rewrite_summary) if isinstance(rewrite_summary, dict) else None,
            writing_takeaways=[str(item) for item in data.get("writing_takeaways", [])],
            project_updates=dict(data.get("project_updates", {})) if isinstance(data.get("project_updates"), dict) else None,
            object_drafts=[dict(item) for item in data.get("object_drafts", [])],
            pending_understandings=[str(item) for item in data.get("pending_understandings", [])],
            discussion_summary=str(data.get("discussion_summary", "")),
            discussion_options=[str(item) for item in data.get("discussion_options", [])],
            discussion_next_questions=[str(item) for item in data.get("discussion_next_questions", [])],
            discussion_goal=str(data.get("discussion_goal", "")),
            discussion_constraints=[str(item) for item in data.get("discussion_constraints", [])],
            discussion_requirements=[str(item) for item in data.get("discussion_requirements", [])],
            discussion_object_drafts=[dict(item) for item in data.get("discussion_object_drafts", [])],
            summary=str(data.get("summary", "")),
        )


@dataclass
class VaultWriteResult:
    session_id: str
    success: bool
    written_files: list[str]
    skipped_full_conversation: bool
    summary: str
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VaultWriteResult":
        return cls(
            session_id=str(data.get("session_id", "")),
            success=bool(data.get("success", False)),
            written_files=[str(item) for item in data.get("written_files", [])],
            skipped_full_conversation=bool(data.get("skipped_full_conversation", True)),
            summary=str(data.get("summary", "")),
            errors=[str(item) for item in data.get("errors", [])],
        )


@dataclass
class ChatSession:
    session_id: str
    title: str
    project_id: str | None = None
    messages: list[ChatMessage] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    status: str = "active"
    allow_rewrite: bool = False
    archive_policy: ArchivePolicy = field(default_factory=ArchivePolicy)
    latest_digest: SessionDigest | None = None
    latest_vault_write: VaultWriteResult | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "project_id": self.project_id,
            "messages": [message.to_dict() for message in self.messages],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "status": self.status,
            "allow_rewrite": self.allow_rewrite,
            "archive_policy": self.archive_policy.to_dict(),
            "latest_digest": self.latest_digest.to_dict() if self.latest_digest else None,
            "latest_vault_write": self.latest_vault_write.to_dict() if self.latest_vault_write else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChatSession":
        digest = data.get("latest_digest")
        vault_write = data.get("latest_vault_write")
        return cls(
            session_id=str(data.get("session_id", uuid4().hex)),
            title=str(data.get("title", "未命名会话")),
            project_id=data.get("project_id"),
            messages=[ChatMessage.from_dict(item) for item in data.get("messages", [])],
            created_at=str(data.get("created_at", utc_now_iso())),
            updated_at=str(data.get("updated_at", utc_now_iso())),
            status=str(data.get("status", "active")),
            allow_rewrite=bool(data.get("allow_rewrite", False)),
            archive_policy=ArchivePolicy.from_dict(data.get("archive_policy", {})),
            latest_digest=SessionDigest.from_dict(digest) if isinstance(digest, dict) else None,
            latest_vault_write=VaultWriteResult.from_dict(vault_write) if isinstance(vault_write, dict) else None,
        )


@dataclass
class ChatResponse:
    session: ChatSession
    assistant_message: ChatMessage
    lightweight_signals: list[str]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "session": self.session.to_dict(),
            "assistant_message": self.assistant_message.to_dict(),
            "lightweight_signals": self.lightweight_signals,
            "summary": self.summary,
        }


@dataclass
class WorkflowResult:
    command: str
    data: dict[str, Any]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

@dataclass
class PlanNode:
    plan_id: str
    project_id: str
    kind: str
    title: str
    parent_id: str | None = None
    summary: str = ""
    status: str = "planned"
    order: int = 0
    linked_object_ids: list[str] = field(default_factory=list)
    chapter_number: int | None = None
    source: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GenerationCandidate:
    candidate_id: str
    project_id: str
    operation: str
    content: str
    source_context: dict[str, Any]
    chapter_plan_id: str | None = None
    scene_plan_id: str | None = None
    chapter_number: int | None = None
    status: str = "pending"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    application: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
