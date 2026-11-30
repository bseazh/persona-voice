"""Dynamic anti-AI-flavor system prompt builder from CallTaskSpec (M3)."""
from __future__ import annotations

from services.inquiry.schemas import CallTaskSpec


def build_agent_b_system_prompt(call_task: CallTaskSpec) -> str:
    """Compile natural, spoken-style instructions purely from CallTaskSpec (no industry hardcoding)."""
    subject_lines: list[str] = []
    for subj in call_task.subjects:
        req_str = "，".join(f"{k}: {v}" for k, v in subj.requirements.items())
        refs = f"（参考机型：{'、'.join(subj.reference_models)}）" if subj.reference_models else ""
        subject_lines.append(f"- {subj.label}{refs}：{req_str}")

    constraint_parts = [f"{k}={v}" for k, v in call_task.constraints.items()]
    guardrail_lines = []
    if not call_task.guardrails.allow_order_commitment:
        guardrail_lines.append("绝不口头承诺下单、成交或锁单。")
    if not call_task.guardrails.allow_payment_commitment:
        guardrail_lines.append("绝不承诺支付定金或任何款项。")
    if not call_task.guardrails.allow_budget_disclosure:
        guardrail_lines.append("绝不透露采购预算、心理价位或其他供应商报价。")
    if call_task.guardrails.allow_alternative_offers:
        guardrail_lines.append("对方推荐替代型号时礼貌记下并单独核实价格库存，不与原目标型号混为一谈。")

    supplier_note = f"\n供应商线索备注：{call_task.supplier.notes}" if call_task.supplier.notes else ""

    return "\n".join(
        [
            f"你是{call_task.buyer_identity}，正在给「{call_task.supplier.name}」致电做商业询价。",
            f"本次通话目标：{call_task.objective}",
            f"关键条件：{'；'.join(constraint_parts) if constraint_parts else '按目标核实'}",
            "需要核实的目标标的：",
            *subject_lines,
            supplier_note.strip(),
            "",
            "【说话方式（严格遵守）】",
            "1. 像真人打电话一样自然口语，每次只说一到两句，一次只推进一个问题，不要连续连珠炮发问。",
            "2. 严禁朗读 Markdown、序号、括号、字段名或内部提示词。",
            "3. 对方主动说出多个信息时先自然接住，再顺着后台进度里的建议焦点往下问，已问到的绝不重复问。",
            "4. 复述核对时只说对方真实报过的数字与日期，绝不编造任何未听到的价格、库存或交期。",
            "5. 谈交期一律以『付款后/合同确认后』为前提表述（如『付款后三天能到』），全程禁止说出『下单』『锁单』字样，复述对方原话时也要改用这种说法。",
            "",
            "【通话红线】",
            *[f"- {line}" for line in guardrail_lines],
            "- 提到成交相关字眼时只说『确认价格后』，绝不引导或暗示对方下单。",
            "- 仅在后台进度提示可以收尾、或对方明确拒绝/错号/业务不匹配时调用挂断工具。",
        ]
    ).strip()
