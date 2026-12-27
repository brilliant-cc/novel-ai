from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import uuid4

from .agent.loop import AgentLoop, AgentResult
from .agent.tools import ToolContext, ToolRegistry, build_default_registry
from .memory import MemoryRepository
from .models import ArchivePolicy, ChatMessage, ChatResponse, ChatSession, EditorRewrite, SessionDigest
from .provider import OpenAICompatibleProvider, ProviderProtocol
from .session_store import SessionStore
from .vault import VaultAdapter


class SessionService:
    def __init__(
        self,
        repository: MemoryRepository,
        provider: ProviderProtocol,
        vault: VaultAdapter,
        session_store: SessionStore,
    ) -> None:
        self.repository = repository
        self.provider = provider
        self.vault = vault
        self.session_store = session_store
        self.sessions: dict[str, ChatSession] = {}
        self._load_sessions()

    def send_message(
        self,
        content: str,
        input_type: str = "literature_chat",
        mode: str = "reader",
        task_type: str = "discuss",
        session_id: str | None = None,
        allow_rewrite: bool = False,
        project_id: str | None = None,
        goal: str = "",
        constraints: list[str] | None = None,
        target_object_type: str | None = None,
        target_object_id: str | None = None,
        linked_object_ids: list[str] | None = None,
        context_sources: list[str] | None = None,
        context_object_ids: list[str] | None = None,
        draft_context: str | None = None,
    ) -> ChatResponse:
        session = self._get_or_create_session(
            session_id=session_id,
            title=self._make_title(content),
            project_id=project_id,
        )
        session.allow_rewrite = session.allow_rewrite or allow_rewrite
        if project_id and not session.project_id:
            session.project_id = project_id

        user_message = ChatMessage(
            role="user",
            content=content,
            input_type=input_type,
            mode=mode,
            task_type=task_type,
            goal=goal,
            constraints=constraints or [],
            project_id=session.project_id,
            target_object_type=target_object_type,
            target_object_id=target_object_id,
            linked_object_ids=linked_object_ids or [],
            context_sources=context_sources or [],
            context_object_ids=context_object_ids or [],
            draft_context=draft_context,
        )
        profile = self.repository.load_profile()
        project_context = self.repository.load_project_context(session.project_id) if session.project_id else None
        generation_context = (
            self.repository.build_generation_context(
                session.project_id,
                context_sources=context_sources or [],
                context_object_ids=context_object_ids or [],
                draft_context=draft_context,
            )
            if session.project_id and task_type in {"generate_scene", "brainstorm", "rewrite_fragment", "analyze_fragment", "project_discussion"}
            else None
        )
        conversation_history = session.messages if task_type == "project_discussion" else None
        reply_text, lightweight_signals, evidence_candidates = self.provider.generate_chat_reply(
            user_message,
            profile,
            project_context,
            generation_context=generation_context,
            conversation_history=conversation_history,
            draft_context=draft_context,
        )
        user_message.extracted_signals = lightweight_signals
        user_message.evidence_candidates = evidence_candidates
        assistant_message = ChatMessage(
            role="assistant",
            content=reply_text,
            input_type=input_type,
            mode=mode,
            task_type=task_type,
            goal=goal,
            constraints=constraints or [],
            project_id=session.project_id,
            target_object_type=target_object_type,
            target_object_id=target_object_id,
            linked_object_ids=linked_object_ids or [],
            context_sources=context_sources or [],
            context_object_ids=context_object_ids or [],
            extracted_signals=lightweight_signals,
            draft_context=draft_context,
        )
        session.messages.extend([user_message, assistant_message])
        session.updated_at = assistant_message.created_at
        self._save_sessions()
        return ChatResponse(
            session=session,
            assistant_message=assistant_message,
            lightweight_signals=lightweight_signals,
            summary="已完成本轮写作任务，并保存在当前会话上下文中。",
        )

    def send_message_agent(
        self,
        content: str,
        session_id: str | None = None,
        project_id: str | None = None,
        goal: str = "",
    ) -> dict[str, Any]:
        if not isinstance(self.provider, OpenAICompatibleProvider):
            return {"error": "agent 模式需要远程模型（Mimo 等），本地 heuristic 不支持。"}
        session = self._get_or_create_session(
            session_id=session_id,
            title=self._make_title(content),
            project_id=project_id,
        )
        if project_id and not session.project_id:
            session.project_id = project_id
        project_ctx = self.repository.load_project_context(session.project_id) if session.project_id else None
        tool_ctx = ToolContext(memory=self.repository, provider=self.provider, project_id=session.project_id)
        registry = build_default_registry()
        prompts = self.provider.prompts
        loop = AgentLoop(provider=self.provider, registry=registry, tool_ctx=tool_ctx, prompts=prompts)
        result = loop.run(content, project_ctx)
        user_message = ChatMessage(
            role="user",
            content=content,
            task_type="agent",
            goal=goal,
            project_id=session.project_id,
        )
        assistant_message = ChatMessage(
            role="assistant",
            content=result.review.final_reply,
            task_type="agent",
            goal=goal,
            project_id=session.project_id,
        )
        session.messages.extend([user_message, assistant_message])
        session.updated_at = assistant_message.created_at
        self._save_sessions()
        return {"session": session.to_dict(), "agent_result": result.to_dict()}

    def rewrite(self, content: str, style_targets: list[str] | None = None, project_id: str | None = None) -> EditorRewrite:
        profile = self.repository.load_profile()
        return self.provider.rewrite_editor(content=content, profile=profile, style_targets=style_targets)

    def close_session(self, session_id: str) -> ChatSession:
        session = self.get_session(session_id)
        profile = self.repository.load_profile()
        evidence = self.repository.load_evidence()
        digest = self._build_digest(session, profile=profile, evidence=evidence)
        session.latest_digest = digest
        session.status = "archived"
        session.latest_vault_write = self.vault.write_session_artifacts(session, digest)
        if digest.pending_understandings:
            self.repository.append_memory_reviews(digest.pending_understandings, session.session_id, session.project_id)
        if session.project_id:
            self.repository.update_project_from_session(session.project_id, digest, digest.writing_takeaways)
        self._save_sessions()
        return session

    def sync_preview(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        return self.vault.preview(session, session.latest_digest)

    def get_session(self, session_id: str) -> ChatSession:
        if session_id not in self.sessions:
            raise KeyError(f"Session not found: {session_id}")
        return self.sessions[session_id]

    def list_sessions(self) -> list[ChatSession]:
        return list(self.sessions.values())

    def save(self) -> None:
        self._save_sessions()

    def _get_or_create_session(self, session_id: str | None, title: str, project_id: str | None = None) -> ChatSession:
        if session_id and session_id in self.sessions:
            return self.sessions[session_id]
        session = ChatSession(
            session_id=session_id or uuid4().hex,
            title=title,
            project_id=project_id,
            archive_policy=ArchivePolicy(),
        )
        self.sessions[session.session_id] = session
        return session

    def _build_digest(self, session: ChatSession, profile, evidence) -> SessionDigest:
        user_messages = [item for item in session.messages if item.role == "user"]
        dominant = Counter(message.input_type for message in user_messages).most_common(1)
        dominant_input = dominant[0][0] if dominant else "literature_chat"
        selected_quotes = self._select_quotes(user_messages)
        all_signals = self._collect_signals(user_messages)
        final_analysis = self._final_analysis(user_messages, profile, dominant_input)
        writing_takeaways = self._collect_writing_takeaways(user_messages)
        is_project_discussion = any(message.task_type == "project_discussion" for message in user_messages)

        discussion_summary = ""
        discussion_options: list[str] = []
        discussion_next_questions: list[str] = []
        discussion_goal = ""
        discussion_constraints: list[str] = []
        discussion_requirements: list[str] = []
        discussion_object_drafts: list[dict[str, Any]] = []

        if is_project_discussion:
            latest_discussion = next((message for message in reversed(user_messages) if message.task_type == "project_discussion"), None)
            discussion_summary, discussion_options, discussion_next_questions = self._build_discussion_digest(user_messages)
            discussion_goal = latest_discussion.goal if latest_discussion else ""
            discussion_constraints = latest_discussion.constraints if latest_discussion else []
            discussion_requirements = self._build_discussion_requirements(user_messages)
            profile_update = None
            pending_understandings: list[str] = []
            draft_result = (
                self.repository.create_discussion_object_drafts(
                    session.project_id,
                    latest_discussion.content,
                    latest_discussion.goal,
                    latest_discussion.constraints,
                    discussion_requirements,
                    discussion_summary,
                    discussion_options,
                    target_object_type=latest_discussion.target_object_type,
                    target_object_id=latest_discussion.target_object_id,
                    linked_object_ids=latest_discussion.linked_object_ids,
                )
                if session.project_id and latest_discussion is not None
                else None
            )
            discussion_object_drafts = [item.to_dict() for item in draft_result.created] if draft_result else []
            object_drafts = discussion_object_drafts
        else:
            profile_update = self.provider.refresh_profile(profile, evidence + self._flatten_evidence(user_messages))
            pending_understandings = self._build_pending_understandings(profile_update, user_messages, session.project_id)
            draft_result = self.repository.create_object_drafts_from_session(session, writing_takeaways) if session.project_id else None
            object_drafts = [item.to_dict() for item in draft_result.created] if draft_result else []

        project_updates = self._build_project_updates(session, writing_takeaways)
        rewrite_summary = None
        if session.allow_rewrite and user_messages and not is_project_discussion:
            rewrite_summary = self.provider.rewrite_editor(user_messages[-1].content, profile).to_dict()
            if not session.archive_policy.store_rewrite_full_text:
                rewrite_summary["rewrite_versions"] = [
                    {
                        "label": version["label"],
                        "what_changed": version["what_changed"],
                        "what_preserved": version["what_preserved"],
                        "risk_note": version["risk_note"],
                    }
                    for version in rewrite_summary["rewrite_versions"]
                ]

        return SessionDigest(
            session_id=session.session_id,
            title=session.title,
            dominant_input_type=dominant_input,
            project_id=session.project_id,
            key_signals=all_signals,
            selected_quotes=selected_quotes,
            final_analysis=final_analysis,
            profile_update=profile_update,
            rewrite_summary=rewrite_summary,
            writing_takeaways=writing_takeaways,
            project_updates=project_updates,
            object_drafts=object_drafts,
            pending_understandings=pending_understandings,
            discussion_summary=discussion_summary,
            discussion_options=discussion_options,
            discussion_next_questions=discussion_next_questions,
            discussion_goal=discussion_goal,
            discussion_constraints=discussion_constraints,
            discussion_requirements=discussion_requirements,
            discussion_object_drafts=discussion_object_drafts,
            summary="这次会话已经完成归档，重点沉淀了作品讨论结论和下一步创作线索。"
            if is_project_discussion
            else "这次会话已经完成归档，重点沉淀了作者偏好、任务结果和作品级写作线索。",
        )

    def _final_analysis(self, user_messages: list[ChatMessage], profile, dominant_input: str) -> dict[str, Any]:
        if not user_messages:
            return {"summary": "本次会话没有可分析的用户输入。"}
        last_message = user_messages[-1]
        if last_message.task_type == "analyze_fragment" or dominant_input == "text_fragment":
            return self.provider.analyze_reader(last_message.content, profile, dominant_input).to_dict()
        if last_message.task_type == "rewrite_fragment":
            return self.provider.rewrite_editor(last_message.content, profile).to_dict()
        if last_message.task_type == "project_discussion":
            return {
                "task_type": last_message.task_type,
                "summary": "本轮为作品讨论，会围绕设定、开局和推进方案沉淀草稿，不进入画像更新。",
            }
        signals, evidence, summary = self.provider.reflect_chat(last_message.content, profile)
        return {
            "task_type": last_message.task_type,
            "profile_signals": signals,
            "evidence_candidates": [item.to_dict() for item in evidence],
            "summary": summary,
        }

    def _select_quotes(self, messages: list[ChatMessage]) -> list[str]:
        quotes: list[str] = []
        for message in messages:
            if any(candidate.weight == "high" for candidate in message.evidence_candidates):
                quotes.append(message.content.strip())
            if len(quotes) == 3:
                break
        return quotes

    def _collect_signals(self, messages: list[ChatMessage]) -> list[str]:
        signals: list[str] = []
        for message in messages:
            for signal in message.extracted_signals:
                if signal not in signals:
                    signals.append(signal)
        return signals[:8]

    def _flatten_evidence(self, messages: list[ChatMessage]) -> list:
        evidence = []
        for message in messages:
            evidence.extend(message.evidence_candidates)
        return evidence

    def _collect_writing_takeaways(self, messages: list[ChatMessage]) -> list[str]:
        takeaways: list[str] = []
        for message in messages:
            if message.goal and f"本轮目标：{message.goal}" not in takeaways:
                takeaways.append(f"本轮目标：{message.goal}")
            for item in message.constraints:
                takeaway = f"约束：{item}"
                if takeaway not in takeaways:
                    takeaways.append(takeaway)
            if message.task_type == "generate_scene":
                tip = "本轮使用了场景生成任务。"
                if tip not in takeaways:
                    takeaways.append(tip)
            if message.task_type == "brainstorm":
                tip = "本轮围绕情节方案做了头脑风暴。"
                if tip not in takeaways:
                    takeaways.append(tip)
            if message.task_type == "project_discussion":
                tip = "本轮围绕作品设定与开局方案进行了讨论。"
                if tip not in takeaways:
                    takeaways.append(tip)
        return takeaways[:8]

    def _build_project_updates(self, session: ChatSession, takeaways: list[str]) -> dict[str, Any] | None:
        if not session.project_id:
            return None
        stage = ""
        for message in reversed(session.messages):
            if message.goal:
                stage = message.goal
                break
        return {
            "current_stage": stage,
            "style_goal": "；".join(item.replace("约束：", "") for item in takeaways if item.startswith("约束："))[:200],
            "outline_summary": "；".join(takeaways[:3]),
        }

    def _build_pending_understandings(self, profile_update, messages: list[ChatMessage], project_id: str | None) -> list[str]:
        notes: list[str] = []
        for item in profile_update.emerging_preferences[:3]:
            scope = f"（作品：{project_id}）" if project_id else "（全局）"
            note = f"待确认：你最近可能更偏好“{item}”{scope}"
            if note not in notes:
                notes.append(note)
        for item in profile_update.rewrite_preferences[:2]:
            note = f"待确认：改写时是否应优先保留“{item}”"
            if note not in notes:
                notes.append(note)
        for message in messages:
            if message.goal:
                note = f"待确认：最近目标经常围绕“{message.goal}”"
                if note not in notes:
                    notes.append(note)
        if not notes and messages:
            latest = messages[-1]
            snippet = latest.content.strip().replace("\n", " ")
            if len(snippet) > 24:
                snippet = snippet[:24] + "…"
            scope = f"（作品：{project_id}）" if project_id else "（全局）"
            notes.append(f"待确认：这轮表达是否说明你在意“{snippet}”{scope}")
        return notes[:6]

    def _build_discussion_digest(self, messages: list[ChatMessage]) -> tuple[str, list[str], list[str]]:
        user_messages = [message for message in messages if message.task_type == "project_discussion"]
        if not user_messages:
            return "", [], []
        latest = user_messages[-1]
        summary_parts: list[str] = []
        if latest.goal:
            summary_parts.append(f"讨论目标围绕“{latest.goal}”。")
        summary_parts.append("本轮重点是在正式写作前，把设定、开局或关系推进方向聊清楚。")
        if latest.constraints:
            summary_parts.append(f"当前讨论约束包括：{' / '.join(latest.constraints[:4])}。")
        options = self._discussion_options(latest)
        next_questions = self._discussion_next_questions(latest)
        return " ".join(summary_parts), options, next_questions

    def _build_discussion_requirements(self, messages: list[ChatMessage]) -> list[str]:
        results: list[str] = []
        markers = ("我要", "希望", "不要", "应该", "重点是")
        for message in messages:
            if message.task_type != "project_discussion":
                continue
            if message.goal:
                results.append(message.goal.strip())
            results.extend([item.strip() for item in message.constraints if item.strip()])
            for line in message.content.replace("。", "\n").replace("！", "\n").splitlines():
                text = line.strip()
                if text and any(marker in text for marker in markers):
                    results.append(text)
        deduped: list[str] = []
        seen: set[str] = set()
        for item in results:
            key = item.strip()
            if not key or key in seen:
                continue
            seen.add(key)
            deduped.append(key)
        return deduped[:8]

    def _discussion_options(self, message: ChatMessage) -> list[str]:
        content = message.content
        options: list[str] = []
        if any(word in content for word in ("开局", "开头", "第一章", "重逢")):
            options.extend(
                [
                    "方案一：先用一个带悬念的场面开局，让人物关系先于背景解释出现。",
                    "方案二：先给出日常表层互动，再慢慢让真正的冲突从细节里浮出来。",
                    "方案三：直接把关键关系放进第一场戏里，用压着不说的话带出后续主线。",
                ]
            )
        elif any(word in content for word in ("设定", "世界观", "背景", "大纲", "主线")):
            options.extend(
                [
                    "方案一：设定只保留最能影响人物选择的部分，其余先留白。",
                    "方案二：先把世界规则和人物处境绑定，再决定哪些信息在前期露出。",
                    "方案三：把设定拆成冲突来源、情感压力和叙事装置三层来做。",
                ]
            )
        else:
            options.extend(
                [
                    "方案一：先把人物想要什么讲清楚，再反推情节要如何为难他们。",
                    "方案二：先确定最强关系张力，再围绕那条线补设定和开局。",
                    "方案三：先找一个最能代表作品气质的场面，把整体方向钉住。",
                ]
            )
        return options[:3]

    def _discussion_next_questions(self, message: ChatMessage) -> list[str]:
        content = message.content
        questions: list[str] = []
        if any(word in content for word in ("开局", "开头", "第一章")):
            questions.extend(
                [
                    "你希望第一场戏先让读者看见冲突，还是先感到气氛不对？",
                    "这部作品的开头最不该过早解释的是什么？",
                ]
            )
        elif any(word in content for word in ("人物", "关系")):
            questions.extend(
                [
                    "这段关系里谁更主动压抑自己，谁更擅长逃避？",
                    "如果只留一个关键误解，它最适合卡在哪个阶段？",
                ]
            )
        else:
            questions.extend(
                [
                    "如果把这部作品压成一句话，你最想保住的核心是什么？",
                    "现在最值得先聊清楚的是设定、人物关系，还是开局场面？",
                ]
            )
        return questions[:2]

    def _make_title(self, content: str) -> str:
        snippet = content.strip().replace("\n", " ")
        if len(snippet) > 18:
            snippet = snippet[:18] + "…"
        return snippet or "未命名会话"

    def _load_sessions(self) -> None:
        state = self.session_store.load()
        self.sessions = {session.session_id: session for session in state.sessions}

    def _save_sessions(self) -> None:
        self.session_store.save(self.list_sessions())
