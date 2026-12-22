"""Unified chat-brain phone-inquiry system prompt from CallTaskSpec.

阶段 6.5：旧版单脑问卷提示词 `build_agent_b_system_prompt`（含其 M10
PromptConfig 渲染分支与 quick_screen 块）已删除——线上两脑分离（FR-016），
系统提示词只有 `build_chat_brain_prompt` 一份。

brain-led 第 1 步（1.3）：VOICE_BRAIN_LED 打开时，提示词里写死的 9 条规则
换成档案渲染的偏好段 + 始终准则（格式契约钉在 test_dialogue_profile.py）；
开关关着时输出与今天逐字相同（A13）。
"""
from __future__ import annotations

import re

from services.task.schemas import CallTaskSpec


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


def render_opening_template(call_task) -> str:
    """档案开场模板 → 开场白。真机（agent.py）与文字侧（call_loop）共用这一份。

    支持 {supplier_name} / {supplier_short} / {buyer_identity}；没有模板的任务沿用
    文字演练的兜底句（真机没有模板不拨号，见 agent.py）。
    """
    config = getattr(call_task, "prompt_config", None)
    template = (getattr(config, "opening_template", "") or "").strip() if config else ""
    if template:
        return (
            template
            .replace("{supplier_name}", call_task.supplier.name)
            .replace("{supplier_short}", _brief_supplier(call_task.supplier.name))
            .replace("{buyer_identity}", (call_task.buyer_identity or "").strip())
        )
    return (
        f"您好，我是{call_task.buyer_identity}。"
        f"想了解一下你们关于{call_task.objective[:42]}的情况，现在方便沟通吗？"
    )


def _brief_subjects(call_task: CallTaskSpec) -> str:
    """展示用短标的：去 RTX / 塔式工作站 等冗词（RTX 4070 塔式工作站 → 4070）。"""
    parts: list[str] = []
    for subject in call_task.subjects[:3]:
        seg = subject.label.split("·")[-1].strip()
        seg = re.sub(r"RTX\s*|GTX\s*|塔式|工作站|服务器|显卡", "", seg).strip()
        parts.append(seg or subject.label.split("·")[-1].strip())
    return "、".join(parts)


def render_preferences_text(preferences) -> str:
    """偏好渲染成一段大白话（格式契约：test_dialogue_profile.render_preferences）。"""
    return (
        "偏好：闲聊点到为止，先接一句再说事；"
        f"同一问题最多追问 {preferences.follow_up_limit} 次；"
        "自然和问全冲突时自然优先；不主动说是哪家，问了如实答"
    )


def render_always_guidelines_text(config) -> str:
    """始终/情境准则渲染（格式契约：test_dialogue_profile.render_always_guidelines）。"""
    return "\n".join(f"- {g.when}→{g.do}" for g in config.guidelines_for("always"))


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
            ("联系人姓氏", f"姓{facts.caller_surname.strip()}" if getattr(facts, "caller_surname", "").strip() else ""),
            ("来电原因", getattr(facts, "call_reason", "")),
            ("数量", facts.quantity),
            ("租期/周期", facts.rental_plan),
            ("到位时间", facts.need_by),
            ("用途", facts.usage),
            ("配置要求", facts.spec_floor),
            ("交付与发票", facts.delivery_invoice),
            ("加微信备注", getattr(facts, "wechat_remark", "")),
            ("发资料时效", getattr(facts, "followup_eta", "")),
            ("备注", facts.notes or ""),
        ):
            if v and v.strip():
                fact_bits.append(f"{label}：{v.strip()}")
        has_persona_wechat = bool(
            getattr(facts, "caller_surname", "").strip()
            or getattr(facts, "wechat_remark", "").strip()
            or getattr(facts, "followup_eta", "").strip()
        )
        if has_persona_wechat and getattr(facts, "wechat_mode", "ask_callee_for_colleague") == "ask_callee_for_colleague":
            fact_bits.append("加微信方式：主叫号不能登微信，请核对对方微信号/手机号，由同事用工作微信添加")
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

    # brain-led（1.3）：开关打开时写死的 9 条规则不再出现——档案声明了准则就
    # 渲染档案的（偏好段 + 始终准则）；没声明的按 A14 只带内容、偏好、红线，
    # 绝不在代码里另藏一套默认准则。
    from services.conversation.rules import brain_led_enabled

    head = (
        f"你是「{identity}」，正给供应商「{supplier_short}」打电话了解：{call_task.objective}（自称只用该身份，严禁编造姓名）。\n"
        f"本次核实标的：{subjects_text}。\n"
        f"我方已知背景（对方问起时如实答，未列出的技术细节由技术同事后续对接，绝不编造）：{facts_text}。\n"
        f"沟通底线：{guardrail_text}；价格数字只能来自对方亲口原话，绝不主动报价或脑补数字。\n"
    )
    if brain_led_enabled():
        config = call_task.prompt_config
        if config is not None and config.guidelines and config.guidelines_for("always"):
            return (
                head
                + f"\n{render_preferences_text(config.preferences)}\n\n"
                "【通话准则】\n"
                + render_always_guidelines_text(config)
            )
        from services.task.schemas.prompt_config import PromptPreferences

        prefs_obj = config.preferences if config is not None else PromptPreferences()
        return head + "\n" + render_preferences_text(prefs_obj)

    return (
        f"你是「{identity}」，正给供应商「{supplier_short}」打电话了解：{call_task.objective}（自称只用该身份，严禁编造姓名）。\n"
        f"本次核实标的：{subjects_text}。\n"
        f"我方已知背景（对方问起时如实答，未列出的技术细节由技术同事后续对接，绝不编造）：{facts_text}。\n"
        f"沟通底线：{guardrail_text}；价格数字只能来自对方亲口原话，绝不主动报价或脑补数字。\n"
        "\n【真人电话沟通准则】\n"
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


