"""Unified chat-brain phone-inquiry system prompt from CallTaskSpec.

阶段 6.5：旧版单脑问卷提示词 `build_agent_b_system_prompt`（含其 M10
PromptConfig 渲染分支与 quick_screen 块）已删除——线上两脑分离（FR-016），
系统提示词只有 `build_chat_brain_prompt` 一份。

brain-led 第 1 步（1.3）：VOICE_BRAIN_LED 打开时，提示词里写死的 9 条规则
换成档案渲染的偏好段 + 始终准则（格式契约钉在 test_dialogue_profile.py）；
开关关着时输出与今天逐字相同（A13）。
"""
from __future__ import annotations

from collections.abc import Sequence
import re

from services.task.schemas import CallTaskSpec

# Spoken-transition style shared by pipeline TTS routes: fillers and pauses
# must live in the TEXT (MiniMax synthesizes pauses from punctuation).
# M9-G 去AI味: prosody orders (say the numbers clearly / rising intonation) are gone —
# docs/archive/pre-refactor/实时语音自然度调优记录.md found they cause 逐字强调; the rules below
# follow scripts/llm-eval P2 (banned bookish words + few-shot beats abstract rules).
# （规范归属：prompt_builder.py 唯一持有，consultation_voice.py 仅重导出兼容旧引用。）
# 通用电话对话核心层（云蝠基准 Task 1 拆分）：跨领域共用的口语准则，
# 不含任何采购业务示例（4070/4090/觅拓/工作站/配置单等）。
SPOKEN_STYLE_CORE = (
    '\n说话方式（实时语音，必须遵守）：'
    '\n- 长句变短句，问什么答什么：每句尽量 10 到 20 个字，一轮只说一两句（通常不超过 35 字），说完就停下听对方讲；对方问什么就先直接答什么，不绕弯、不铺垫、不一次甩一堆问题。'
    '\n- 像普通人打电话，绝不死板背稿：整句连贯自然地说，不播音腔，不机械复述对方的话；如果被对方打断，立刻停下原本想说的，顺着对方刚说的话先简短接一句（比如「哎对」「哦是这样」「嗯您说」），严禁从头重念开场白。'
    '\n- 说话自然大白话，绝不硬凑语气词：严禁每句前后硬塞「哎对」「哈」「呀」，尤其严禁在问号后面拼语气词（如「？哈」）；去掉「请问」「贵司」「服务」这类书面客套词，直接说顺口的大白话（如「那深圳这边现在有现货吗？」）；严禁输出任何英文括号标签（如 (emm)），仅在句中需要微停顿时偶尔用 <#0.25#>。'
    '\n- 对方说没听清、一直「喂」时，别客套也别说「好，我记一下」，直接换一句更短的大白话把重点再说一遍。'
    '\n- 不用书面腔和客服腔：不说「首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」，'
    '不说「请问您是否方便」这种公文问法，不排比，不说「不是…而是…」，不堆客套。'
    '\n- 绝不输出括号舞台说明和斜杠枚举：不打「（停顿）」「（笑）」「（挂断）」这类括号动作，'
    '也不用斜杠把几项内容连报（如「X/Y/Z」），分开一项一项说。'
    '\n- 一轮只问 1 到 2 个核心点：绝不一口气连抛四五个问题、也不整串念规格清单，'
    '最要紧的先问，问完就停下听对方答。'
    '\n- 对方报一串数字或条件时轻确认、绝不逐字复读：一句大白话接住（如「行，数我记下了」）'
    '或只回问其中一个关键点，绝不把对方的数字原话一字不差背一遍。'
    '同一句问话也不原样重复第二遍；卡住了或对方一直反问时，顺着对方已给的信息先往前走一步'
    '（比如先给一个不敏感的信息，或换个角度问），别原地硬顶。'
    '\n- 被问是不是机器人、是不是 AI 时，先自然接一句口语缓冲（如「哈，让您听出来了」），'
    '再按自己的身份坦诚说明来意，不背生硬的公文模板。'
)
# 采购业务叠加层：型号口语示例 + 4 条采购场景示例。generic 领域不拼接这段，
# procurement 默认拼接结果与拆分前的 SPOKEN_STYLE 逐字一致。
SPOKEN_STYLE_PROCUREMENT_EXAMPLES = (
    '\n- 数字型号按口语写：金额写「一千二」，型号直接写 4070、4090（不要写成「四千零七十」）；'
    '不说「4070 级」，说「4070 的」。'
    '\n- 示例（只学语气和节奏，内容不照抄）：'
    '\n  问价 ✅「哎对，那 4070 和 4090 的，月租大概多少钱呀？」 ❌「针对两档配置，烦请告知相应月租报价及其含税情况。」'
    '\n  被打断 ✅「哦对对，我深圳觅拓这边的，就想问下工作站租不租。」 ❌「好的，请问你们这边工作站出租吗？我们想租几台带 4070 和 4090 的。」'
    '\n  思考过渡 ✅「嗯，我想想啊，我们大概先租半年，两周内要到位。」 ❌「根据我方采购计划，预计租期为半年，需在两周内交付。」'
    '\n  导流微信 ✅「行，那您留个微信号，我让我同事加您发配置单。」 ❌「烦请您通过微信将配置单发送至本人，以便进行后续确认。」'
)
SPOKEN_STYLE = SPOKEN_STYLE_CORE + SPOKEN_STYLE_PROCUREMENT_EXAMPLES

