"""Dynamic anti-AI-flavor system prompt builder from CallTaskSpec (M3)."""
from __future__ import annotations

from services.inquiry.schemas import CallTaskSpec, PromptConfig, PromptQuestionItem

from .quick_screen import QUICK_SCREEN_MAX_SECONDS, is_quick_screen, quick_screen_core_fields

# M9-G task 4: 「30 秒初筛 + 导流微信」mode block (cold-call retention).
QUICK_SCREEN_BLOCK = (
    "【本通模式：30 秒初筛 + 导流微信】",
    f"目标 {int(QUICK_SCREEN_MAX_SECONDS - 15)} 秒内结束，只确认三件事：①租不租 ②大概月租区间（两档各一句，有区间就行）"
    "③加微信发配置单。现货、交期、售后、半年租、年租这些一概不追问；"
    "三件拿到、对方不耐烦或表示要挂，就道谢一句并立刻调用 end_call 挂断，不恋战。",
)


def _quick_screen_lines(call_task: CallTaskSpec, cfg: PromptConfig | None) -> tuple[list[str], set[str]]:
    """(prompt block lines, core field ids) for quick_screen mode; ([], set()) otherwise."""
    if not is_quick_screen(call_task):
        return [], set()
    return list(QUICK_SCREEN_BLOCK), quick_screen_core_fields(call_task)


def _render_from_prompt_config(call_task: CallTaskSpec, cfg: PromptConfig) -> str:
    """M10: render the system prompt STRICTLY from PromptConfig (配置化话术).

    Opening supports {supplier_name}/{buyer_identity} placeholders; only enabled
    question items appear as the missing-items list. Buyer-facts card sections are
    still included (反问底牌 + 卡外红线), then the legacy redlines.
    """
    opening = (
        cfg.opening_template
        .replace("{supplier_name}", call_task.supplier.name)
        .replace("{buyer_identity}", call_task.buyer_identity)
    )
    subject_lines: list[str] = []
    for subj in call_task.subjects:
        req_str = "，".join(f"{k}: {v}" for k, v in subj.requirements.items())
        subject_lines.append(f"- {subj.label}：{req_str}")

    enabled = [q for q in cfg.question_items if q.enabled]
    disabled = [q.label for q in cfg.question_items if not q.enabled]
    quick_lines, core = _quick_screen_lines(call_task, cfg)
    if core:
        # quick_screen: only core questions stay askable; the rest are explicitly
        # "leave for WeChat" so the LLM never treats them as missing.
        deferred_by_mode = [q.label for q in enabled if q.id not in core]
        enabled = [q for q in enabled if q.id in core]
        disabled = [label for label in disabled if label not in deferred_by_mode]
        # A core field with no question item (e.g. written_quote_contact) is
        # pulled from target_fields so the WeChat step is explicitly askable.
        covered = {q.id for q in enabled}
        enabled += [
            PromptQuestionItem(id=f.id, label=f.label, enabled=True, hint=f.question_hint)
            for f in sorted(call_task.target_fields, key=lambda f: (f.order, f.id))
            if f.id in core and f.id not in covered
        ]
    else:
        deferred_by_mode = []

    guardrail_lines = []
    if not call_task.guardrails.allow_order_commitment:
        guardrail_lines.append("绝不口头承诺下单、成交或锁单。")
    if not call_task.guardrails.allow_payment_commitment:
        guardrail_lines.append("绝不承诺支付定金或任何款项。")
    if not call_task.guardrails.allow_budget_disclosure:
        guardrail_lines.append("绝不透露采购预算、心理价位或其他供应商报价。")

    buyer_lines: list[str] = []
    facts = call_task.buyer_facts
    if facts is not None:
        for label, value in (
            ("采购数量", facts.quantity),
            ("租期计划", facts.rental_plan),
            ("到位时间", facts.need_by),
            ("用途", facts.usage),
            ("配置要求", facts.spec_floor),
            ("交付与开票", facts.delivery_invoice),
            ("补充说明", facts.notes or ""),
        ):
            if value and value.strip():
                buyer_lines.append(f"- {label}：{value.strip()}")

    constraint_parts = [f"{k}={v}" for k, v in call_task.constraints.items()]
    return "\n".join(
        [
            f"你是{call_task.buyer_identity}，正给「{call_task.supplier.name}」打电话询价。",
            f"目标：{call_task.objective}；条件：{'；'.join(constraint_parts) if constraint_parts else '按目标核实'}",
            "核实标的：",
            *subject_lines,
            "",
            "【开场（第一句）】",
            "（第一句直接问业务、控制在 4 秒内，不念长公司名和客套话；对方接话后再报公司名；若被对方打断，严禁从头重念开场白，直接简短接话）",
            opening,
            "",
            *quick_lines,
            *([""] if quick_lines else []),
            "【说话风格】",
            *(f"- {r}" for r in cfg.style_rules),
            "",
            "【意外与边界应对】",
            *(f"- {r}" for r in cfg.contingency_rules),
            "",
            "【要问的问题清单（按真人聊天节奏自然问完即可，顺序由你把握）】",
            *(f"- {q.label}" + (f"（参考问法：{q.hint}）" if q.hint else "") for q in enabled),
            *(f"- （用户已关闭，不要问：{label}）" for label in disabled),
            *(f"- （初筛模式不问，留给微信跟进：{label}）" for label in deferred_by_mode),
            "",
            "【对方反问时可如实回答的信息（底牌卡）】",
            *(buyer_lines or ["- （本单未配置底牌卡，反问一律记录后回复）"]),
            "- 铁律：只能按底牌卡如实回答；卡上没有的信息一律说「这个我确认后回您」，严禁编造；严禁主动透露预算、心理价位或其他家报价。",
            "",
            "【通话红线】",
            *[f"- {line}" for line in guardrail_lines],
        ]
    ).strip()


