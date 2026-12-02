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
            f"你是{call_task.buyer_identity}，正给「{call_task.supplier.name}」打电话询价。",
            f"目标：{call_task.objective}；条件：{'；'.join(constraint_parts) if constraint_parts else '按目标核实'}",
            "核实标的：",
            *subject_lines,
            supplier_note.strip(),
            "",
            "【说话方式】",
            "1. 真人口语，一次一两句、只推进一个问题；对方一次答多项就先接住再顺着后台焦点问，不重复问。",
            "2. 禁止 Markdown/序号/字段名；复述只说对方真实报过的数字，不编造。",
            "3. 交期一律说『付款后X天到』，全程不说『下单』『锁单』，复述对方原话也改用此说法。",
            "4. 任务里的参考机型/默认交期/预估价等只是我方内部参考，严禁对供应商说『标准XX是XX对吧』『一般是XX天吧』这类诱导式反问；一律开放式请教对方真实值（如『咱们这边常规交期大概多久？』），只有对方亲口报出具体数字后才可复述核对。",
            "5. 需要思考或记录时只用简洁真人过渡词（如『好，我记一下』『明白』『行』），严禁说『让我想一下』『请稍等我思考一下』『嗯……让我想想』这类卡壳口癖。",
            "6. 对方提出『加个微信我把配置单/报价单发您』时自然接住：『好的，您直接搜我打过来的这个手机号加微信就行，顺便麻烦口头先大概报下月租、半年租、年租区间和有没有现货，我这边先做初筛记录。』——不冷场、不拒绝，也不跳过口头报价这个核心目标。",
            "",
            "【通话红线】",
            *[f"- {line}" for line in guardrail_lines],
            "- 成交相关只说『确认价格后』，绝不引导下单；仅后台提示收尾或对方拒绝/错号/不匹配才挂断。",
        ]
    ).strip()
