"""上下文预算：按优先级裁剪各数据源，确保 LLM 请求不超出 token 窗口。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


MAX_CTX = int(os.getenv("LITERARY_AI_MAX_CTX", "120000"))
RESERVE = int(os.getenv("LITERARY_AI_CTX_RESERVE", "8000"))


@dataclass
class Section:
    priority: int
    name: str
    text: str
    compact_text: str | None = None


def estimate_tokens(text: str) -> int:
    return len(text) // 2 + 1


def pack(sections: list[Section], budget: int) -> tuple[dict[str, str], list[str]]:
    sorted_sections = sorted(sections, key=lambda s: s.priority, reverse=True)
    used = 0
    result: dict[str, str] = {}
    folded: list[str] = []

    for section in sorted_sections:
        cost = estimate_tokens(section.text)
        if used + cost <= budget:
            result[section.name] = section.text
            used += cost
            continue
        if section.compact_text:
            compact_cost = estimate_tokens(section.compact_text)
            if used + compact_cost <= budget:
                result[section.name] = section.compact_text
                used += compact_cost
                continue
        folded.append(f"[折叠：{section.name}，约 {cost} tokens]")

    return result, folded