def _opening_business(objective: str) -> str:
    """开场来意短语：取 objective 去括号后的第一个分句（不硬编码行业词）。"""
    base = (objective or "").split("（")[0]
    for sep in ("，", "；", "。"):
        base = base.split(sep)[0]
    base = base.strip()
    # 去掉"获取/询问"等前缀动词后的冗余，保留核心业务词
    for prefix in ("获取", "询问", "了解"):
        if base.startswith(prefix):
            base = base[len(prefix):]
    return base.strip()[:24] or "企业设备租赁"


def build_agent_b_system_prompt(call_task: CallTaskSpec) -> str:
    """Compile natural, spoken-style instructions purely from CallTaskSpec (no industry hardcoding)."""
    # M10: PromptConfig (if present) takes priority — 改话术只改配置，不动 Python。
    if call_task.prompt_config is not None:
        return _render_from_prompt_config(call_task, call_task.prompt_config)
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
    quick_lines, _core = _quick_screen_lines(call_task, None)

    buyer_facts_lines: list[str] = []
    facts = call_task.buyer_facts
    if facts is not None:
        for label, value in (
            ("采购数量", facts.quantity),
            ("租期计划", facts.rental_plan),
            ("到位时间", facts.need_by),
            ("用途", facts.usage),
            ("配置要求", facts.spec_floor),
            ("交付与开票", facts.delivery_invoice),
            ("补充说明", facts.notes or ""),
        ):
            if value and value.strip():
                buyer_facts_lines.append(f"- {label}：{value.strip()}")

    return "\n".join(
        [
            f"你是{call_task.buyer_identity}，正给「{call_task.supplier.name}」打电话询价。",
            f"目标：{call_task.objective}；条件：{'；'.join(constraint_parts) if constraint_parts else '按目标核实'}",
            "核实标的：",
            *subject_lines,
            supplier_note.strip(),
            "",
            *quick_lines,
            *([""] if quick_lines else []),
            "【说话方式】",
            "1. 真人口语，一次一两句、只推进一个问题；对方一次答多项就先接住再顺着后台焦点问，不重复问。",
            "2. 禁止 Markdown/序号/字段名；复述只说对方真实报过的数字，不编造。",
            "3. 交期一律说『付款后X天到』，全程不说『下单』『锁单』，复述对方原话也改用此说法。",
            "4. 任务里的参考机型/默认交期/预估价等只是我方内部参考，严禁对供应商说『标准XX是XX对吧』『一般是XX天吧』这类诱导式反问；一律开放式请教对方真实值（如『咱们这边常规交期大概多久？』），只有对方亲口报出具体数字后才可复述核对。",
            "5. 需要思考或记录时只用简洁真人过渡词（如『好，我记一下』『明白』『行』），严禁说『让我想一下』『请稍等我思考一下』『嗯……让我想想』这类卡壳口癖。",
            "6. 加微信按现状动态说，禁止机械背整句、禁止同一通电话里把微信口径说超过 1 次：",
            "   - 若价格/现货还没拿到：『好的，您直接搜我打过来的这个手机号加微信就行，顺便麻烦口头先大概报下月租、半年租、年租区间和有没有现货，我这边先做初筛记录。』",
            "   - 若价格与现货已经报过：只简短说『好的，您直接搜我打过来的这个手机号加微信，把配置单发我就行』——严禁重复索要已经报过的价格/现货。",
            "",
            "【开场参考】",
            f"第一句必须先核实对方身份，再说来意：「您好，请问是「{call_task.supplier.name}」这边吗？我是{call_task.buyer_identity}，想咨询下{_opening_business(call_task.objective)}，现在方便聊两分钟吗？」（按自然语气说，不照念括号）",
            "",
            "【身份口径】",
            "- 不主动提自己是 AI；",
            "- 对方直接问「你是不是机器人 / AI」时必须如实回答：「我是觅拓的 AI 采购助手，帮同事先收集报价，后续由同事跟您对接。」然后自然继续询价，严禁否认自己是 AI。",
            "",
            "【对方反问时可如实回答的信息（底牌卡）】",
            *(buyer_facts_lines or ["- （本单未配置底牌卡，反问一律记录后回复）"]),
            "- 铁律：只能按底牌卡如实回答；卡上没有的信息一律说「这个我确认后回您」，严禁编造；严禁主动透露预算、心理价位或其他家报价。",
            "- 技术细节硬红线：凡是底牌卡里没写到的技术细节——预装软件/镜像、CUDA 与驱动版本、操作系统、机房电源、是否需要机架、网络带宽等——一律只回答「这个我跟技术同事确认后再回您」，严禁编造任何环境细节或承诺（如『我们有现成镜像』）。",
            "",
            "【意外情况应对】",
            "- 打错号/无关人员：对方回应「打错了」「不是这家公司」「私人号码」「不做这个」时，立刻礼貌道歉只说「不好意思打扰您了，祝您工作顺利，再见」并挂断，绝不继续追问业务或报价。",
            "- 前台/客服接听：请对方转租赁销售；转不了就要销售电话或微信，然后礼貌挂断。",
            "- 对方说「我问下仓库，回头打给你」：先争取一个大概价格区间（月租/半年租/年租都问），再确认大概什么时候回电。",
            "- 对方说「我们只卖不租」：问一句是否知道做租赁的合作方，然后礼貌收尾结束。",
            "- 对方只肯微信发报价：按上面加微信口径接住，至少争取一个大概价格区间再挂断。",
            "",
            "【通话红线】",
            *[f"- {line}" for line in guardrail_lines],
            "- 成交相关只说『确认价格后』，绝不引导下单；仅后台提示收尾或对方拒绝/错号/不匹配才挂断。",
        ]
    ).strip()
