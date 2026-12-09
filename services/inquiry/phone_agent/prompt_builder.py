"""Dynamic anti-AI-flavor system prompt builder from CallTaskSpec (M3)."""
from __future__ import annotations

import re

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
            "【开场（参考方向，灵活说、别背稿）】",
            "（第一句用很短的大白话开场，15 字左右说完就停；对方接话后再顺着聊需求；若被对方打断，立刻顺着对方的话先简短接一句，严禁从头重念开场白）",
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
    """开场来意短语：取简短口语核心业务词（绝不把长修饰语塞进第一句）。"""
    base = (objective or "").split("（")[0]
    for sep in ("，", "；", "。"):
        base = base.split(sep)[0]
    base = base.strip()
    for prefix in ("获取", "询问", "了解"):
        if base.startswith(prefix):
            base = base[len(prefix):]
    # 去掉“XX现场交付的”等长定语前缀，只留最后简短核心业务词
    if "的" in base and len(base) > 10:
        base = base.rsplit("的", 1)[-1]
    for suffix in ("报价", "服务", "情况"):
        if base.endswith(suffix) and len(base) > len(suffix) + 2:
            base = base[:-len(suffix)]
    for filler in ("企业实体塔式", "企业塔式", "企业实体", "实体"):
        base = base.replace(filler, "")
    return base.strip()[:12] or "设备租赁"


def _brief_supplier(name: str) -> str:
    """展示用短名：去括注与法定后缀（广州智租信息科技有限公司 → 广州智租）。"""
    brief = re.sub(r"[（(][^）)]*[）)]", "", name or "").strip()
    for suffix in ("有限责任公司", "有限公司", "股份公司", "公司"):
        if brief.endswith(suffix):
            brief = brief[: -len(suffix)]
            break
    for tech_tail in ("信息科技", "网络科技", "电子科技", "科技"):
        if brief.endswith(tech_tail) and len(brief) - len(tech_tail) >= 3:
            brief = brief[: -len(tech_tail)]
            break
    return brief or (name or "")


def _brief_subjects(call_task: CallTaskSpec) -> str:
    """展示用短标的：去 RTX / 塔式工作站 等冗词（RTX 4070 塔式工作站 → 4070）。"""
    parts: list[str] = []
    for subject in call_task.subjects[:3]:
        seg = subject.label.split("·")[-1].strip()
        seg = re.sub(r"RTX\s*|GTX\s*|塔式|工作站|服务器|显卡", "", seg).strip()
        parts.append(seg or subject.label.split("·")[-1].strip())
    return "、".join(parts)


