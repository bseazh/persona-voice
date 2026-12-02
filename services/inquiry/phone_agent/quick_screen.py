"""M9-G task 4: 「30 秒初筛 + 导流微信」light outbound mode (``call_mode="quick_screen"``).

Cold-call retention fix: the first 30 seconds only confirm ① 租不租 ② 大概月租
区间 ③ 加微信发配置单, then hang up. Everything else is skipped in-call and
left for the WeChat follow-up. Pure helpers — profile-agnostic by design:

- ① supplier-level boolean capability field (rental_available / supply_available …)
- ② first REQUIRED currency field in profile order (monthly rent etc.)
- ③ written-quote / contact channel field (written_quote_contact …)
"""
from __future__ import annotations

from services.inquiry.goal_manager.ledger import QUICK_SCREEN_MAX_SECONDS, QUICK_SCREEN_SKIP_NOTE
from services.inquiry.schemas import CallTaskSpec

__all__ = [
    "QUICK_SCREEN_MAX_SECONDS",
    "QUICK_SCREEN_SKIP_NOTE",
    "quick_screen_core_fields",
    "is_quick_screen",
]

_CONTACT_LABEL_HINTS = ("微信", "报价单", "联系方式")
_CONTACT_ID_HINTS = ("contact", "wechat")


def is_quick_screen(call_task: CallTaskSpec) -> bool:
    return getattr(call_task, "call_mode", "full") == "quick_screen"


def quick_screen_core_fields(call_task: CallTaskSpec) -> set[str]:
    """Field ids that stay in scope for a quick-screen call (see module docstring)."""
    from services.inquiry.schemas import FieldPriority, FieldScope

    core: set[str] = set()
    fields = sorted(call_task.target_fields, key=lambda f: (f.order, f.id))
    for field in fields:  # ① 租不租 / 供不供
        if field.scope == FieldScope.SUPPLIER and not field.depends_on and field.value_type == "boolean":
            core.add(field.id)
            break
    for field in fields:  # ② 大概区间
        if field.value_type == "currency" and field.priority == FieldPriority.REQUIRED:
            core.add(field.id)
            break
    for field in fields:  # ③ 导流微信 / 书面报价
        fid = field.id.lower()
        if fid.startswith("written_quote") or any(h in fid for h in _CONTACT_ID_HINTS) or any(
            h in field.label for h in _CONTACT_LABEL_HINTS
        ):
            core.add(field.id)
    return core