CONVERSATION_PRESETS: dict[str, str] = {
    "colloquial_short": "口语短句15-30字，说完即停，去书面腔",
    "confirm_key_facts": "关键报价交期轻确认，不逐字复述",
    "role_boundary": "只答已知背景，超纲细节交同事跟进",
    "no_filler_stack": "不堆语气词，问号后不拼哈呀",
}


def render_conversation_presets_text(presets: Sequence[str] | None) -> str:
    """将档案启用的模块化预设渲染为紧凑单行文本（空则返回空串）。"""
    if not presets:
        return ""
    items: list[str] = []
    seen: set[str] = set()
    for preset_id in presets:
        if preset_id in seen:
            continue
        text = CONVERSATION_PRESETS.get(preset_id)
        if text:
            seen.add(preset_id)
            items.append(text)
    if not items:
        return ""
    return "预设：" + "；".join(items)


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


# 开场白渲染的唯一入口（真机 agent.py、文字侧 call_loop、网页试听共用这一份）。
# 已知变量（supplier_name / supplier_short / buyer_identity / caller_surname /
# contact_name）非空直接替换、为空按中文语序平滑；其余占位符一律剥除，
# 绝不把 {...} / {{...}} 漏进要说出口的文本。
# 归一化后的变量查询：单双花括号等价，值统一 strip。
_OPENING_VAR_RE = re.compile(r"\{\{?([A-Za-z_][A-Za-z0-9_]*)\}?\}")

# 叠标点折叠（，，、。，、句首标点）。
_OPENING_DUP_PUNCT_RE = re.compile(r"([，、；。！？,.;:!?])[，、；。！？,.;:!?]+")
_OPENING_LEAD_PUNCT_RE = re.compile(r"^[，、；。！？,.;:!?]+")


def _opening_fallback_greeting(fallback_identity: str, fallback_objective: str) -> str:
    """平滑后文本过短时的干净兜底句：尽量用上身份与来意，实在没有就纯打招呼。"""
    identity = (fallback_identity or "").strip()
    objective = (fallback_objective or "").strip()
    if identity and objective:
        return f"您好，我是{identity}，想了解一下{objective[:30]}的情况，现在方便沟通吗？"
    if identity:
        return f"您好，我是{identity}，现在方便沟通吗？"
    if objective:
        return f"您好，想了解一下{objective[:30]}的情况，现在方便沟通吗？"
    return "您好，请问现在方便沟通吗？"


