from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol
from urllib.parse import urlsplit

from .config import AppConfig
from .context_budget import RESERVE, Section, estimate_tokens, pack
from .models import (
    ChatMessage,
    EditorRewrite,
    LiteraryProfile,
    ProfileEvidence,
    ProfileUpdateProposal,
    ProjectGenerationContext,
    ProjectContext,
    ReaderAnalysis,
    RewriteVersion,
)
from .prompts import PromptRepository
from .remote import ProviderError, chat_message, message_text, resolve_wire_api


class ProviderProtocol(Protocol):
    provider_name: str
    runtime_mode: str

    def analyze_reader(
        self,
        content: str,
        profile: LiteraryProfile,
        input_type: str,
        intent_hint: str | None = None,
    ) -> ReaderAnalysis: ...

    def rewrite_editor(self, content: str, profile: LiteraryProfile, style_targets: list[str] | None = None) -> EditorRewrite: ...

    def reflect_chat(self, content: str, profile: LiteraryProfile) -> tuple[list[str], list[ProfileEvidence], str]: ...

    def refresh_profile(self, profile: LiteraryProfile, evidence: list[ProfileEvidence]) -> ProfileUpdateProposal: ...

    def generate_chat_reply(
        self,
        user_message: ChatMessage,
        profile: LiteraryProfile,
        project_context: ProjectContext | None = None,
        generation_context: ProjectGenerationContext | None = None,
        conversation_history: list[ChatMessage] | None = None,
        draft_context: str | None = None,
    ) -> tuple[str, list[str], list[ProfileEvidence]]: ...

    def check_foreshadowing(
        self,
        project_context: ProjectContext | None,
        chapters: list[dict[str, Any]],
    ) -> dict[str, Any]: ...


    def analyze_pacing(
        self,
        chapter_text: str,
        chapter_number: int | None = None,
        project_context: ProjectContext | None = None,
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class ProviderRuntime:
    provider: ProviderProtocol
    configured_provider: str
    active_provider: str
    runtime_mode: str
    used_fallback: bool
    startup_message: str


class HeuristicProvider:
    provider_name = "heuristic"
    runtime_mode = "fallback"

    DIRECT_WORDS = ("很", "非常", "因为", "其实", "她很", "他很", "我很", "爱", "恨", "伤心", "难过")
    RESTRAINED_CUES = ("没说", "没有说", "沉默", "只", "轻轻", "窗", "杯子", "眼神", "停顿", "拉严")
    TENSION_CUES = ("误解", "沉默", "没接", "停住", "没有回答", "看着", "关系", "门口")

    def analyze_reader(
        self,
        content: str,
        profile: LiteraryProfile,
        input_type: str,
        intent_hint: str | None = None,
    ) -> ReaderAnalysis:
        direct_hits = sum(content.count(word) for word in self.DIRECT_WORDS)
        restrained_hits = sum(content.count(word) for word in self.RESTRAINED_CUES)
        tension_hits = sum(content.count(word) for word in self.TENSION_CUES)
        dialogue_hits = content.count("“") + content.count('"')

        if len(content.strip()) < 12:
            emotion_core = "输入过短，情绪核心暂时不稳定，只能看到一个模糊的方向。"
            literary_texture = "信息不足，文学气质偏未定。"
            alignment = "不确定"
            subtext = "可能有潜台词，但现有文本不足以确认。"
        else:
            emotion_core = self._emotion_core(content, direct_hits, restrained_hits, tension_hits)
            literary_texture = self._texture(direct_hits, restrained_hits, tension_hits, dialogue_hits)
            alignment = self._alignment(profile, direct_hits, restrained_hits, tension_hits)
            subtext = self._subtext(content, restrained_hits, tension_hits)

        deviation_points = self._deviation_points(profile, direct_hits, restrained_hits, tension_hits, content)
        evidence_signals = self._evidence_signals(profile, direct_hits, restrained_hits, tension_hits, input_type, content)
        summary = f"这段文字的情绪核心是：{emotion_core} 整体气质偏向{literary_texture}，与当前画像的对齐判断为“{alignment}”。"
        return ReaderAnalysis(
            emotion_core=emotion_core,
            literary_texture=literary_texture,
            alignment=alignment,
            subtext=subtext,
            deviation_points=deviation_points,
            evidence_based_profile_signals=evidence_signals,
            summary=summary,
        )

    def rewrite_editor(self, content: str, profile: LiteraryProfile, style_targets: list[str] | None = None) -> EditorRewrite:
        base = content.strip()
        styles = style_targets or ["克制版", "留白版", "张力强化版"]
        versions: list[RewriteVersion] = []
        for style in styles[:3]:
            if style == "克制版":
                text = self._restrained_rewrite(base)
                changed = "压低情绪解释，尽量用动作和停顿替代直白判断。"
            elif style == "留白版":
                text = self._elliptical_rewrite(base)
                changed = "减少说明性句子，把信息留在动作后面，让读者自己补全。"
            else:
                text = self._tension_rewrite(base)
                changed = "强化场面里的对峙感和没说出口的关系压力。"
            versions.append(
                RewriteVersion(
                    label=style,
                    rewrite_text=text,
                    what_changed=changed,
                    what_preserved="保留了原文的事件事实、人物关系事实和基本叙事方向。",
                    risk_note="风格实验可能改变语气重心，但不应引入新情节。",
                )
            )
        summary = f"已基于当前画像生成 {len(versions)} 个改写版本，方向围绕克制、留白和关系张力。"
        return EditorRewrite(rewrite_versions=versions, summary=summary)

    def reflect_chat(self, content: str, profile: LiteraryProfile) -> tuple[list[str], list[ProfileEvidence], str]:
        signals: list[str] = []
        stances: list[tuple[str, str]] = []
        if any(word in content for word in ("喜欢", "有感觉", "打动", "对味")):
            signals.append("用户在主动陈述喜好，适合作为画像正向证据。")
            stances.append(("like", "正向偏好"))
        if any(word in content for word in ("不喜欢", "太直白", "说教", "解释太多")):
            signals.append("用户在明确排斥某类表达，适合作为反向证据。")
            stances.append(("dislike", "反向偏好"))
        extracted_tags = [item for item in profile.preferences + profile.anti_preferences if item in content]
        if not extracted_tags:
            extracted_tags = self._guess_tags_from_content(content)
        evidence: list[ProfileEvidence] = []
        for index, (stance, _) in enumerate(stances or [("observe", "观察记录")], start=1):
            evidence.append(
                ProfileEvidence(
                    evidence_id=f"CANDIDATE-{index:03d}",
                    input_type="literature_chat",
                    stance=stance,
                    tags=extracted_tags or ["待确认"],
                    trigger_text=content.strip(),
                    reason="由文学讨论自动提取，等待人工确认后写入正式证据日志。",
                    weight="high" if stance != "observe" else "medium",
                )
            )
        summary = "已从文学讨论中提炼出偏好信号与证据候选，默认不直接写入正式画像。"
        fallback = ["讨论里还没有足够明确的偏好陈述，建议继续补充更具体的片段感受。"]
        return signals or fallback, evidence, summary

    def refresh_profile(self, profile: LiteraryProfile, evidence: list[ProfileEvidence]) -> ProfileUpdateProposal:
        like_counter: Counter[str] = Counter()
        dislike_counter: Counter[str] = Counter()
        for item in evidence:
            if item.stance == "like":
                like_counter.update(item.tags)
            elif item.stance == "dislike":
                dislike_counter.update(item.tags)
        stable = [tag for tag, count in like_counter.items() if count >= 1]
        emerging = [tag for tag, count in like_counter.items() if tag not in profile.preferences and count >= 1]
        conflicts = [tag for tag in like_counter if tag in dislike_counter]
        anti = [tag for tag, count in dislike_counter.items() if count >= 1]
        confidence_notes = []
        if conflicts:
            confidence_notes.append("存在相互冲突的偏好信号，建议保留并降低置信度。")
        if not stable:
            confidence_notes.append("近期证据不足，暂不建议调整正式画像。")
        if stable:
            confidence_notes.append("近期重复证据支持这些偏好继续保留。")
        summary = "已根据证据日志生成画像建议稿，结果适合人工审阅后再写回正式画像。"
        narrative_preferences = [tag for tag in stable if any(word in tag for word in ("叙事", "节奏", "视角", "留白"))]
        relationship_patterns = [tag for tag in stable if any(word in tag for word in ("关系", "暧昧", "误解", "拉扯"))]
        preferred_themes = [tag for tag in stable if any(word in tag for word in ("成长", "亲密", "家庭", "失去", "未完成"))]
        writing_weaknesses = [tag for tag in anti if any(word in tag for word in ("强解释", "说教", "直白"))]
        rewrite_preferences = [tag for tag in stable if any(word in tag for word in ("克制", "留白", "张力"))]
        return ProfileUpdateProposal(
            stable_preferences=stable,
            emerging_preferences=emerging,
            conflicts=conflicts,
            anti_preferences=anti,
            confidence_notes=confidence_notes,
            summary=summary,
            narrative_preferences=narrative_preferences,
            relationship_patterns=relationship_patterns,
            preferred_themes=preferred_themes,
            writing_weaknesses=writing_weaknesses,
            rewrite_preferences=rewrite_preferences,
        )

    def check_foreshadowing(
        self,
        project_context: ProjectContext | None,
        chapters: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "planted": [],
            "paid_off": [],
            "dangling": [],
            "suggestions": ["伏笔分析需要远程模型支持，请切换到 Mimo 或其他云端 provider。"],
            "summary": "当前使用本地 heuristic 模型，无法进行深度伏笔分析。",
        }


    def analyze_pacing(
        self,
        chapter_text: str,
        chapter_number: int | None = None,
        project_context: ProjectContext | None = None,
    ) -> dict[str, Any]:
        return {
            "scenes": [],
            "bottlenecks": [],
            "curve": [],
            "summary": "当前使用本地 heuristic 模型，无法进行节奏分析。",
        }

    def generate_chat_reply(
        self,
        user_message: ChatMessage,
        profile: LiteraryProfile,
        project_context: ProjectContext | None = None,
        generation_context: ProjectGenerationContext | None = None,
        conversation_history: list[ChatMessage] | None = None,
        draft_context: str | None = None,
    ) -> tuple[str, list[str], list[ProfileEvidence]]:
        if draft_context:
            word_count = len(re.findall(r"[一-鿿]", draft_context)) + len(re.findall(r"[a-zA-Z]+", draft_context))
            reply = f"已读取当前章节内容，共 {word_count} 字。如需更细致的反馈，请切换到远程模型。"
            signals = [f"已读取 {word_count} 字的章节草稿。"]
            return reply, signals, []
        if user_message.task_type == "project_discussion":
            reply = self._project_discussion_reply(
                user_message.content,
                profile,
                project_context,
                generation_context,
                user_message.goal,
                user_message.constraints,
                conversation_history or [],
            )
            signals = [
                "本轮按作品讨论模式回应，不写入作者画像。",
                "已结合前文讨论和现有画像继续推进方案。",
            ]
            return reply, signals, []
        if user_message.task_type == "analyze_fragment" or user_message.input_type == "text_fragment":
            analysis = self.analyze_reader(user_message.content, profile, user_message.input_type)
            project_hint = ""
            if project_context and project_context.project.style_goal:
                project_hint = f" 结合当前作品的风格目标“{project_context.project.style_goal}”来看，"
            reply = (
                f"我先按你的读者画像读了一遍。这段文字目前更接近“{analysis.literary_texture}”，"
                f"对齐判断是“{analysis.alignment}”。{project_hint}如果你愿意，我可以继续保持 Reader 视角往下拆潜台词，"
                "或者在你明确允许后切到 Editor 给出多版本改写。"
            )
            return reply, analysis.evidence_based_profile_signals, []
        if user_message.task_type == "rewrite_fragment":
            rewrite = self.rewrite_editor(user_message.content, profile)
            labels = " / ".join(version.label for version in rewrite.rewrite_versions)
            reply = f"我先按你的写作偏好给出三个改写方向：{labels}。如果你要，我可以继续针对其中一版细修。"
            signals = ["优先沿用你的克制与留白取向。", "改写保持事件事实不变。"]
            return reply, signals, []
        if user_message.task_type == "generate_scene":
            project_hint = f"，作品当前目标是“{project_context.project.style_goal}”" if project_context and project_context.project.style_goal else ""
            reply = f"我先按你的作者画像{project_hint}起一版场景：\n\n{self._generate_scene_draft(user_message.content, profile, project_context, generation_context)}"
            signals = ["已按作者画像起草新场景。", "优先保留克制、关系张力和不说破。"]
            return reply, signals, []
        if user_message.task_type == "brainstorm":
            reply = self._brainstorm_reply(user_message.content, profile, project_context, generation_context)
            signals = ["已围绕冲突和关系推进给出方案。", "建议先从一个方案试写。"]
            return reply, signals, []
        signals, evidence, _ = self.reflect_chat(user_message.content, profile)
        reply = "我先把这轮对话里的审美信号抓出来了，后面会在会话归档时整理进画像证据。"
        if "不喜欢" in user_message.content:
            reply += " 这次排斥点很清晰，适合作为反向标准。"
        return reply, signals, evidence

    def _project_discussion_reply(
        self,
        content: str,
        profile: LiteraryProfile,
        project_context: ProjectContext | None,
        generation_context: ProjectGenerationContext | None,
        goal: str,
        constraints: list[str],
        conversation_history: list[ChatMessage],
    ) -> str:
        focus = goal or "作品设定与开局"
        style_hint = " / ".join(profile.rewrite_preferences[:2] or profile.preferences[:2] or ["克制", "留白"])
        project_hint = ""
        if project_context:
            project_hint = f" 结合当前作品《{project_context.project.title}》的风格目标“{project_context.project.style_goal or '待补充'}”，"
        context_hint = self._generation_context_hint(generation_context)
        history_hint = self._discussion_history_hint(conversation_history)
        options = self._discussion_options(content, focus)
        risks = self._discussion_risks(content)
        next_step = self._discussion_next_step(content, constraints)
        opening = "我先按作品讨论模式来陪你推这个方向。"
        if history_hint:
            opening = f"我先顺着前面已经聊到的“{history_hint}”往下推。"
        return (
            f"{opening}你现在主要在摸索“{focus}”。{project_hint}"
            f"{context_hint}"
            f"我会尽量沿用你偏好的{style_hint}气质，但这轮不会拿去更新画像。\n\n"
            f"我先给你三个可推进方向：\n{options}\n\n"
            f"当前最需要留意的是：{risks}\n\n"
            f"下一步我建议我们优先聊：{next_step}"
        )

    def _discussion_history_hint(self, conversation_history: list[ChatMessage]) -> str:
        user_messages = [
            message.content.strip().replace("\n", " ")
            for message in conversation_history
            if message.role == "user" and message.task_type == "project_discussion" and message.content.strip()
        ]
        if not user_messages:
            return ""
        recent: list[str] = []
        for item in user_messages[-2:]:
            snippet = item[:24] + ("…" if len(item) > 24 else "")
            if snippet not in recent:
                recent.append(snippet)
        return " / ".join(recent)

    def _discussion_options(self, content: str, focus: str) -> str:
        if any(word in content for word in ("开局", "开头", "第一章", "重逢")):
            return "\n".join(
                [
                    "1. 先把最有气氛的一场对峙放在开头，让关系张力先抓住读者。",
                    "2. 先从表面平静的日常切入，再慢慢显出下面压着的旧事。",
                    "3. 先抛出一个人物当下必须面对的小问题，让世界和关系顺着行动露出来。",
                ]
            )
        if any(word in content for word in ("设定", "世界观", "背景")):
            return "\n".join(
                [
                    "1. 只保留会直接改变人物选择的设定，其余先不急着展开。",
                    "2. 先决定读者最早必须知道的规则，再反推哪些信息可以延后。",
                    "3. 把设定当成关系压力来源，而不是单独堆背景说明。",
                ]
            )
        return "\n".join(
            [
                f"1. 先把“{focus}”压成一句最核心的创作判断，再围绕它扩展。",
                "2. 先把人物最想逃避或最不敢说破的部分定下来，让后续结构更稳。",
                "3. 先找一个最能代表作品气质的场面，当成后续讨论的锚点。",
            ]
        )

    def _discussion_risks(self, content: str) -> str:
        if any(word in content for word in ("设定", "世界观", "背景")):
            return "设定很容易越聊越满，最后把人物和情绪挤到后面。"
        if any(word in content for word in ("开局", "开头", "第一章")):
            return "开头最容易一次交代太多，反而把真正有力的悬念提前说掉。"
        return "如果现在同时推进设定、关系和主线，很容易每一块都只落到半成品。"

    def _discussion_next_step(self, content: str, constraints: list[str]) -> str:
        if constraints:
            return f"怎么让它满足“{' / '.join(constraints[:3])}”这些约束，同时又不显得用力。"
        if any(word in content for word in ("关系", "人物")):
            return "这段关系里真正的拉扯点到底是什么，以及谁更怕先说破。"
        return "你最想先钉住的那一个核心判断，然后再展开设定或开局。"

    def _emotion_core(self, content: str, direct_hits: int, restrained_hits: int, tension_hits: int) -> str:
        if tension_hits > 0 and restrained_hits > 0:
            return "表层平静下的关系拉扯，情绪主要通过停顿、动作和回避显露。"
        if direct_hits > restrained_hits:
            return "情绪被较直接地说出，重点在明确表达感受。"
        return "情绪较克制，核心像是没说出口的失落、犹疑或疏离。"

    def _texture(self, direct_hits: int, restrained_hits: int, tension_hits: int, dialogue_hits: int) -> str:
        labels: list[str] = []
        if restrained_hits >= direct_hits:
            labels.append("克制")
        if tension_hits > 0:
            labels.append("关系张力")
        if direct_hits > restrained_hits:
            labels.append("直白")
        if dialogue_hits > 0:
            labels.append("对话驱动")
        return " / ".join(labels or ["中性"])

    def _alignment(self, profile: LiteraryProfile, direct_hits: int, restrained_hits: int, tension_hits: int) -> str:
        preferred = restrained_hits + tension_hits
        rejected = direct_hits
        if preferred >= rejected + 1:
            return "对齐"
        if preferred == rejected:
            return "部分偏离"
        return "明显偏离"

    def _subtext(self, content: str, restrained_hits: int, tension_hits: int) -> str:
        if restrained_hits + tension_hits == 0:
            return "潜台词较少，文本更偏向于直接交代。"
        if "没事" in content or "没关系" in content:
            return "口头上的平静可能是在遮挡真正的受伤或防备。"
        return "潜台词更像是关系里有人在回避、误解或压住真实情绪。"

    def _deviation_points(
        self,
        profile: LiteraryProfile,
        direct_hits: int,
        restrained_hits: int,
        tension_hits: int,
        content: str,
    ) -> list[str]:
        issues: list[str] = []
        if direct_hits > restrained_hits:
            issues.append("文本里解释性和直给情绪偏多，容易偏离你偏好的克制表达。")
        if tension_hits == 0 and any("关系张力" in item for item in profile.preferences):
            issues.append("关系压力感偏弱，潜台词没有充分顶住场面。")
        if len(re.findall(r"[，。！？；]", content)) <= 1:
            issues.append("片段较短，能承载的留白层次有限。")
        return issues or ["当前没有明显硬伤，主要看你是否想进一步增强留白。"]

    def _evidence_signals(
        self,
        profile: LiteraryProfile,
        direct_hits: int,
        restrained_hits: int,
        tension_hits: int,
        input_type: str,
        content: str,
    ) -> list[str]:
        signals: list[str] = [f"输入类型：{input_type}"]
        if restrained_hits > 0:
            signals.append("文本出现动作或停顿型表达，符合画像里的克制倾向。")
        if tension_hits > 0:
            signals.append("文本包含没说破的关系压力，贴近画像里的敏感点。")
        if direct_hits > restrained_hits:
            signals.append("文本存在直白解释倾向，可作为反向标准信号。")
        if len(content.strip()) < 12:
            signals.append("文本过短，本轮信号置信度偏低。")
        return signals

    def _guess_tags_from_content(self, content: str) -> list[str]:
        guesses: list[str] = []
        keyword_map = {
            "留白": ("留白", "没说", "没有说"),
            "克制表达": ("克制", "压着", "不说"),
            "关系张力": ("关系", "张力", "误解", "沉默"),
            "强解释": ("解释", "因为", "太直白"),
            "说教式表达": ("说教", "总结", "升华"),
        }
        for label, words in keyword_map.items():
            if any(word in content for word in words):
                guesses.append(label)
        return guesses

    def _restrained_rewrite(self, text: str) -> str:
        updated = text.replace("她很伤心，因为", "她没说什么。").replace("他很", "他")
        if updated == text:
            updated = text.replace("说", "只说", 1)
        return updated

    def _elliptical_rewrite(self, text: str) -> str:
        updated = text.replace("因为", "。").replace("所以", "")
        if not updated.endswith("。"):
            updated += "。"
        return updated

    def _tension_rewrite(self, text: str) -> str:
        if "没事" in text:
            return text.replace("没事", "没事。说完他就把手收了回去")
        return f"{text} 话停在那儿，谁也没有往下接。"

    def _generate_scene_draft(
        self,
        content: str,
        profile: LiteraryProfile,
        project_context: ProjectContext | None,
        generation_context: ProjectGenerationContext | None = None,
    ) -> str:
        intro = "场景里先让动作和停顿带出情绪。"
        if project_context and project_context.project.character_summary:
            intro = f"延续作品里的人物关系基调：{project_context.project.character_summary[:40]}。"
        context_hint = self._generation_context_hint(generation_context)
        voice = " ".join(profile.rewrite_preferences[:2] or ["克制", "留白"])
        return f"{intro}{context_hint} {content.strip()} 她先开口，却只说了一半，剩下的都落在了那点{voice}里。"

    def _brainstorm_reply(
        self,
        content: str,
        profile: LiteraryProfile,
        project_context: ProjectContext | None,
        generation_context: ProjectGenerationContext | None = None,
    ) -> str:
        stage_hint = project_context.project.current_stage if project_context else ""
        context_hint = self._generation_context_hint(generation_context)
        options = [
            "方案一：把冲突藏在日常动作里，让两个人都不正面回应真正的问题。",
            "方案二：先让关系短暂缓和，再用一句轻描淡写的话把张力重新拎起来。",
            "方案三：不扩大事件，只增加误解和停顿，让场面更闷、更贴近你的克制风格。",
        ]
        header = f"我先按你偏好的关系推进方式拆三个方向。{stage_hint and (' 当前阶段可参考：' + stage_hint)}{context_hint}"
        return header + "\n\n" + "\n".join(options)

    def _generation_context_hint(self, generation_context: ProjectGenerationContext | None) -> str:
        if generation_context is None:
            return ""
        parts: list[str] = []
        if generation_context.selected_sources:
            parts.append(f" 这轮会显式调用 {', '.join(generation_context.selected_sources)}。")
        selected_titles = [str(item.get('title', '')).strip() for item in generation_context.selected_objects[:3] if str(item.get('title', '')).strip()]
        if selected_titles:
            parts.append(f" 已纳入对象：{' / '.join(selected_titles)}。")
        return "".join(parts)


class OpenAICompatibleProvider:
    runtime_mode = "remote"

    def __init__(self, base_url: str, api_key: str, model: str, prompts: dict[str, str],
                 provider_name: str = "openai_compatible", *, wire_api: str = "", reasoning_effort: str = "",
                 responses_stream: bool | None = None) -> None:
        self.wire_api = resolve_wire_api(base_url, wire_api, provider_name)
        if responses_stream is None:
            # This route requires SSE even for a single short reply. Decide before sending, not by retrying.
            try:
                host = urlsplit(base_url.strip()).hostname
            except ValueError:
                host = None  # Normal URL validation reports the error without logging the URL.
            responses_stream = provider_name.strip().lower() == "liangrekui" or host == "api.liangrekui.com"
        self.responses_stream = self.wire_api == "responses" and responses_stream
        self.reasoning_effort = reasoning_effort
        self.base_url = base_url.strip()
        self.api_key = api_key
        self.model = model
        self.prompts = prompts
        self.provider_name = provider_name

    def analyze_reader(
        self,
        content: str,
        profile: LiteraryProfile,
        input_type: str,
        intent_hint: str | None = None,
    ) -> ReaderAnalysis:
        payload = self._chat_json(
            self.prompts["reader"],
            {
                "profile": profile.to_dict(),
                "input_type": input_type,
                "intent_hint": intent_hint,
                "content": content,
            },
        )
        return ReaderAnalysis(
            emotion_core=self._require_str(payload, "emotion_core"),
            literary_texture=self._require_str(payload, "literary_texture"),
            alignment=self._require_str(payload, "alignment"),
            subtext=self._require_str(payload, "subtext"),
            deviation_points=self._require_str_list(payload, "deviation_points"),
            evidence_based_profile_signals=self._require_str_list(payload, "evidence_based_profile_signals"),
            summary=self._require_str(payload, "summary"),
        )

    def rewrite_editor(self, content: str, profile: LiteraryProfile, style_targets: list[str] | None = None) -> EditorRewrite:
        payload = self._chat_json(
            self.prompts["editor"],
            {
                "profile": profile.to_dict(),
                "style_targets": style_targets or ["克制版", "留白版", "张力强化版"],
                "content": content,
            },
        )
        versions_payload = payload.get("rewrite_versions")
        if not isinstance(versions_payload, list) or not versions_payload:
            raise ProviderError("format", "云模型返回的 rewrite_versions 缺失或格式不正确。")
        versions: list[RewriteVersion] = []
        for item in versions_payload[:3]:
            if not isinstance(item, dict):
                raise ProviderError("format", "云模型返回的 rewrite_versions 项格式不正确。")
            versions.append(
                RewriteVersion(
                    label=self._require_str(item, "label"),
                    rewrite_text=self._require_str(item, "rewrite_text"),
                    what_changed=self._require_str(item, "what_changed"),
                    what_preserved=self._require_str(item, "what_preserved"),
                    risk_note=self._require_str(item, "risk_note"),
                )
            )
        return EditorRewrite(rewrite_versions=versions, summary=self._require_str(payload, "summary"))

    def reflect_chat(self, content: str, profile: LiteraryProfile) -> tuple[list[str], list[ProfileEvidence], str]:
        payload = self._chat_json(
            self.prompts["chat"],
            {
                "profile": profile.to_dict(),
                "content": content,
            },
        )
        evidence_payload = payload.get("evidence_candidates", [])
        if not isinstance(evidence_payload, list):
            raise ProviderError("format", "云模型返回的 evidence_candidates 格式不正确。")
        evidence = [self._parse_evidence(item, default_input_type="literature_chat") for item in evidence_payload]
        return (
            self._require_str_list(payload, "profile_signals"),
            evidence,
            self._require_str(payload, "summary"),
        )

    def refresh_profile(self, profile: LiteraryProfile, evidence: list[ProfileEvidence]) -> ProfileUpdateProposal:
        payload = self._chat_json(
            self.prompts["memory_updater"],
            {
                "profile": profile.to_dict(),
                "evidence": [item.to_dict() for item in evidence],
            },
        )
        return ProfileUpdateProposal(
            stable_preferences=self._require_str_list(payload, "stable_preferences"),
            emerging_preferences=self._require_str_list(payload, "emerging_preferences"),
            conflicts=self._require_str_list(payload, "conflicts"),
            anti_preferences=self._require_str_list(payload, "anti_preferences"),
            confidence_notes=self._require_str_list(payload, "confidence_notes"),
            summary=self._require_str(payload, "summary"),
            narrative_preferences=self._optional_str_list(payload, "narrative_preferences"),
            relationship_patterns=self._optional_str_list(payload, "relationship_patterns"),
            preferred_themes=self._optional_str_list(payload, "preferred_themes"),
            writing_weaknesses=self._optional_str_list(payload, "writing_weaknesses"),
            rewrite_preferences=self._optional_str_list(payload, "rewrite_preferences"),
        )

    def generate_chat_reply(
        self,
        user_message: ChatMessage,
        profile: LiteraryProfile,
        project_context: ProjectContext | None = None,
        generation_context: ProjectGenerationContext | None = None,
        conversation_history: list[ChatMessage] | None = None,
        draft_context: str | None = None,
    ) -> tuple[str, list[str], list[ProfileEvidence]]:
        system_prompt = self.prompts["chat"]
        budget = max(0, 120000 - RESERVE - estimate_tokens(system_prompt) - estimate_tokens(user_message.content))

        sections: list[Section] = []

        sections.append(Section(priority=90, name="profile", text=json.dumps(profile.to_dict(), ensure_ascii=False)))

        if project_context:
            pc = project_context
            sections.append(Section(
                priority=80, name="project_basics",
                text=json.dumps({
                    "title": pc.project.title,
                    "concept": pc.project.concept,
                    "style_goal": pc.project.style_goal,
                    "character_summary": pc.project.character_summary,
                    "current_stage": pc.project.current_stage,
                }, ensure_ascii=False),
            ))
            if pc.characters:
                sections.append(Section(priority=50, name="characters", text=json.dumps(pc.characters)))
            if pc.relations:
                sections.append(Section(priority=50, name="relations", text=json.dumps(pc.relations)))
            if pc.chapters:
                sections.append(Section(priority=40, name="chapters", text=json.dumps(pc.chapters)))
            if pc.scene_notes:
                sections.append(Section(priority=40, name="scenes", text=json.dumps(pc.scene_notes)))
            if pc.reviews:
                sections.append(Section(priority=30, name="reviews", text=json.dumps(pc.reviews)))

        if generation_context:
            gc = generation_context
            if gc.project_summary:
                sections.append(Section(priority=80, name="project_summary", text=gc.project_summary))
            if gc.outline_summary:
                sections.append(Section(priority=50, name="outline_summary", text=gc.outline_summary))
            if gc.selected_objects:
                sections.append(Section(priority=70, name="selected_objects", text=json.dumps(gc.selected_objects, ensure_ascii=False)))
            for src_name, src_list, src_compact_list in [
                ("outline_objects", gc.outline_objects, None),
                ("gen_characters", gc.characters, [dict(list(d.items())[:4]) for d in gc.characters]),
                ("gen_relations", gc.relations, [dict(list(d.items())[:4]) for d in gc.relations]),
                ("gen_chapters", gc.chapters, [dict(list(d.items())[:4]) for d in gc.chapters]),
                ("gen_scenes", gc.scenes, [dict(list(d.items())[:4]) for d in gc.scenes]),
            ]:
                if src_list:
                    compact = json.dumps(src_compact_list or src_list, ensure_ascii=False) if src_compact_list else None
                    sections.append(Section(priority=50, name=src_name, text=json.dumps(src_list, ensure_ascii=False), compact_text=compact))

        messages = conversation_history or []
        if messages:
            recent = messages[-6:]
            older = messages[:-6] if len(messages) > 6 else []
            if recent:
                sections.append(Section(priority=85, name="recent_conversation", text=json.dumps(
                    [{"role": m.role, "content": m.content, "task_type": m.task_type, "created_at": m.created_at} for m in recent],
                    ensure_ascii=False,
                )))
            if older:
                sections.append(Section(priority=30, name="older_conversation", text=json.dumps(
                    [{"role": m.role, "content": m.content[:80]} for m in older],
                    ensure_ascii=False,
                )))

        packed, folded = pack(sections, budget)

        parsed_packed: dict[str, Any] = {}
        for key, value in packed.items():
            try:
                parsed_packed[key] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                parsed_packed[key] = value

        payload_dict: dict[str, Any] = {
            "content": user_message.content,
            "input_type": user_message.input_type,
            "mode": user_message.mode,
            "task_type": user_message.task_type,
            "goal": user_message.goal,
            "constraints": user_message.constraints,
            "message_id": user_message.message_id,
            "respond_as_chat": True,
            **parsed_packed,
        }
        if folded:
            payload_dict["_folded_sections"] = folded
        if draft_context:
            payload_dict["draft_context"] = draft_context
        payload = self._chat_json(system_prompt, payload_dict)
        evidence: list[ProfileEvidence] = []
        if user_message.task_type != "project_discussion":
            evidence_payload = payload.get("evidence_candidates", [])
            if not isinstance(evidence_payload, list):
                raise ProviderError("format", "云模型返回的 evidence_candidates 格式不正确。")
            evidence = [self._parse_evidence(item, default_input_type=user_message.input_type) for item in evidence_payload]
        return (
            self._require_str(payload, "assistant_reply"),
            self._require_str_list(payload, "lightweight_signals"),
            evidence,
        )

    def check_foreshadowing(
        self,
        project_context: ProjectContext | None,
        chapters: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return self._chat_json(
            self.prompts["foreshadowing_check"],
            {
                "project_context": project_context.to_dict() if project_context else None,
                "chapters": chapters,
            },
        )


    def analyze_pacing(
        self,
        chapter_text: str,
        chapter_number: int | None = None,
        project_context: ProjectContext | None = None,
    ) -> dict[str, Any]:
        return self._chat_json(
            self.prompts["pacing_analysis"],
            {
                "chapter_text": chapter_text,
                "chapter_number": chapter_number,
                "project_context": project_context.to_dict() if project_context else None,
            },
        )

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.responses_stream:
            payload["stream"] = True
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        return chat_message(self.base_url, self.api_key, payload, wire_api=self.wire_api)

    def chat_with_tools(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_executor: Any = None,
        max_steps: int = 6,
    ) -> tuple[str, list[dict[str, Any]]]:
        trace: list[dict[str, Any]] = []
        current_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}, *messages]

        for step in range(max_steps):
            payload_dict: dict[str, Any] = {"model": self.model, "messages": current_messages}
            if tools:
                payload_dict["tools"] = tools
            message = self._request(payload_dict)

            # 部分 OpenAI-compatible 服务返回 tool_calls 时 finish_reason 不一定是
            # "tool_calls"，只要消息里带 tool_calls 就按工具调用处理。
            if message.get("tool_calls"):
                calls = message["tool_calls"]
                if not isinstance(calls, list) or not all(
                    isinstance(tc, dict) and isinstance(tc.get("function"), dict) for tc in calls
                ):
                    raise ProviderError("format", "模型返回的工具调用格式不正确，请检查是否支持工具调用。")
                current_messages.append(message)
                for tc in calls:
                    fn = tc.get("function", {})
                    tool_name = fn.get("name", "")
                    raw_args = fn.get("arguments", "{}")
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except json.JSONDecodeError:
                        raise ProviderError("format", "模型返回了无效的工具参数，未执行该调用。") from None
                    if not isinstance(args, dict):
                        raise ProviderError("format", "模型返回的工具参数不是对象，未执行该调用。")
                    if tool_executor:
                        try:
                            result = tool_executor(tool_name, args)
                        except Exception as exc:  # noqa: BLE001 - 工具异常回喂模型而不是整轮崩掉
                            result = {"error": f"tool_failed: {exc}"}
                    else:
                        result = {"error": "no executor"}
                    trace.append({"step": step, "tool": tool_name, "arguments": args, "result": result})
                    current_messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                continue

            return message_text(message), trace

        # 工具轮次触顶：返回已完成工具调用的部分结果，而不是空字符串。
        if trace:
            lines = [f"已达到工具调用轮次上限（{max_steps} 轮），以下是已完成的部分结果："]
            for item in trace:
                result = item.get("result")
                summary = json.dumps(result, ensure_ascii=False)[:300] if result is not None else ""
                lines.append(f"- {item.get('tool', 'tool')}: {summary}")
            return "\n".join(lines), trace
        return f"已达到工具调用轮次上限（{max_steps} 轮），本步未产出可用结果。", trace

    def compose_candidate(self, instruction: str, context: dict[str, str]) -> str:
        # The candidate is an editable document, not a structured workflow response.
        raw = self.chat(instruction + " 直接返回中文文本，不要 JSON 包装或代码块。",
                        json.dumps(context, ensure_ascii=False), structured=False)
        text = self._unfence(raw)
        if text.startswith("{"):
            # Older prompts and some gateways still return a JSON content envelope.
            return self._require_str(self._parse_json_object(text), "content")
        if not text:
            raise ProviderError("empty", "模型未返回可用的候选内容，请调整要求后重试。")
        return text

    def _chat_json(self, system_prompt: str, user_payload: dict[str, Any]) -> dict[str, Any]:
        user_prompt = json.dumps(user_payload, ensure_ascii=False, indent=2)
        return self._parse_json_object(self.chat(system_prompt, user_prompt))

    def chat(self, system_prompt: str, user_prompt: str, *, structured: bool = True) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if structured:
            payload["response_format"] = {"type": "json_object"}
        return message_text(self._request(payload))

    @staticmethod
    def _unfence(raw: str) -> str:
        text = raw.strip()
        match = re.fullmatch(r"```(?:json|text|markdown|md)?\s*(.*?)\s*```", text, re.IGNORECASE | re.DOTALL)
        return match[1].strip() if match else text

    def _parse_json_object(self, raw: str) -> dict[str, Any]:
        try:
            payload = json.loads(self._unfence(raw))
        except json.JSONDecodeError:
            raise ProviderError("format", "云模型返回了无法解析的 JSON，请检查模型是否支持结构化输出。") from None
        if not isinstance(payload, dict):
            raise ProviderError("format", "云模型返回的 JSON 顶层必须是对象。")
        return payload

    def _parse_evidence(self, item: Any, default_input_type: str) -> ProfileEvidence:
        if not isinstance(item, dict):
            raise ProviderError("format", "云模型返回的 evidence_candidates 项格式不正确。")
        tags = self._require_str_list(item, "tags")
        return ProfileEvidence(
            evidence_id=self._require_str(item, "evidence_id"),
            input_type=item.get("input_type", default_input_type) or default_input_type,
            stance=self._require_str(item, "stance"),
            tags=tags,
            trigger_text=self._require_str(item, "trigger_text"),
            reason=self._require_str(item, "reason"),
            created_at=str(item.get("created_at", date.today().isoformat())) or date.today().isoformat(),
            session_id=item.get("session_id"),
            weight=str(item.get("weight", "medium")),
        )

    def _require_str(self, payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ProviderError("format", f"云模型返回缺少有效字段：{key}")
        return value.strip()

    def _require_str_list(self, payload: dict[str, Any], key: str) -> list[str]:
        value = payload.get(key)
        if not isinstance(value, list):
            raise ProviderError("format", f"云模型返回缺少有效字段：{key}")
        items = [str(item).strip() for item in value if str(item).strip()]
        if key.endswith("_versions"):
            return items
        return items

    def _optional_str_list(self, payload: dict[str, Any], key: str) -> list[str]:
        value = payload.get(key, [])
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]


