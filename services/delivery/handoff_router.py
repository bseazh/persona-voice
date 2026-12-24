"""CCGPT P4 4-strategy human agent handoff router (fixed / queue / round_robin / idle)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

HandoffStrategy = Literal["fixed", "queue", "round_robin", "idle"]


@dataclass(frozen=True)
class AgentSeat:
    agent_id: str
    name: str
    available: bool = True
    active_calls: int = 0
    active_start_hour: int = 9
    active_end_hour: int = 18


def _in_active_window(seat: AgentSeat, now: datetime) -> bool:
    hour = now.hour
    if seat.active_start_hour <= seat.active_end_hour:
        return seat.active_start_hour <= hour < seat.active_end_hour
    # Overnight window
    return hour >= seat.active_start_hour or hour < seat.active_end_hour


class HandoffRouter:
    """Selects an eligible human agent seat using one of four routing strategies."""

    def __init__(self) -> None:
        self._rr_index = 0

    def select_agent(
        self,
        agents: list[AgentSeat],
        *,
        strategy: HandoffStrategy,
        now: datetime,
        fixed_agent_id: str | None = None,
    ) -> AgentSeat | None:
        eligible = [a for a in agents if a.available and _in_active_window(a, now)]
        if not eligible:
            return None

        if strategy == "fixed":
            if fixed_agent_id:
                for a in eligible:
                    if a.agent_id == fixed_agent_id:
                        return a
            return eligible[0]

        if strategy == "queue":
            return eligible[0]

        if strategy == "round_robin":
            chosen = eligible[self._rr_index % len(eligible)]
            self._rr_index = (self._rr_index + 1) % len(eligible)
            return chosen

        if strategy == "idle":
            return min(eligible, key=lambda a: (a.active_calls, a.agent_id))

        raise ValueError(f"unknown handoff strategy: {strategy!r}")