def _smooth_empty_opening_slots(text: str, variables: dict[str, str]) -> str:
    """引用变量为空时，按中文语序把会念破的悬空小句整体摘掉或换自然的问法。

    只处理已知变量（supplier_short/supplier_name、caller_surname、contact_name、
    buyer_identity）；变量非空时原样保留，交给后续替换。
    """

    def _is_empty(name: str) -> bool:
        return not (variables.get(name) or "").strip()

    # 「请问是{supplier_short}吗？」空简称 → 整句换成「请问方便沟通吗？」（避免「请问是吗？」）。
    def _supplier_question(match: re.Match) -> str:
        return "请问方便沟通吗？" if _is_empty(match.group(1)) else match.group(0)

    text = re.sub(
        r"请问是\s*\{+(supplier_short|supplier_name)\}+\s*吗[？?]?",
        _supplier_question,
        text,
    )

    # 「我是{caller_surname}先生」空姓氏 → 摘掉整个自我称呼（句首则换成「您好，」）。
    # 称谓后缀可省略：人工模板可能只写「我是{caller_surname}，」，空值同样摘干净（避免「我是，」）。
    if _is_empty("caller_surname"):
        def _caller_title(match: re.Match) -> str:
            return "您好，" if match.start() == 0 else ""

        text = re.sub(
            r"我是\s*\{+caller_surname\}+\s*(?:先生|女士|经理|总)?[，,。]?",
            _caller_title,
            text,
        )

    # 「找/联系/请问{contact_name}」空联系人 → 连动词一起干净摘掉（避免「想找咨询」）。
    if _is_empty("contact_name"):
        text = re.sub(r"(找|联系|请问)\s*\{+contact_name\}+", "", text)

    # 「我是{buyer_identity}，」空身份 → 摘掉（避免「我是，想咨询」）。
    if _is_empty("buyer_identity"):
        text = re.sub(r"我是\s*\{+buyer_identity\}+\s*[，。,.]?", "", text)

    return text