def create_provider(config: AppConfig, prompts: PromptRepository) -> ProviderRuntime:
    configured_provider = (config.provider_name or "openai_compatible").strip().lower()
    if configured_provider == "heuristic":
        return ProviderRuntime(
            provider=HeuristicProvider(),
            configured_provider=configured_provider,
            active_provider="heuristic",
            runtime_mode="fallback",
            used_fallback=False,
            startup_message="Provider: heuristic (explicitly selected local fallback)",
        )

    resolved_provider = _normalize_provider_name(configured_provider)
    if not _has_remote_config(config):
        fallback_reason = "missing BASE_URL/API_KEY/MODEL"
        return ProviderRuntime(
            provider=HeuristicProvider(),
            configured_provider=configured_provider,
            active_provider="heuristic",
            runtime_mode="fallback",
            used_fallback=True,
            startup_message=f"Provider: {resolved_provider} requested, but {fallback_reason}; falling back to heuristic",
        )

    prompt_bundle = {
        "reader": prompts.load("reader"),
        "editor": prompts.load("editor"),
        "memory_updater": prompts.load("memory_updater"),
        "chat": prompts.load("chat"),
        "foreshadowing_check": prompts.load("foreshadowing_check"),
        "pacing_analysis": prompts.load("pacing_analysis"),
        "agent_planner": prompts.load("agent_planner"),
        "agent_executor": prompts.load("agent_executor"),
        "agent_reflector": prompts.load("agent_reflector"),
    }
    provider = OpenAICompatibleProvider(
        base_url=config.llm_base_url or "",
        api_key=config.llm_api_key or "",
        model=config.llm_model or "",
        prompts=prompt_bundle,
        provider_name=resolved_provider,
        wire_api=config.llm_wire_api,
        reasoning_effort=config.llm_reasoning_effort,
        responses_stream=config.llm_responses_stream,
    )
    base_url_hint = _mask_base_url(config.llm_base_url or "")
    model_hint = config.llm_model or "<unset>"
    return ProviderRuntime(
        provider=provider,
        configured_provider=configured_provider,
        active_provider=resolved_provider,
        runtime_mode="remote",
        used_fallback=False,
        startup_message=(f"Provider: {resolved_provider} (remote OpenAI-compatible) | base_url={base_url_hint}"
                         f" | model={model_hint} | wire_api={config.llm_wire_api} | stream={str(provider.responses_stream).lower()}"),
    )


def _normalize_provider_name(name: str) -> str:
    aliases = {
        "mimo": "mimo",
        "openai_compatible": "openai_compatible",
        "openai-compatible": "openai_compatible",
        "openai": "openai",
        "gpt": "openai",
        "deepseek": "deepseek",
        "liangrekui": "liangrekui",
    }
    return aliases.get(name, "openai_compatible")


def _has_remote_config(config: AppConfig) -> bool:
    return bool(config.llm_base_url and config.llm_api_key and config.llm_model)


def _mask_base_url(base_url: str) -> str:
    try:
        parts = urlsplit(base_url)
        if parts.scheme in {"https", "http"} and parts.hostname:
            return f"{parts.scheme}://{parts.hostname}"
    except ValueError:
        pass
    return "<invalid URL>"
