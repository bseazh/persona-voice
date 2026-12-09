"""services/ledger：记账脑（Phase 7，FR-017 搬目录）。

- ``phone_agent``：听与提取（asr_hotwords/event_extractor）、护栏（guardrails）、
  记账脑编排（session_core）、快筛（quick_screen）；
- ``goal_manager``：目标账本（ledger/reducer/selector/snapshot/completion）。

由 services/inquiry/phone_agent/ 与 services/inquiry/goal_manager/ 原样迁入，
只改包路径，不改行为。
"""
