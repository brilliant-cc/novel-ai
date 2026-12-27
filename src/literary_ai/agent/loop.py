"""Agent 循环：Plan → Execute → Reflect。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from ..models import ProjectContext
from ..provider import OpenAICompatibleProvider
from .tools import MAX_RETRIES, MAX_STEPS, ToolContext, ToolRegistry

AGENT_MAX_STEPS = int(os.getenv("LITERARY_AI_AGENT_MAX_STEPS", "6"))
AGENT_MAX_RETRIES = int(os.getenv("LITERARY_AI_AGENT_MAX_RETRIES", "2"))
# planner 返回的计划步骤数上限：prompt 要求 1-5 步，代码侧再硬性截断，
# 避免模型返回超长计划导致串行请求失控。
AGENT_MAX_PLAN_STEPS = int(os.getenv("LITERARY_AI_AGENT_MAX_PLAN_STEPS", "5"))


@dataclass
class AgentStep:
    goal: str
    suggested_tools: list[str]
    success_criteria: str


@dataclass
class AgentPlan:
    steps: list[AgentStep]
    summary: str

    @classmethod
    def from_dict(cls, data: dict[str, Any], max_steps: int = AGENT_MAX_PLAN_STEPS) -> AgentPlan:
        raw_steps = data.get("steps", [])
        if not isinstance(raw_steps, list):
            raw_steps = []
        steps = [
            AgentStep(
                goal=str(s.get("goal", "")),
                suggested_tools=s.get("suggested_tools", []) if isinstance(s.get("suggested_tools", []), list) else [],
                success_criteria=str(s.get("success_criteria", "")),
            )
            for s in raw_steps
            if isinstance(s, dict)
        ]
        return cls(steps=steps[: max(0, max_steps)], summary=str(data.get("summary", "")))


@dataclass
class AgentReview:
    passed: bool
    issues: list[str]
    retry_hint: str
    final_reply: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AgentReview:
        return cls(
            passed=bool(data.get("passed", False)),
            issues=data.get("issues", []),
            retry_hint=data.get("retry_hint", ""),
            final_reply=data.get("final_reply", ""),
        )


@dataclass
class StepOutput:
    goal: str
    output: str
    tool_trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AgentResult:
    plan: AgentPlan
    outputs: list[StepOutput]
    review: AgentReview
    retries: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_summary": self.plan.summary,
            "steps": [
                {"goal": out.goal, "output": out.output, "tool_trace": out.tool_trace}
                for out in self.outputs
            ],
            "passed": self.review.passed,
            "issues": self.review.issues,
            "final_reply": self.review.final_reply,
            "retries": self.retries,
        }


class AgentLoop:
    def __init__(
        self,
        provider: OpenAICompatibleProvider,
        registry: ToolRegistry,
        tool_ctx: ToolContext,
        prompts: dict[str, str],
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.tool_ctx = tool_ctx
        self.prompts = prompts

    def run(self, user_intent: str, project_ctx: ProjectContext | None = None) -> AgentResult:
        ctx_dict = project_ctx.to_dict() if project_ctx else None

        plan = self._plan(user_intent, ctx_dict)
        outputs = self._execute(plan, ctx_dict)
        review = self._reflect(user_intent, plan, outputs)
        retries = 0

        while not review.passed and retries < AGENT_MAX_RETRIES:
            retries += 1
            plan = self._plan(user_intent, ctx_dict, hint=review.retry_hint)
            outputs = self._execute(plan, ctx_dict)
            review = self._reflect(user_intent, plan, outputs)

        if not review.final_reply.strip():
            review.final_reply = self._fallback_reply(plan, outputs)
        return AgentResult(plan=plan, outputs=outputs, review=review, retries=retries)

    @staticmethod
    def _fallback_reply(plan: AgentPlan, outputs: list[StepOutput]) -> str:
        """reflector 没给 final_reply 时，用各步产出拼一份可读回复，避免存空消息。"""
        parts = [f"【{out.goal}】\n{out.output.strip()}" for out in outputs if out.output.strip()]
        if parts:
            return "\n\n".join(parts)
        if plan.summary.strip():
            return plan.summary.strip()
        return "本轮 Agent 未产出可用结果，请换个说法再试，或改用普通模式。"

    def _plan(self, user_intent: str, ctx_dict: dict[str, Any] | None, hint: str = "") -> AgentPlan:
        payload: dict[str, Any] = {
            "user_intent": user_intent,
            "project_context": ctx_dict,
        }
        if hint:
            payload["retry_hint"] = hint
        result = self.provider._chat_json(self.prompts["agent_planner"], payload)
        return AgentPlan.from_dict(result)

    def _execute(self, plan: AgentPlan, ctx_dict: dict[str, Any] | None) -> list[StepOutput]:
        outputs: list[StepOutput] = []
        tools = self.registry.to_openai_tools()

        for step in plan.steps:
            previous = "\n\n".join(f"【{o.goal}】\n{o.output}" for o in outputs) if outputs else ""
            messages = [
                {
                    "role": "user",
                    "content": json.dumps({
                        "step_goal": step.goal,
                        "project_context": ctx_dict,
                        "previous_outputs": previous,
                    }, ensure_ascii=False),
                }
            ]

            def executor(name: str, args: dict[str, Any]) -> dict[str, Any]:
                return self.registry.execute(name, args, self.tool_ctx)

            reply, trace = self.provider.chat_with_tools(
                system_prompt=self.prompts["agent_executor"],
                messages=messages,
                tools=tools,
                tool_executor=executor,
                max_steps=AGENT_MAX_STEPS,
            )
            outputs.append(StepOutput(goal=step.goal, output=reply, tool_trace=trace))

        return outputs

    def _reflect(self, user_intent: str, plan: AgentPlan, outputs: list[StepOutput]) -> AgentReview:
        payload = {
            "user_intent": user_intent,
            "plan_summary": plan.summary,
            "step_outputs": [{"goal": o.goal, "output": o.output} for o in outputs],
        }
        result = self.provider._chat_json(self.prompts["agent_reflector"], payload)
        return AgentReview.from_dict(result)
