"""Minimal Agent A requirement intake & clarification (M4)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from services.inquiry.schemas import InquiryTaskSpec

PROFILES_DIR = Path(__file__).resolve().parents[1] / "profiles"


class ClarificationQuestion(BaseModel):
    field: str
    question: str
    default_value: str


class IntakeResult(BaseModel):
    spec: InquiryTaskSpec
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    captured_constraints: dict[str, object] = Field(default_factory=dict)


def load_profile(profile_id: str) -> InquiryTaskSpec:
    path = PROFILES_DIR / f"{profile_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Unknown inquiry profile: {profile_id}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return InquiryTaskSpec.model_validate(raw)


def parse_requirement(
    user_text: str,
    *,
    profile_id: str = "workstation_rental",
    user_overrides: dict[str, object] | None = None,
) -> IntakeResult:
    """Parse natural-language user request into InquiryTaskSpec + minimal critical clarifications."""
    spec = load_profile(profile_id)
    text = (user_text or "").strip()
    overrides = user_overrides or {}
    captured: dict[str, object] = {}
    questions: list[ClarificationQuestion] = []

    if profile_id == "workstation_rental":
        # 1. Delivery city
        city_match = re.search(r"(深圳|北京|上海|广州|杭州|成都|东莞|苏州|南京|武汉)", text)
        if "delivery_city" in overrides:
            spec.constraints["delivery_city"] = overrides["delivery_city"]
            captured["delivery_city"] = overrides["delivery_city"]
        elif city_match:
            spec.constraints["delivery_city"] = city_match.group(1)
            captured["delivery_city"] = city_match.group(1)
        else:
            questions.append(
                ClarificationQuestion(
                    field="delivery_city",
                    question="设备需要交付到哪个城市现场？",
                    default_value=str(spec.constraints.get("delivery_city", "深圳")),
                )
            )

        # 2. Rental terms
        terms: list[int] = []
        if "半年" in text or "6个月" in text or "六个月" in text:
            terms.append(6)
        if "一年" in text or "12个月" in text or "十二个月" in text:
            terms.append(12)
        if "rental_terms" in overrides:
            spec.constraints["rental_terms"] = overrides["rental_terms"]
            captured["rental_terms"] = overrides["rental_terms"]
        elif terms:
            spec.constraints["rental_terms"] = terms
            captured["rental_terms"] = terms
        else:
            questions.append(
                ClarificationQuestion(
                    field="rental_terms",
                    question="租期是半年、一年都要问，还是只问其中一种？",
                    default_value="半年与一年均获取报价",
                )
            )

        # 3. Stock policy
        if "stock_policy" in overrides:
            spec.constraints["stock_policy"] = overrides["stock_policy"]
            captured["stock_policy"] = overrides["stock_policy"]
        elif any(k in text for k in ("必须现货", "只要现货", "现货优先", "最好有现货")):
            policy = "required" if any(k in text for k in ("必须现货", "只要现货")) else "preferred"
            spec.constraints["stock_policy"] = policy
            captured["stock_policy"] = policy
        else:
            questions.append(
                ClarificationQuestion(
                    field="stock_policy",
                    question="现货是硬性要求，还是优先现货同时也了解调货周期？",
                    default_value="优先现货，也记录调货周期",
                )
            )

        # 4. Internal budget (stored strictly inside InquiryTaskSpec, stripped before Agent B)
        if "internal_budget" in overrides:
            spec.internal_budget = overrides["internal_budget"]  # type: ignore[assignment]

    return IntakeResult(
        spec=spec,
        clarification_questions=questions[:3],
        captured_constraints=captured,
    )