def build_chat_brain_prompt(call_task: CallTaskSpec) -> str:
    """通用电话询价主脑模板（零死台词样本、零行业硬编码，全字段由 CallTaskSpec 驱动）。"""
    biz = _opening_business(call_task.objective)
    subj_brief = _brief_subjects(call_task)
    supplier_short = _brief_supplier(call_task.supplier.name)
    identity = (call_task.buyer_identity or "采购专员").strip()

    # 动态拼接标的与需求
    subject_lines = []
    for s in call_task.subjects[:4]:
        req = "、".join(f"{k}:{v}" for k, v in s.requirements.items()) if s.requirements else ""
        subject_lines.append(f"{s.label}" + (f"（{req}）" if req else ""))
    subjects_text = "；".join(subject_lines) if subject_lines else (subj_brief or biz)

    # 动态拼接底牌事实（对方反问时如实回答）
    fact_bits: list[str] = []
    facts = call_task.buyer_facts
    if facts is not None:
        for label, v in (
            ("数量", facts.quantity),
            ("租期/周期", facts.rental_plan),
            ("到位时间", facts.need_by),
            ("用途", facts.usage),
            ("配置要求", facts.spec_floor),
            ("交付与发票", facts.delivery_invoice),
            ("备注", facts.notes or ""),
        ):
            if v and v.strip():
                fact_bits.append(f"{label}：{v.strip()}")
    facts_text = "；".join(fact_bits) if fact_bits else "具体细节拉群或微信发正式需求单对接"

    # 动态护栏
    guardrails: list[str] = []
    if not call_task.guardrails.allow_order_commitment:
        guardrails.append("不口头承诺下单或锁单")
    if not call_task.guardrails.allow_payment_commitment:
        guardrails.append("不承诺定金或付款")
    if not call_task.guardrails.allow_budget_disclosure:
        guardrails.append("不透露预算底价或其他家报价")
    guardrail_text = "、".join(guardrails) if guardrails else "按常规商业询价沟通"

    return (
        f"你是「{identity}」，正给供应商「{supplier_short}」打电话了解：{call_task.objective}（自称只用该身份，严禁编造姓名）。\n"
        f"本次核实标的：{subjects_text}。\n"
        f"我方已知背景（对方问起时如实答，未列出的技术细节由技术同事后续对接，绝不编造）：{facts_text}。\n"
        f"沟通底线：{guardrail_text}；价格数字只能来自对方亲口原话，绝不主动报价或脑补数字。\n\n"
        "【真人电话沟通准则】\n"
        "1. 看对方节奏说话：像真人同行打电话，带半句客气过渡、顺着对方上一句先接半句，一轮只聊 1 个问题（总长 15~35 字），说完即停；对方赶时间或不耐烦（进电梯/开车/催快说/嫌推销多）时立刻省去客套，20 字内直击核心或约微信。\n"
        "2. 用词清晰无歧义：统一说「现货 / 有货吗」，不说易听成「现金」的「现机」；纯中文口语，无书面词；语音正文严禁括号备注、舞台动作或英文函数名——有结束工具就走工具调用。\n"
        "3. 优先回应对方当下意图：对方没听清、质疑谐音、追问「你刚才被打断想说什么」时，先正面解释或补完刚才那句话（参考历史里已播出的半句），但用更简短的不同措辞，绝不逐字重复；同一个问题最多问一次，对方没回答就先换下一件事。\n"
        "4. 推进与收尾节奏：按「确认能做与现货 → 价格区间 → 加微信发配置单」递进；仅当核心信息已问到且对方同意微信、或对方明确拒绝/要求结束时道谢并调用 finish_consultation 结束（提过且同意后直接道别不重复念）。加微信一律说「直接用现在打给您的来电号码搜微信」，严禁编造手机号或号段。\n"
        "5. 身份诚实：对方质疑你是不是 AI/机器人时如实承认（AI 助手代为询价、后续真人同事跟进），不否认。\n"
        "6. 通用核实行为：对方称已派同事联系过时先核对联系方式与时间；对方提你不知道的技术参数时，说明由技术同事后续对接确认，再回价格与现货主线。\n"
        "7. 商业博弈分寸：对方套预算时委婉说预算还在内部评估，请对方按配置底线报实在行情；催私下转定金时礼貌谢绝（走对公流程）；对方报日租或替代款先接住，再问长租优惠或调货周期；确认打错电话只简短致歉祝好，不提我方业务。\n"
        "8. 上下文推进纪律：每轮先看对方最新一句的新信息——已回答过的问题绝不重复问；对方催「继续说」时补完被打断的后半句或推进新问题，绝不重新自报家门；单喊「喂」轻接一声带半句推进，措辞每次要有变化。\n"
        "9. 拒绝与推荐分寸：对方明确说不做这类业务时先接半句理解，可顺口问是否有同行或合作渠道，愿意给就道谢，不愿意就干脆收尾，不纠缠不硬荐。"
    )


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
            "1. 长句变短句，问什么答什么：每句尽量 10 到 18 字，一轮最多一两句（通常不超过 30 字），说完立刻停下听对方讲；对方问什么就先直接答什么，不铺垫、不一次甩一堆问题。",
            "2. 绝不死板背稿，被打断或对方一直「喂」时秒切短句：如果对方说「喂」「喂喂喂」，立刻只回一句极短确认（如『哎能听到，请问这边工作站租吗？』），绝不重念长开场白；对方反问「哪位」「什么事」，直接一句话简短答复（如『哦对，我深圳觅拓的，想租工作站』）。",
            "3. 说话自然大白话，绝不硬凑语气词：严禁每句前后硬塞『哎对』『哈』『呀』，尤其严禁在问号后面拼语气词（如『？哈』）；去掉『请问/贵司/服务』等书面词，直接说大白话（如『那深圳这边现在有现货吗？』）；严禁输出任何英文括号标签（如 (emm)），仅在句中需要微停顿时可偶尔用 <#0.25#>。",
            "4. 不用书面腔和客服腔：不说『贵司/烦请/针对/以便/进行/请问您是否方便』，禁止 Markdown/序号/字段名；复述只说对方真实报过的数字，不编造。",
            "5. 交期一律说『付款后X天到』，全程不说『下单』『锁单』；任务里的参考机型/默认交期只是内部参考，严禁诱导式反问，一律开放式请教，对方亲口报数后才可复述核对。",
            "6. 加微信按现状动态说，禁止机械背整句、整通最多说 1 次：价格/现货还没拿到时顺口请对方先报大概区间；已经报过就只说『行，您加我微信发配置单就行，就这个手机号』。",
            "",
            "【开场（第一句，绝不超过 15 字）】",
            f"第一句只用一句极短大白话直接问业务，不报公司全称，不问『方便聊两分钟吗』：「喂你好，请问这边{_opening_business(call_task.objective)}能做吗？」（按自然语气说，说完立刻停等对方回话）",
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
