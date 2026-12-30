from __future__ import annotations

from dataclasses import asdict

from .config import AppConfig
from .auth import AuthConfig, AuthManager
from .memory import MemoryRepository
from .models import WorkflowResult
from .prompts import PromptRepository
from .provider import ProviderRuntime, create_provider
from .session_store import SessionStore
from .service import SessionService
from .vault import VaultAdapter
from .candidates import CandidateService
from .planning import PlanningService
from .workspace import WorkspaceService


class LiteraryAIApp:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.memory = MemoryRepository(config.vault_dir)
        self.prompts = PromptRepository(config.prompts_dir)
        self.provider_runtime: ProviderRuntime = create_provider(config, self.prompts)
        self.provider = self.provider_runtime.provider
        self.vault = VaultAdapter(self.memory)
        self.session_store = SessionStore(config.session_file)
        self.sessions = SessionService(self.memory, self.provider, self.vault, self.session_store)
        self.planning = PlanningService(self.memory)
        self.candidates = CandidateService(config, self.planning, self.provider)
        self.workspace = WorkspaceService(self)
        self.auth = AuthManager(AuthConfig(password=config.app_password, secret=config.auth_secret, cookie_secure=config.cookie_secure))

    def analyze_text(self, content: str, input_type: str = "text_fragment", intent_hint: str | None = None) -> WorkflowResult:
        profile = self.memory.load_profile()
        analysis = self.provider.analyze_reader(content=content, profile=profile, input_type=input_type, intent_hint=intent_hint)
        return WorkflowResult(command="analyze-text", data=analysis.to_dict(), summary=analysis.summary)

    def rewrite_text(self, content: str, style_targets: list[str] | None = None, project_id: str | None = None) -> WorkflowResult:
        profile = self.memory.load_profile()
        rewrite = self.provider.rewrite_editor(content=content, profile=profile, style_targets=style_targets)
        return WorkflowResult(command="rewrite-text", data=rewrite.to_dict(), summary=rewrite.summary)

    def reflect_chat(self, content: str, project_id: str | None = None) -> WorkflowResult:
        profile = self.memory.load_profile()
        signals, evidence, summary = self.provider.reflect_chat(content=content, profile=profile)
        data = {
            "profile_signals": signals,
            "evidence_candidates": [item.to_dict() for item in evidence],
        }
        return WorkflowResult(command="reflect-chat", data=data, summary=summary)

    def refresh_profile(self) -> WorkflowResult:
        profile = self.memory.load_profile()
        evidence = self.memory.load_evidence()
        proposal = self.provider.refresh_profile(profile=profile, evidence=evidence)
        return WorkflowResult(command="refresh-profile", data=proposal.to_dict(), summary=proposal.summary)

    def list_object_notes(self, project_id: str, object_type: str | None = None) -> WorkflowResult:
        notes = [item.to_dict() for item in self.memory.list_object_notes(project_id, object_type)]
        return WorkflowResult(command="list-object-notes", data={"objects": notes}, summary=f"已读取 {len(notes)} 个对象。")

    def create_object_note(
        self,
        project_id: str,
        object_type: str,
        title: str,
        summary: str = "",
        linked_object_ids: list[str] | None = None,
        tags: list[str] | None = None,
    ) -> WorkflowResult:
        note = self.memory.create_object_note(project_id, object_type, title, summary, linked_object_ids, tags)
        return WorkflowResult(command="create-object-note", data=note.to_dict(), summary=f"已创建{object_type}对象《{note.title}》。")

    def get_object_note(self, project_id: str, object_type: str, object_id: str) -> WorkflowResult:
        note = self.memory.get_object_note(project_id, object_type, object_id)
        return WorkflowResult(command="get-object-note", data=note.to_dict(), summary=f"已加载对象《{note.title}》。")

    def create_project(
        self,
        title: str,
        concept: str = "",
        style_goal: str = "",
        world_summary: str = "",
        character_summary: str = "",
        outline_summary: str = "",
        current_stage: str = "",
    ) -> WorkflowResult:
        project = self.memory.create_project(
            title=title,
            concept=concept,
            style_goal=style_goal,
            world_summary=world_summary,
            character_summary=character_summary,
            outline_summary=outline_summary,
            current_stage=current_stage,
        )
        return WorkflowResult(command="create-project", data=project.to_dict(), summary=f"已创建作品《{project.title}》。")

    def list_projects(self) -> WorkflowResult:
        projects = [project.to_dict() for project in self.memory.list_projects()]
        return WorkflowResult(command="list-projects", data={"projects": projects}, summary=f"当前共有 {len(projects)} 个作品。")

    def get_project(self, project_id: str) -> WorkflowResult:
        project = self.memory.get_project(project_id)
        context = self.memory.load_project_context(project_id)
        return WorkflowResult(command="get-project", data=context.to_dict(), summary=f"已加载作品《{project.title}》的上下文。")

    @staticmethod
    def to_serializable(result: WorkflowResult) -> dict:
        return asdict(result)
