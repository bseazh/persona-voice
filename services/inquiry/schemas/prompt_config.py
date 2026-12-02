"""Declarative talk-track & question config (M10 task 1).

Users edit opening/questions/rules on the web console; the same JSON rides on
CallTaskSpec.prompt_config, so changing the talk-track never touches Python.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PromptQuestionItem(BaseModel):
    """One question the AI may ask; only enabled=True items reach the LLM."""

    id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    enabled: bool = True
    hint: str = ""


class PromptConfig(BaseModel):
    """Declarative per-call prompt overrides (M10).

    - decision_mode="llm_driven" (default for real calls): Python hands the LLM a
      3-line missing-items note and the LLM decides how/when to ask and hang up;
    - decision_mode="strict_selector": the legacy Tier 0-4 directive rendering.
    """

    opening_template: str = Field(
        default="",
        description="Opening line template; supports {supplier_name} / {buyer_identity}",
    )
    style_rules: list[str] = Field(default_factory=list)
    contingency_rules: list[str] = Field(default_factory=list)
    question_items: list[PromptQuestionItem] = Field(default_factory=list)
    decision_mode: Literal["llm_driven", "strict_selector"] = "llm_driven"

    def enabled_question_labels(self) -> list[str]:
        return [q.label for q in self.question_items if q.enabled]

    def is_enabled(self, question_id: str) -> bool:
        for q in self.question_items:
            if q.id == question_id:
                return q.enabled
        return True
