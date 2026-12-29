"""Declarative talk-track & question config (M10 task 1).

Users edit opening/questions/rules on the web console; the same JSON rides on
CallTaskSpec.prompt_config, so changing the talk-track never touches Python.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


CONVERSATION_PRESET_IDS = (
    "colloquial_short",
    "confirm_key_facts",
    "role_boundary",
    "no_filler_stack",
)
ConversationPresetId = Literal[
    "colloquial_short",
    "confirm_key_facts",
    "role_boundary",
    "no_filler_stack",
]
DEFAULT_CONVERSATION_PRESETS: tuple[ConversationPresetId, ...] = (
    "colloquial_short",
    "confirm_key_facts",
    "role_boundary",
)


# 准则的 on 只有六个取值——全是回合控制不用听懂话就知道的状态（brain-led spec D2）。
GUIDELINE_ON_VALUES = (
    "always",       # 始终带
    "opening",      # 开场还没说
    "interrupted",  # 上一句被打断
    "silent",       # 刚才双方静默
    "thinking",     # 对方很久没出声
    "time_low",     # 快到时限
)


class Guideline(BaseModel):
    """一条准则：遇到什么（when）→ 怎么做（do）的大白话（brain-led spec D2）。

    `on` 决定这一轮带不带；`from` 是可追溯的来源备注（提示词规则 N / 风格规则
    / 情境规则 / D2 新写），给提出人过目准则表时用，不渲染给主脑。
    """

    id: str = Field(..., min_length=1)
    on: Literal["always", "opening", "interrupted", "silent", "thinking", "time_low"] = "always"
    when: str = ""
    do: str = Field(..., min_length=1)
    from_: str = Field(default="", alias="from")

    model_config = {"populate_by_name": True}


class PromptPreferences(BaseModel):
    """几个可调的度（brain-led spec D3）；渲染成一两句大白话进「整通不变」块。"""

    small_talk: Literal["touch_only"] = "touch_only"
    follow_up_limit: int = Field(default=1, ge=0, le=3)
    when_conflict: Literal["natural_first"] = "natural_first"
    identity: Literal["only_when_asked"] = "only_when_asked"


# 上下文收敛（context-facts-not-scripts K2）：准则里不许写「会说出口的整句」——
# 引号内 ≥8 字的句子按台词处理，档案加载 / 控制台保存 / 动态编译一律报错。
_VERBATIM_LINE_RE = re.compile(r"[「\u201c][^」\u201d]{8,}[」\u201d]")


class PromptConfig(BaseModel):
    """Declarative per-call prompt overrides (M10 + brain-led 第 1 步).

    - decision_mode="llm_driven" (default for real calls): Python hands the LLM a
      3-line missing-items note and the LLM decides how/when to ask and hang up;
    - decision_mode="strict_selector": the legacy Tier 0-4 directive rendering;
    - guidelines / preferences：准则与偏好放档案（REQ-15），总开关打开后由
      提示词渲染与回合控制读取；knowledge_base 声明了才挂检索工具与使用说明（N7）。
    """

    opening_template: str = Field(
        default="",
        description="Opening line template; supports {supplier_name} / {buyer_identity}",
    )
    decision_mode: Literal["llm_driven", "strict_selector"] = "llm_driven"
    inherit_base_guidelines: bool = Field(
        default=False,
        description="声明 True 时加载阶段自动合并 _base_phone_guidelines.json 通用电话准则",
    )
    guidelines: list[Guideline] = Field(default_factory=list)
    preferences: PromptPreferences = Field(default_factory=PromptPreferences)
    conversation_presets: list[ConversationPresetId] = Field(
        default_factory=lambda: list(DEFAULT_CONVERSATION_PRESETS),
        description="Modular spoken-conversation presets rendered into the static prompt",
    )
    skill_overrides: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Per-profile SkillEngine parameter overrides (e.g. opening/barge_in thresholds)",
    )
    knowledge_base: bool = Field(
        default=False,
        description="声明了才给主脑挂知识库检索工具与使用说明；留空/False 即不带（N7）",
    )
    tts_voice: str = Field(
        default="",
        description="可选 MiniMax 克隆/自定义音色 voice_id；留空走系统默认音色",
    )
    custom_system_prompt: str = Field(
        default="",
        description="用户编辑的静态系统提示词覆盖（<=1200字）；留空按 CallTaskSpec 自动渲染",
    )

    @field_validator("guidelines")
    @classmethod
    def _guidelines_are_rules_not_scripts(cls, value: list[Guideline]) -> list[Guideline]:
        for g in value:
            for field_name, text in (("when", g.when), ("do", g.do)):
                hit = _VERBATIM_LINE_RE.search(text or "")
                if hit:
                    raise ValueError(
                        f"准则 {g.id} 的 {field_name} 里写了整句台词 {hit.group(0)!r}："
                        "只写规则和事实，不写会让主脑照念的句子"
                    )
        return value

    @field_validator("skill_overrides")
    @classmethod
    def _skill_overrides_are_not_scripts(
        cls, value: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        def _walk(node: Any, path: str) -> None:
            if isinstance(node, str):
                hit = _VERBATIM_LINE_RE.search(node)
                if hit:
                    raise ValueError(
                        f"skill_overrides[{path}] 里写了整句台词 {hit.group(0)!r}："
                        "只写参数配置，不写会让主脑照念的句子"
                    )
            elif isinstance(node, dict):
                for k, v in node.items():
                    _walk(v, f"{path}.{k}" if path else str(k))
            elif isinstance(node, (list, tuple, set)):
                for idx, item in enumerate(node):
                    _walk(item, f"{path}[{idx}]")

        _walk(value, "")
        return value

    def guidelines_for(self, on: str) -> list[Guideline]:
        """某一轮该带的准则：always 全带，状态类按当轮状态带。"""
        return [g for g in self.guidelines if g.on == on]