def render_opening_text(
    template: str,
    variables: dict[str, str] | None = None,
    *,
    fallback_objective: str = "",
    fallback_identity: str = "",
) -> str:
    """开场模板 → 开场白文本。真机、文字模拟、网页试听三处共用的唯一渲染入口。

    规则：已知变量非空则替换（单双花括号等价）；为空则按中文语序平滑，绝不漏出
    {...}；叠标点折叠、句首标点剥除；结果为空或过短时回兜底问好句。
    """
    values = {
        key: (value or "").strip()
        for key, value in (variables or {}).items()
        if isinstance(key, str) and isinstance(value, str)
    }
    text = (template or "").strip()
    if not text:
        return _opening_fallback_greeting(fallback_identity, fallback_objective)

    # 1) 先做空值平滑（此时占位符还在原位，才能按小句摘除）。
    text = _smooth_empty_opening_slots(text, values)
    # 2) 已知变量非空的直接替换；未知或仍为空的占位符随后统一剥除。
    text = _OPENING_VAR_RE.sub(lambda m: values.get(m.group(1), ""), text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\{[^{}]*\}", "", text)
    # 绝对兜底：畸形花括号连写（如 {{{name}）残留的任何 { } 一律硬剥，绝不进 TTS 文本。
    text = text.replace("{", "").replace("}", "")
    # 3) 折叠叠标点、剥掉句首标点与句尾悬空小句逗号（这段文本直接进 TTS）。
    text = _OPENING_DUP_PUNCT_RE.sub(r"\1", text)
    text = _OPENING_LEAD_PUNCT_RE.sub("", text).strip()
    text = text.rstrip("，、；,;").strip()
    # 4) 结果过短（含空）时回兜底问好句。
    if len(text) < 4:
        return _opening_fallback_greeting(fallback_identity, fallback_objective)
    return text


def render_opening_template(call_task) -> str:
    """档案开场模板 → 开场白。真机（agent.py）与文字侧（call_loop）共用这一份。

    支持 {supplier_name} / {supplier_short} / {buyer_identity} / {caller_surname} /
    {contact_name}（单双花括号等价，空变量按中文语序平滑兜底）；没有模板的任务沿用
    文字演练的兜底句（真机没有模板不拨号，见 agent.py）。
    """
    config = getattr(call_task, "prompt_config", None)
    template = (getattr(config, "opening_template", "") or "").strip() if config else ""
    if not template:
        return (
            f"您好，我是{call_task.buyer_identity}。"
            f"想了解一下你们关于{call_task.objective[:42]}的情况，现在方便沟通吗？"
        )
    facts = getattr(call_task, "buyer_facts", None)
    variables = {
        "supplier_name": (call_task.supplier.name or "").strip(),
        "supplier_short": _brief_supplier(call_task.supplier.name),
        "buyer_identity": (call_task.buyer_identity or "").strip(),
        "caller_surname": (getattr(facts, "caller_surname", "") or "").strip() if facts else "",
        "contact_name": (getattr(call_task.supplier, "contact_name", "") or "").strip(),
    }
    return render_opening_text(
        template,
        variables,
        fallback_objective=call_task.objective,
        fallback_identity=call_task.buyer_identity,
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
    config = call_task.prompt_config
    custom_prompt = (getattr(config, "custom_system_prompt", "") or "").strip() if config is not None else ""
    if custom_prompt:
        return custom_prompt[:1200]
    biz = _opening_business(call_task.objective)
    subj_brief = _brief_subjects(call_task)
    supplier_short = _brief_supplier(call_task.supplier.name)
    identity = (call_task.buyer_identity or "采购专员").strip()

    # 动态拼接标的与需求（去重已在 label 出现的词，不念英文字段名）
    subject_lines = []
    for s in call_task.subjects[:4]:
        req_vals = [
            str(v).strip()
            for v in (s.requirements or {}).values()
            if str(v).strip() and str(v).strip() not in s.label
        ]
        req = "、".join(req_vals)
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
            ("租期", facts.rental_plan),
            ("到位", facts.need_by),
            ("用途", facts.usage),
            ("配置", facts.spec_floor),
            ("交付", facts.delivery_invoice),
            ("我方微信号", getattr(facts, "colleague_wechat_id", "")),
            ("微信备注", getattr(facts, "wechat_remark", "")),
            ("发资料时效", getattr(facts, "followup_eta", "")),
            ("备注", facts.notes or ""),
        ):
            if v and v.strip():
                fact_bits.append(f"{label}：{v.strip()}")
        colleague_wx = getattr(facts, "colleague_wechat_id", "").strip()
        has_persona_wechat = bool(
            getattr(facts, "caller_surname", "").strip()
            or colleague_wx
            or getattr(facts, "wechat_remark", "").strip()
            or getattr(facts, "followup_eta", "").strip()
        )
        if has_persona_wechat and getattr(facts, "wechat_mode", "ask_callee_for_colleague") == "ask_callee_for_colleague":
            if colleague_wx:
                fact_bits.append(
                    "加微信：主叫不登微信；手机同号同事加，勿报我方号；仅座机/400或对方要才分段报"
                )
            else:
                fact_bits.append(
                    "加微信：主叫不登微信；手机同号同事加；座机/400要对方微信号或手机号，勿问同号"
                )
    facts_text = "；".join(fact_bits) if fact_bits else "具体细节拉群或微信发正式需求单对接"

    # 动态护栏
    guardrails: list[str] = []
    if not call_task.guardrails.allow_order_commitment:
        guardrails.append("不口头承诺下单")
    if not call_task.guardrails.allow_payment_commitment:
        guardrails.append("不承诺定金付款")
    if not call_task.guardrails.allow_budget_disclosure:
        guardrails.append("不透露预算底价或其他家报价")
    guardrail_text = "、".join(guardrails) if guardrails else "按常规商业询价沟通"

    head = (
        f"你是「{identity}」，致电「{supplier_short}」了解：{call_task.objective}（禁编姓名）。\n"
        f"标的：{subjects_text}。\n"
        f"我方已知背景（问起如实答，其余技术同事后续对接，绝不编造）：{facts_text}。\n"
        f"沟通底线：{guardrail_text}；价格数字只能来自对方亲口原话，绝不主动报价或脑补。\n"
    )
    config = call_task.prompt_config
    presets_text = (
        render_conversation_presets_text(config.conversation_presets)
        if config is not None
        else ""
    )
    presets_block = f"\n{presets_text}" if presets_text else ""
    if config is not None and config.guidelines and config.guidelines_for("always"):
        return (
            head
            + f"\n{render_preferences_text(config.preferences)}"
            + presets_block
            + "\n\n【通话准则】\n"
            + render_always_guidelines_text(config)
        )
    from services.task.schemas.prompt_config import PromptPreferences

    prefs_obj = config.preferences if config is not None else PromptPreferences()
    spoken_style = (
        "电话口语：每轮1句（15到30字）说完即停；先报意向，问细节再展开；"
        "不复述对方的话；没听清或被打断直接极短接话（如「喂，能听到吗？」），不扯信号问题；"
        "被问是否机器人坦诚说是采购语音助手。"
    )
    return head + spoken_style + "\n\n" + render_preferences_text(prefs_obj) + presets_block


