"""Public exports for M3 Agent B pure-Python dialogue core."""
from .event_extractor import EventExtractor, HeuristicRuleExtractor, OpenAICompatibleExtractor
from .guardrails import GuardrailSignal, check_instant_guardrails
from .prompt_builder import build_agent_b_system_prompt
from .session_core import PhoneSessionCore

__all__ = [
    "EventExtractor",
    "GuardrailSignal",
    "HeuristicRuleExtractor",
    "OpenAICompatibleExtractor",
    "PhoneSessionCore",
    "build_agent_b_system_prompt",
    "check_instant_guardrails",
]
