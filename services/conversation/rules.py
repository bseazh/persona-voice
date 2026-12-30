"""回合规则清单 + 声明式 SkillEngine + 回合策略逻辑（Phase 1 公共底座，FR-001/FR-006）。

本模块是真机（consultation_voice.llm_node）、评测场（live_session）与
文字演练（text_sim）三处共享的唯一策略来源：

1. SkillEngine / TurnPolicyEngine / 文本判定函数：声明式事件-动作规则引擎与
   向后兼容的回合状态机；
2. ``RULES``：合并收口后的 9 条回合规则清单（<= 10 条，保留原 R-01..R-20 溯源）；
3. 阈值常量：agent.py / turn_profile.py / filler_audio.py / wait_for_hello.py /
   opening_audio.py / consultation_voice.py 中的规则阈值统一从这里读取。

依赖约束：本模块不得导入 livekit 或任何重依赖——回合决策层必须能脱离
LiveKit 在普通 Python 进程里直接调用（FR-001 验收标准）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Literal

# ─────────────────────────────────────────────────────────────────────────────
# 阈值常量（RULES 清单的机器可读形态；消费方从这里 import，禁止再写死字面量）
# ─────────────────────────────────────────────────────────────────────────────

# R-13 Wait-for-Hello 开场窗口：对方先开口则 AI 不抢话（agent.py HELLO_WINDOW_SECONDS 默认）。
# 2026-12-12 提出人真机反馈「接通后等得久」→ 缩到 0.6s（仍保留「对方先说喂不抢话」的防撞车保护）。
WAIT_FOR_HELLO_WINDOW_S = 0.6
# CCGPT 3.0 P0：预合成开场音频头部静音前导（防运营商接通瞬间吃字/回声）。
OPENING_LEAD_SILENCE_S = 0.8
# R-16 LiveKit 打断门槛：最少 2 词；误打断恢复窗口 1.2s（agent.py 默认）。
INTERRUPTION_MIN_WORDS = 2
FALSE_INTERRUPTION_TIMEOUT_S = 1.2
# CCGPT 3.0 P0：每轮 AI 开口起手保护窗 2.0s + <=2 字纯听讲语气词不触发打断。
BARGE_IN_GUARD_S = 2.0
BACKCHANNEL_MAX_CHARS = 2
# CCGPT 3.0 P0：异步判停 / VAD 推理超时保护阈值（超时降级跳过，不阻塞实时音频流）。
VAD_TIMEOUT_S = 0.25
# R-14 decoupled 模式历史滑动窗口（consultation_voice VOICE_HISTORY_MAX_ITEMS 默认）。
HISTORY_MAX_ITEMS = 20
# R-08 文字垫音窗口：首字超 1.5s 未到则先垫一句（VOICE_TIMEOUT_FILLER_S 默认；高于音频微垫音 1.2s）。
TEXT_FILLER_TIMEOUT_S = 1.5
# R-09 文字垫音整通上限 2 次。
TEXT_FILLER_MAX_PER_CALL = 2
# R-10 垫音资格的对方话长下限：文字垫音 ≥4 字；音频微垫音资格 ≥3 字。
TEXT_FILLER_MIN_USER_CHARS = 4
TURN_FILLER_MIN_CHARS = 3
# R-11 音频微垫音竞态窗口 1.2s（VOICE_AUDIO_FILLER_DELAY_S 默认），整通最多 2 次。
AUDIO_FILLER_DELAY_S = 1.2
AUDIO_FILLER_MAX_PER_CALL = 2
# R-12 音频垫音硬顶 420ms；「长话轮」分类下限 10 字。
AUDIO_FILLER_MAX_MS = 420
AUDIO_FILLER_LONG_MIN_CHARS = 10
# R-17 告别兜底：播完告别后 2.0s 内挂断（force_close_after_farewell 默认）。
FAREWELL_FORCE_CLOSE_S = 2.0
# R-17 告别词表：主脑说出的可听告别（真机 force_close_after_farewell 与文字侧
# 循环 call_loop 共用同一张词表；buyer-talk 2.3 从 consultation_voice 挪入，
# 原处留同名引用）。
FAREWELL_PHRASES = ("感谢您的时间", "后续有进展再联系", "后续有进展我再联系", "再见", "拜拜")
# R-18 第 3 次连喂（转微信）后的挂断延迟 4.5s。
HELLO_HANGUP_FORCE_CLOSE_S = 4.5
# R-19 收尾预留：电话截止前 40s 进入收尾（VoiceController.WRAPUP_MARGIN）。
WRAPUP_MARGIN_S = 40
# R-20 单条文本记录上限 8000 字（journal 事件与生成文本的截断）。
TRANSCRIPT_MAX_CHARS = 8000
# R-06 静音看门狗：VoiceController 每 0.25s 问一次到点没有；两次问「还在吗」都没人应，
# 留 30s 给主脑道别，到点仍没挂由 watch() 的 farewell_timeout 兜底关房。
WATCHDOG_POLL_S = 0.25
WATCHDOG_GIVEUP_CLOSE_S = 30

# R-15 端点化 profile（turn_profile.py 的 PROFILES 迁入；turn_profile 仍负责 env 覆盖）。
ENDPOINTING_PROFILES: dict[str, dict[str, float]] = {
    'baseline': {'vad_silence': 0.45, 'endpoint_min': 0.40, 'endpoint_max': 1.8,
                 'interruption_min': 0.40},
    'local-fast-v1': {'vad_silence': 0.35, 'endpoint_min': 0.30, 'endpoint_max': 1.5,
                      'interruption_min': 0.35},
    'phone-fast-v1': {'vad_silence': 0.30, 'endpoint_min': 0.25, 'endpoint_max': 1.2,
                      'interruption_min': 0.40},
    # Disfluent speakers pause mid-sentence ("呃…"): a 0.3s endpoint read those
    # pauses as turn ends and the reply kept self-interrupting (2026-11-19).
    # R2 复盘改动 4：真机 EOU 底座 0.70~1.02s 偏高，整体压缩一档。
    # R7 复盘：interruption_min 0.40→0.65——真机网关回声泄漏多为 0.3~0.5s 碎片脉冲，
    # 而真人主动插话通常 ≥0.65s。
    'phone-balanced-v1': {'vad_silence': 0.40, 'endpoint_min': 0.30, 'endpoint_max': 1.5,
                          'interruption_min': 0.65},
}

# ─────────────────────────────────────────────────────────────────────────────
# 主脑主导对话总开关
# ─────────────────────────────────────────────────────────────────────────────


def brain_led_enabled() -> bool:
    """主脑主导模式已确立为唯一线上路径（保留兼容签名，外部旧环境变量忽略不报错）。"""
    return True


BRAIN_LED_PROMPT_VERSION = "brain-led-v1"

# ─────────────────────────────────────────────────────────────────────────────
# 规则清单（Phase 3：20 条合并为 10 条；brain-led 第 1 步起 R-04 移除，保持 9 条 <= 10）
# ─────────────────────────────────────────────────────────────────────────────

RULES: list[dict] = [
    {"id": "R-01", "name": "主叫开场前置", "merged_from": ["R-01"],
     "desc": "未完成开场前对方首声「喂」→ 0ms 播 opening_line，不走 LLM，不回「哎在在」",
     "threshold": "opening_delivered=False 时的首个 hello_probe",
     "source": "services/conversation/rules.py TurnPolicyEngine.evaluate_user_turn",
     "test": "tests/inquiry/test_conversation_rules.py::R01"},
    {"id": "R-02", "name": "线路保护（三级连喂阶梯、小助理拦截与分级熔断）", "merged_from": ["R-02", "R-03", "R-04", "R-18"],
     "desc": "【N1 改名 + CCGPT P0】第 1 次纯「喂」固定轻应；第 2 次轻应并提音量 ×1.25（上限 2.0）；第 3 次播微信安全话术后 4.5s 内挂断；"
             "开场及通话中并行识别小助理/语音信箱/空号即秒挂（F_assistant）；强暴躁/投诉威胁 0ms 直挂（E_hostile）；明确打错号致歉即挂（F_wrong_number）；"
             "普通无意向软拒绝注入单轮 Slot 4 注意力而不误杀部分拒绝",
     "threshold": "hello_streak 1 / 2 / ≥3；HELLO_HANGUP_FORCE_CLOSE_S = 4.5s；"
                  "disposition = F_assistant / E_hostile / F_wrong_number",
     "source": "services/conversation/rules.py SkillEngine + TurnPolicyEngine",
     "test": "tests/inquiry/test_conversation_rules.py::R02 / R03 / R04；tests/inquiry/test_ccgpt_skill_engine.py"},
    {"id": "R-03", "name": "思考口癖静默跳过", "merged_from": ["R-05"],
     "desc": "已开场后对方只说「嗯。」「啊。」「呃。」→ skip_turn，0ms 空回复等待对方说完",
     "threshold": "纯 [嗯啊呃哦噢] 1~2 字 + 标点",
     "source": "services/conversation/rules.py is_post_opening_thinking_ack",
     "test": "tests/inquiry/test_conversation_rules.py::R05"},
    {"id": "R-05", "name": "短话轮跳过记账提取", "merged_from": ["R-07"],
     "desc": "≤4 字且不含数字的本轮没有可记账事实，跳过 LLM 提取",
     "threshold": "len<=4 且无数字",
     "source": "services/conversation/rules.py should_skip_extraction",
     "test": "tests/inquiry/test_conversation_rules.py::R07"},
    {"id": "R-06", "name": "静音看门狗、垫音协同与 VAD 超时保护", "merged_from": ["R-08", "R-09", "R-10", "R-11", "R-12"],
     "desc": "文字垫音：首字超 1.5s 先垫一句、整通最多 2 次、对方话 ≥4 字才垫；"
             "音频微垫音：1.2s 竞态窗口、整通最多 2 次、硬顶 420ms（尾部 20ms 淡出）、≥3 字有资格、≥10 字归 long 分类；"
             "本轮已由 Skill 播固定句或前置音时跳过垫音防叠音；异步判停/VAD 超时（0.25s）降级跳过不阻塞音频流；"
             "静音看门狗：双方都不出声时打断后 1.5s 主脑接话（on=silent）、6s 垫一声、8s 问「还在吗」（最多 2 次）→ 没人应收尾",
     "threshold": "TEXT_FILLER_TIMEOUT_S=1.5 / TEXT_FILLER_MAX_PER_CALL=2 / TEXT_FILLER_MIN_USER_CHARS=4 / "
                  "TURN_FILLER_MIN_CHARS=3 / AUDIO_FILLER_DELAY_S=1.2 / AUDIO_FILLER_MAX_PER_CALL=2 / AUDIO_FILLER_MAX_MS=420 / "
                  "AUDIO_FILLER_LONG_MIN_CHARS=10 / VAD_TIMEOUT_S=0.25 / "
                  "WATCHDOG resume=1.5s filler=6s check=8s recheck=8s max_checks=2 / "
                  "WATCHDOG_POLL_S=0.25 / WATCHDOG_GIVEUP_CLOSE_S=30",
     "source": "services/agent/consultation_voice.py llm_node；services/agent/filler_audio.py；"
               "services/agent/silence_watchdog.py + services/agent/agent.py",
     "test": "tests/inquiry/test_conversation_rules.py::R08 / R09 / R10 / R11 / R12；"
             "tests/inquiry/test_silence_watchdog.py；tests/inquiry/test_silence_watchdog_glue.py"},
    {"id": "R-07", "name": "Wait-for-Hello 开场窗口与静音前导", "merged_from": ["R-13"],
     "desc": "接通后先给对方 0.6s 窗口期说「喂」，对方先开口 AI 不抢话；"
             "预合成开场音频头部拼入 0.8s 静音前导防接通瞬间吃字，并在不可打断播放期并行监听小助理",
     "threshold": "WAIT_FOR_HELLO_WINDOW_S = 0.6s / OPENING_LEAD_SILENCE_S=0.8",
     "source": "services/agent/agent.py entrypoint / services/agent/wait_for_hello.py / services/agent/opening_audio.py",
     "test": "tests/inquiry/test_conversation_rules.py::R13"},
    {"id": "R-08", "name": "端点化 profile、起手保护与语气词防误打断", "merged_from": ["R-06", "R-15", "R-16"],
     "desc": "真机默认 phone-balanced-v1：vad_silence 0.40 / endpoint 0.30~1.5 / interruption_min 0.65；"
             "打断判定最少 2 词，误打断（回声碎片）1.2s 内自动恢复；"
             "每轮 AI 起手 2.0s 保护窗内屏蔽短回声碎片，且 <=2 字纯听讲语气词（嗯嗯/好的/对对/明白等）0ms 不触发打断。"
             "原 R-04「连续被打断让话」（merged 的原 R-06）由档案 on=interrupted 准则承担",
     "threshold": "ENDPOINTING_PROFILES['phone-balanced-v1']；INTERRUPTION_MIN_WORDS=2 / FALSE_INTERRUPTION_TIMEOUT_S=1.2 / "
                  "BARGE_IN_GUARD_S=2.0 / BACKCHANNEL_MAX_CHARS=2",
     "source": "services/agent/turn_profile.py；services/agent/agent.py；services/conversation/rules.py",
     "test": "tests/inquiry/test_conversation_rules.py::R15 / R16；tests/inquiry/test_ccgpt_skill_engine.py"},
    {"id": "R-09", "name": "历史窗口与单条记录上限", "merged_from": ["R-14", "R-20"],
     "desc": "decoupled 模式每轮把历史裁剪到最近 N 条（truncate 保留首条 system 指令）；"
             "journal 事件与生成文本单条截断 8000 字",
     "threshold": "HISTORY_MAX_ITEMS = 20 / TRANSCRIPT_MAX_CHARS = 8000",
     "source": "services/agent/consultation_voice.py llm_node / VoiceJournal.emit",
     "test": "tests/inquiry/test_conversation_rules.py::R14 / R20"},
    {"id": "R-10", "name": "收尾预留与告别兜底挂断", "merged_from": ["R-17", "R-19"],
     "desc": "电话剩余时长截止前预留 40s 收尾余量并注入收尾指令；AI 播出可听告别（≥2 轮后）→ 2.0s 内强制挂断",
     "threshold": "WRAPUP_MARGIN_S = 40s / FAREWELL_FORCE_CLOSE_S = 2.0s",
     "source": "services/agent/consultation_voice.py VoiceController.watch / force_close_after_farewell",
     "test": "tests/inquiry/test_conversation_rules.py::R17 / R19"},
]

assert len(RULES) == 9, f"规则清单（开关打开后的样子）必须不超过 10 条，当前 {len(RULES)}"
_ORIGINAL_RULE_IDS: tuple[str, ...] = tuple(f"R-{i:02d}" for i in range(1, 21))
assert sorted(m for r in RULES for m in r["merged_from"]) == sorted(_ORIGINAL_RULE_IDS), \
    "合并后必须覆盖原 20 条，一条都不能丢（R-04 的原 R-06 归入 R-08）"


# ─────────────────────────────────────────────────────────────────────────────
# 固定物理短句与单轮注意力常量
# ─────────────────────────────────────────────────────────────────────────────

_BACKCHANNEL_RE = re.compile(r"^[喂嗯啊哦嘿欸诶哈呀呃]{1,4}[\s。！!？?~～，,]*$")
# R5：已开场后对方单说「嗯。」「啊。」「呃。」属于思考/应和口癖，不是线路试探。
_POST_OPENING_THINKING_ACK_RE = re.compile(r"^[嗯啊呃哦噢]{1,2}[\s。！!？?~～，,]*$")
_HELLO_CALLOUT_RE = re.compile(
    r"^(?:[喂哎诶嗯]+[\s，,。！!？?]*)+(?:你好|您好|在吗|听得到吗|能听到吗)?[\s，,。！!？?~～]*$"
)
_STRIP_PUNCT_RE = re.compile(r"[\s，,。！!？?~～、；;：:“”\"'‘’…·\-—()（）【】\[\]]+")

# 兼容旧单测导出
HELLO_ECHO_REPLY = "哎，在的，您说。"

# R9 迭代：第 1/2 次纯「喂」的极短物理轻应（无业务内容的电话气口，非台词样本）。
HELLO_STEP1_REPLY = "哎，在的。"
HELLO_STEP2_REPLY = "哎，听得到，您说。"
HELLO_STEP3_WECHAT_HANGUP = "可能信号不太好，稍后让我同事微信联系您，先挂啦。"
# 云蝠基准 Task 1：generic 领域（非采购业务通用对话）第 3 次连喂的通用礼貌收尾——
# 不提同事/微信等采购转接话术，避免通用对话穿帮业务词；procurement 默认路径不用这句。
HELLO_STEP3_GENERIC_HANGUP = "哎您好，信号实在听不太清，我稍后再联系您，先挂了啊。"
WRONG_NUMBER_APOLOGY_REPLY = "不好意思打错了，打扰了。"
BIZ_REJECT_ATTENTION_TEXT = (
    "【本轮注意】对方表达无意向或不做此类业务，先用一句简短大白话确认是否完全不涉及，"
    "确认不做就礼貌道别结束，绝不强行推销。"
)
INTERRUPTED_TAG = "（被打断，后半句对方没听到）"

# ─────────────────────────────────────────────────────────────────────────────
# CCGPT 3.0 P0 词库与纯函数分类器
# ─────────────────────────────────────────────────────────────────────────────

# 纯听讲附和语气词库（不含任何否定/疑问/业务实义词如「没有/不做/多少/哪位/有的/挂了」）。
_LISTENING_BACKCHANNEL_LEXICON: frozenset[str] = frozenset({
    # 1 字附和
    "嗯", "哦", "噢", "啊", "呃", "诶", "欸", "哎", "唉", "好", "行", "对", "是", "中", "成",
    # 2 字高频听讲附和
    "嗯嗯", "嗯啊", "嗯呐", "嗯呢", "嗯哼",
    "哦哦", "噢噢", "哦好", "啊啊", "呃呃", "诶诶", "欸欸", "哎哎", "唉唉", "哈哈", "呵呵",
    "好的", "好嘞", "好呀", "好吧", "好滴", "好呢", "好啊",
    "行行", "行的", "行吧", "行啊", "行嘞",
    "对对", "对的", "对呀", "对啊", "没错",
    "是的", "是啊", "是呀", "是呢",
    "明白", "了解", "收到", "知道", "清楚", "晓得", "可以",
    # 3 字附和（仅当 max_chars 被覆写 >=3 时才会放行）
    "嗯嗯嗯", "好的呢", "好的呀", "知道了", "明白了", "收到啦", "没问题",
})

# 开场小助理 / 语音信箱 / 运营商空号关机停机播报词库（排除真人「我现在有点忙」「我是业务助理」）。
_ASSISTANT_OR_VOICEMAIL_KEYWORDS: tuple[str, ...] = (
    "智能助理",
    "语音助理",
    "通话助理",
    "电话助理",
    "AI助理",
    "ai助理",
    "小艺帮接",
    "小爱同学",
    "来电秘书",
    "天翼通信助理",
    "小助理为您代接",
    "助理为您代接",
    "秘书为您代接",
    "我是机主的",
    "机主正在忙",
    "机主暂时不便",
    "机主不便接听",
    "机主不方便接听",
    "主人现在不方便",
    "帮您转告机主",
    "帮您转达给机主",
    "滴声后留言",
    "嘟声后留言",
    "哔声后留言",
    "请留言",
    "语音信箱",
    "留言信箱",
    "您拨打的电话",
    "您拨打的号码",
    "您拨打的用户",
    "是空号",
    "已关机",
    "已停机",
    "已欠费",
    "暂停服务",
    "号码不存在",
    "暂时无法接通",
    "无法接通，请稍后再拨",
)

# 强暴躁 / 辱骂 / 报警投诉威胁词库（0ms 直挂标 E_hostile）。
_HOSTILE_KEYWORDS: tuple[str, ...] = (
    "傻逼",
    "煞笔",
    "沙雕",
    "脑残",
    "弱智",
    "智障",
    "神经病",
    "有病吧",
    "你有病",
    "脑子有病",
    "他妈",
    "你妈",
    "妈的",
    "草泥马",
    "操你",
    "去死",
    "混蛋",
    "王八蛋",
    "贱人",
    "死骗子",
    "你们是骗子",
    "诈骗电话",
    "骚扰电话",
    "垃圾电话",
    "垃圾推销",
    "再打报警",
    "我要报警",
    "报警抓",
    "投诉你们",
    "工信部投诉",
    "举报你们",
    "滚蛋",
    "滚开",
    "滚远",
    "滚犊子",
    "快滚",
)
# 独立祈使「滚」（严禁误伤工业词「滚珠丝杠/滚筒/滚轮/滚动/滚轴」）。
_STANDALONE_GUN_RE = re.compile(r"(?:^|[，,。！!？?\s])滚(?:[！!。？?\s吧啊呐了]|$)")
# 12321 投诉威胁：必须有非数字边界且伴随举报/投诉上下文（严禁误伤含 12321 的手机号/微信号/报价）。
_HOSTILE_12321_RE = re.compile(r"(?<!\d)12321(?!\d)")
_HOSTILE_12321_CONTEXT_CUES: tuple[str, ...] = (
    "投诉",
    "举报",
    "工信部",
    "报警",
    "打12321",
    "向12321",
    "去12321",
)

# 明确打错号 / 查无此人 / 非目标公司强特征词库（0ms 致歉挂断标 F_wrong_number）。
_STRONG_WRONG_NUMBER_KEYWORDS: tuple[str, ...] = (
    "打错了",
    "打错电话",
    "打错号码",
    "打错了吧",
    "拨错了",
    "找错人",
    "你找错了",
    "你们找错了",
    "没有这个人",
    "没这个人",
    "查无此人",
    "不认识这个人",
    "不是这家公司",
    "不是这个公司",
    "不是这公司",
    "不是那家公司",
)
# 私人/个人号码声明（须以「我这是私人…/这是私人…」出现，且不含 B2B 留联/转座机/加微信上下文）。
_PRIVATE_PHONE_WRONG_NUMBER_CUES: tuple[str, ...] = (
    "我这是私人",
    "这是私人手机",
    "这是私人号码",
    "这是私人电话",
    "我这是个人",
    "这是个人手机",
    "这是个人电话",
    "这是个人号码",
)
_CONTACT_HANDOFF_GUARDS: tuple[str, ...] = (
    "微信",
    "同号",
    "加我",
    "座机",
    "400",
    "邮箱",
    "不方便留",
    "不能留",
    "分机",
    "前台",
)

# B2B 部分拒绝 / 替代方案 / 起租门槛或租期条件词（出现任一词时绝不触发 biz_reject_soft_guide）。
_PARTIAL_REJECTION_GUARDS: tuple[str, ...] = (
    "但是",
    "不过",
    "但有",
    "但可",
    "倒是",
    "只有",
    "最少",
    "至少",
    "以上",
    "可以先",
    "可以做",
    "可以租",
    "可以试",
    "可以聊",
    "可以报",
    "有现货",
    "有现机",
    "起租",
    "只租企业",
    "只租一年",
    "只租半年",
    "半年不做",
    "不做短租",
    "不做月租",
    "不做日租",
    "不做散租",
    "个人不租",
    "租不租",
    "不需要押金",
    "不用押金",
    "不需要定金",
    "不需要预付",
    "不需要运费",
)
# 「只做整机销售 / 只做销售」属于完整拒租原因而非部分可租型号，予以放行；其余「只做…」按部分拒绝保护拦截。
_SALES_ONLY_FULL_REJECT_RE = re.compile(r"只做[^，,。；;]{0,6}(?:销售|买卖)")
_PARTIAL_SKU_CONTRAST_RE = re.compile(
    r"(?:不做|没有|没)\s*[A-Za-z0-9\-]+.*(?:只做|只有|但|有|可以)"
)

# 普通无意向 / 业务不匹配核心软拒绝词库（注入单轮 Slot 4 注意力，绝不 0ms 直挂）。
_SOFT_BIZ_REJECT_CORE_KEYWORDS: tuple[str, ...] = (
    "不做租赁",
    "不搞租赁",
    "不做出租",
    "不对外租",
    "不对外出租",
    "没有租赁",
    "没做租赁",
    "只卖不租",
    "不租",
    "不做这块",
    "不做这个",
    "不做这类",
    "不做此类",
    "没有这项业务",
    "没这项业务",
    "没有这块业务",
    "不接这种",
    "业务停了",
    "停业了",
    "转行了",
    "没兴趣",
    "不感兴趣",
    "没有兴趣",
    "不考虑",
)
# 泛化「不做/没有 + 0~6字品类 + 租赁/出租」（如「不做工作站租赁」「不做设备出租」）。
_SOFT_BIZ_REJECT_RENTAL_RE = re.compile(r"(?:不做|不搞|没做|没有)[^，,。；;]{0,6}(?:租赁|出租)")
# 泛化礼貌拒词（「不需要/不用了」）：需排除 B2B 费用免除或资料转微信等配合语境。
_GENERIC_REFUSAL_KEYWORDS: tuple[str, ...] = ("不需要", "不用了")
_COOPERATIVE_WAIVER_GUARDS: tuple[str, ...] = (
    "微信",
    "配置",
    "包送",
    "包邮",
    "免费",
    "免押",
    "押金",
    "定金",
    "预付",
    "运费",
    "收费",
    "加钱",
    "另外",
    "额外",
    "手续费",
    "担保",
    "发票",
)


def _strip_punct(text: str) -> str:
    return _STRIP_PUNCT_RE.sub("", (text or "").strip())


def is_pure_backchannel(text: str) -> bool:
    """纯口癖：只有喂/嗯/啊类单字堆叠（≤4 字）加标点，无其他内容。"""
    return bool(_BACKCHANNEL_RE.match((text or "").strip()))


def is_post_opening_thinking_ack(text: str) -> bool:
    """已开场后纯思考/应和单字（「嗯。」「啊。」「呃。」），不含「喂」或问候词。"""
    t = (text or "").strip()
    if not t:
        return False
    return bool(_POST_OPENING_THINKING_ACK_RE.match(t))


def is_hello_probe(text: str) -> bool:
    """对方在试探线路/呼应（「喂」「喂你好」「喂能听到吗」），不含实质业务问答。"""
    t = (text or "").strip()
    if not t or len(t) > 10:
        return False
    return bool(_BACKCHANNEL_RE.match(t) or _HELLO_CALLOUT_RE.match(t))


def should_skip_extraction(text: str) -> bool:
    """≤4 字且不含数字 → 本轮没有任何可记账的事实，跳过 LLM 提取。"""
    t = (text or "").strip()
    return bool(t) and len(t) <= 4 and not any(ch.isdigit() for ch in t)


def is_non_interrupting_backchannel(text: str, *, max_chars: int = BACKCHANNEL_MAX_CHARS) -> bool:
    """AI 播报期间的短听讲附和（默认去标点后 <=2 字且在纯附和词库内）→ 不触发打断。"""
    if max_chars <= 0:
        return False
    core = _strip_punct(text)
    if not core or len(core) > max_chars:
        return False
    return core in _LISTENING_BACKCHANNEL_LEXICON


def is_assistant_or_voicemail(text: str) -> bool:
    """开场并行识别手机智能助理、来电秘书、语音信箱或空号/关机/无法接通播报。"""
    t = (text or "").strip()
    if not t:
        return False
    return any(kw in t for kw in _ASSISTANT_OR_VOICEMAIL_KEYWORDS)


def is_hostile_utterance(text: str) -> bool:
    """强暴躁、辱骂、诈骗指控或报警/工信部投诉威胁（0ms 挂断 E_hostile）。"""
    t = (text or "").strip()
    if not t:
        return False
    if any(kw in t for kw in _HOSTILE_KEYWORDS):
        return True
    if _HOSTILE_12321_RE.search(t) and any(cue in t for cue in _HOSTILE_12321_CONTEXT_CUES):
        return True
    return bool(_STANDALONE_GUN_RE.search(t))


def is_explicit_wrong_number(text: str) -> bool:
    """明确表示打错电话/查无此人/私人号码/非目标公司（0ms 致歉挂断 F_wrong_number）。"""
    t = (text or "").strip()
    if not t:
        return False
    if any(kw in t for kw in _STRONG_WRONG_NUMBER_KEYWORDS):
        return True
    if any(cue in t for cue in _PRIVATE_PHONE_WRONG_NUMBER_CUES):
        return not any(guard in t for guard in _CONTACT_HANDOFF_GUARDS)
    return False


def is_soft_business_rejection(text: str) -> bool:
    """普通业务无意向或不做该业务（排除部分型号拒绝、起租条件与费用免除，防误杀 B2B 询价）。"""
    t = (text or "").strip()
    if not t:
        return False
    if is_hostile_utterance(t) or is_explicit_wrong_number(t):
        return False
    if any(guard in t for guard in _PARTIAL_REJECTION_GUARDS):
        return False
    if "只做" in t and not _SALES_ONLY_FULL_REJECT_RE.search(t):
        return False
    if _PARTIAL_SKU_CONTRAST_RE.search(t):
        return False
    if any(ch.isdigit() for ch in t) and any(
        marker in t for marker in ("有现货", "有现机", "可以租", "可以做", "有两台", "有货")
    ):
        return False
    if any(kw in t for kw in _SOFT_BIZ_REJECT_CORE_KEYWORDS) or _SOFT_BIZ_REJECT_RENTAL_RE.search(t):
        return True
    if any(kw in t for kw in _GENERIC_REFUSAL_KEYWORDS):
        return not any(guard in t for guard in _COOPERATIVE_WAIVER_GUARDS)
    return False


# ─────────────────────────────────────────────────────────────────────────────
# CCGPT 3.0 声明式事件-动作 Skill 引擎（纯 Python，零 LiveKit 依赖）
# ─────────────────────────────────────────────────────────────────────────────

SkillHook = Literal["on_opening_asr", "on_user_asr", "on_barge_in", "on_timer", "on_ai_output"]


@dataclass(frozen=True)
class SkillTrigger:
    kind: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SkillAction:
    kind: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class SkillRule:
    id: str
    name: str
    hook: SkillHook
    enabled: bool = True
    priority: int = 100
    match_count: int = -1
    logic: Literal["AND", "OR"] = "AND"
    triggers: tuple[SkillTrigger, ...] = ()
    steps: dict[int, tuple[SkillAction, ...]] = field(default_factory=dict)


@dataclass
class SkillOutcome:
    matched_rule_id: str | None = None
    hit_index: int = 0
    block_interruption: bool = False
    skip_turn: bool = False
    canned_reply: str | None = None
    inject_attention: str | None = None
    should_hangup: bool = False
    disposition: str | None = None
    boost_volume: bool = False


def _default_skill_rules(domain: str = "procurement") -> list[SkillRule]:
    """内置默认外呼技能表（全部默认启用；支持通过 skill_overrides 按场景开关或调参）。

    domain="generic"（云蝠轨道 B 等非采购通用对话）时做两处领域适配：
    - hello_ladder 第 3 次连喂的话术换成通用礼貌收尾（``HELLO_STEP3_GENERIC_HANGUP``），
      不提「同事微信」等采购转接词；
    - 移除 ``biz_reject_soft_guide``（其触发词表是租赁业务专属软拒绝词）。
    默认 domain="procurement" 时返回的规则与拆分前逐条一致，线上行为零变化。
    """
    rules = [
        SkillRule(
            id="assistant_intercept",
            name="挂断-开场白小助理与空号拦截",
            hook="on_opening_asr",
            enabled=True,
            priority=10,
            match_count=-1,
            triggers=(SkillTrigger("keyword_group", {"group": "assistant"}),),
            steps={1: (SkillAction("hangup", {"disposition": "F_assistant"}),)},
        ),
        SkillRule(
            id="backchannel_filter",
            name="对话-过滤短听讲语气词防误打断",
            hook="on_barge_in",
            enabled=True,
            priority=10,
            match_count=-1,
            logic="AND",
            triggers=(
                SkillTrigger("keyword_group", {"group": "backchannel"}),
                SkillTrigger("max_chars", {"max_chars": BACKCHANNEL_MAX_CHARS}),
            ),
            steps={1: (SkillAction("block_interruption"),)},
        ),
        SkillRule(
            id="opening_first_hello",
            name="开场-未播开场前首声喂0ms播开场白",
            hook="on_user_asr",
            enabled=True,
            priority=10,
            match_count=1,
            logic="AND",
            triggers=(
                SkillTrigger("opening_not_delivered"),
                SkillTrigger("hello_probe"),
            ),
            steps={
                1: (
                    SkillAction(
                        "canned_reply",
                        {"event_key": "opening_line", "text": "您好，想跟您咨询下业务。"},
                    ),
                ),
            },
        ),
        SkillRule(
            id="assistant_intercept_turn",
            name="挂断-通话中小助理与语音信箱拦截",
            hook="on_user_asr",
            enabled=True,
            priority=15,
            match_count=-1,
            triggers=(SkillTrigger("keyword_group", {"group": "assistant"}),),
            steps={1: (SkillAction("hangup", {"disposition": "F_assistant"}),)},
        ),
        SkillRule(
            id="hostile_hangup",
            name="挂断-客户强暴躁或投诉威胁熔断",
            hook="on_user_asr",
            enabled=True,
            priority=20,
            match_count=-1,
            triggers=(SkillTrigger("keyword_group", {"group": "hostile"}),),
            steps={1: (SkillAction("hangup", {"disposition": "E_hostile"}),)},
        ),
        SkillRule(
            id="wrong_number_hangup",
            name="挂断-明确打错号极短致歉挂断",
            hook="on_user_asr",
            enabled=True,
            priority=30,
            match_count=-1,
            triggers=(SkillTrigger("keyword_group", {"group": "wrong_number"}),),
            steps={
                1: (
                    SkillAction("canned_reply", {"text": WRONG_NUMBER_APOLOGY_REPLY}),
                    SkillAction("hangup", {"disposition": "F_wrong_number"}),
                ),
            },
        ),
        SkillRule(
            id="thinking_ack_skip",
            name="对话-已开场思考口癖静默跳过",
            hook="on_user_asr",
            enabled=True,
            priority=40,
            match_count=-1,
            triggers=(SkillTrigger("thinking_ack"),),
            steps={1: (SkillAction("skip_turn"),)},
        ),
        SkillRule(
            id="hello_ladder",
            name="线路-三级连喂轻应与转微信挂断",
            hook="on_user_asr",
            enabled=True,
            priority=50,
            match_count=-1,
            triggers=(SkillTrigger("hello_probe"),),
            steps={
                1: (SkillAction("canned_reply", {"text": HELLO_STEP1_REPLY}),),
                2: (
                    SkillAction("canned_reply", {"text": HELLO_STEP2_REPLY}),
                    SkillAction("boost_volume"),
                ),
                3: (
                    SkillAction(
                        "canned_reply",
                        {
                            "text": (
                                HELLO_STEP3_GENERIC_HANGUP
                                if domain == "generic"
                                else HELLO_STEP3_WECHAT_HANGUP
                            )
                        },
                    ),
                    SkillAction("hangup"),
                ),
            },
        ),
        SkillRule(
            id="biz_reject_soft_guide",
            name="对话-普通业务无意向单轮注意力软引导",
            hook="on_user_asr",
            enabled=True,
            priority=60,
            match_count=-1,
            triggers=(SkillTrigger("keyword_group", {"group": "biz_reject"}),),
            steps={
                1: (SkillAction("inject_attention", {"text": BIZ_REJECT_ATTENTION_TEXT}),),
            },
        ),
        SkillRule(
            id="silence_ladder",
            name="定时器-三次无回应阶梯处理",
            hook="on_timer",
            enabled=True,
            priority=10,
            match_count=3,
            triggers=(SkillTrigger("silence_seconds", {"min_seconds": 8.0}),),
            steps={
                1: (SkillAction("inject_attention", {"text": "【本轮注意】对方较久未出声，简短自然确认对方是否还在听。"}),),
                2: (SkillAction("inject_attention", {"text": "【本轮注意】对方第二次未出声，再轻声确认一次信号或是否方便。"}),),
                3: (
                    SkillAction("inject_attention", {"text": "【本轮注意】对方连续三次无回应，礼貌告知稍后微信联系并道别收尾。"}),
                    SkillAction("hangup", {"disposition": "no_answer"}),
                ),
            },
        ),
        SkillRule(
            id="duration_wrapup",
            name="定时器-通话临近上限收尾提醒",
            hook="on_timer",
            enabled=True,
            priority=20,
            match_count=1,
            triggers=(SkillTrigger("duration_seconds", {"min_seconds": 140.0}),),
            steps={
                1: (SkillAction("inject_attention", {"text": "【本轮注意】通话即将到时，尽快核清最关键缺口后礼貌道别收尾。"}),),
            },
        ),
        SkillRule(
            id="ai_farewell_close",
            name="挂断-AI说出结束语后兜底挂断",
            hook="on_ai_output",
            enabled=True,
            priority=10,
            match_count=-1,
            logic="AND",
            triggers=(
                SkillTrigger("turn_count", {"min_turns": 2}),
                SkillTrigger("ai_farewell"),
            ),
            steps={1: (SkillAction("hangup", {"disposition": "ai_farewell"}),)},
        ),
    ]
    if domain == "generic":
        # generic 领域跳过采购/租赁专属软拒绝词表（biz_reject 触发词全是租赁业务词）。
        rules = [rule for rule in rules if rule.id != "biz_reject_soft_guide"]
    return rules


def _clone_rule(rule: SkillRule) -> SkillRule:
    return SkillRule(
        id=rule.id,
        name=rule.name,
        hook=rule.hook,
        enabled=rule.enabled,
        priority=rule.priority,
        match_count=rule.match_count,
        logic=rule.logic,
        triggers=tuple(SkillTrigger(t.kind, dict(t.params)) for t in rule.triggers),
        steps={k: tuple(SkillAction(a.kind, dict(a.params)) for a in acts) for k, acts in rule.steps.items()},
    )


class SkillEngine:
    """轻量声明式事件-动作规则引擎。"""

    def __init__(
        self,
        rules: list[SkillRule] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        source_rules = _default_skill_rules() if rules is None else rules
        self._base_rules: list[SkillRule] = [_clone_rule(r) for r in source_rules]
        self.rules: list[SkillRule] = []
        self.overrides: dict[str, dict[str, Any]] = {}
        self.hit_counts: dict[str, int] = {}
        self.set_overrides(overrides)

    def set_overrides(self, overrides: dict[str, dict[str, Any]] | None) -> None:
        """按规则 ID 覆写开关或触发阈值（保留当前 hit_counts）。"""
        self.overrides = {
            str(k): dict(v) for k, v in (overrides or {}).items() if isinstance(v, dict)
        }
        rebuilt: list[SkillRule] = []
        for base in self._base_rules:
            rule = _clone_rule(base)
            cfg = self.overrides.get(rule.id)
            if cfg is None and rule.id == "assistant_intercept_turn":
                cfg = self.overrides.get("assistant_intercept")
            if cfg:
                if "enabled" in cfg:
                    rule.enabled = bool(cfg["enabled"])
                if "priority" in cfg:
                    rule.priority = int(cfg["priority"])
                if "match_count" in cfg:
                    rule.match_count = int(cfg["match_count"])
                extra_params = {
                    k: v for k, v in cfg.items() if k not in ("enabled", "priority", "match_count")
                }
                if extra_params:
                    rule.triggers = tuple(
                        SkillTrigger(t.kind, {**t.params, **extra_params}) for t in rule.triggers
                    )
            rebuilt.append(rule)
        self.rules = rebuilt

    def evaluate(self, hook: SkillHook, event: dict[str, Any]) -> SkillOutcome:
        candidates = sorted(
            (r for r in self.rules if r.hook == hook and r.enabled),
            key=lambda r: r.priority,
        )
        for rule in candidates:
            current_hits = self.hit_counts.get(rule.id, 0)
            if rule.match_count != -1 and current_hits >= rule.match_count:
                continue
            if not self._matches_rule(rule, event):
                continue
            hit_index = current_hits + 1
            self.hit_counts[rule.id] = hit_index
            return self._build_outcome(rule, hit_index, event)
        return SkillOutcome()

    def _matches_rule(self, rule: SkillRule, event: dict[str, Any]) -> bool:
        if not rule.triggers:
            return False
        if rule.logic == "OR":
            return any(self._matches_trigger(t, event) for t in rule.triggers)
        return all(self._matches_trigger(t, event) for t in rule.triggers)

    @staticmethod
    def _matches_trigger(trigger: SkillTrigger, event: dict[str, Any]) -> bool:
        kind = trigger.kind
        params = trigger.params
        text = str(event.get("text") or "")

        if kind == "keyword_group":
            group = params.get("group")
            if group == "backchannel":
                core = _strip_punct(text)
                if not core or core not in _LISTENING_BACKCHANNEL_LEXICON:
                    return False
                if "max_chars" in params:
                    return len(core) <= int(params["max_chars"])
                return True
            if group == "assistant":
                return is_assistant_or_voicemail(text)
            if group == "hostile":
                return is_hostile_utterance(text)
            if group == "wrong_number":
                return is_explicit_wrong_number(text)
            if group == "biz_reject":
                return is_soft_business_rejection(text)
            return False

        if kind == "keywords":
            words = params.get("any") or ()
            return bool(text) and any(str(w) in text for w in words)

        if kind == "max_chars":
            core = _strip_punct(text)
            limit = int(params.get("max_chars", params.get("value", BACKCHANNEL_MAX_CHARS)))
            return 0 < len(core) <= limit

        if kind == "min_chars":
            core = _strip_punct(text)
            minimum = int(params.get("min_chars", params.get("value", 1)))
            return len(core) >= minimum

        if kind == "hello_probe":
            return is_hello_probe(text)

        if kind == "thinking_ack":
            return is_post_opening_thinking_ack(text)

        if kind == "opening_not_delivered":
            return not bool(event.get("opening_delivered", True))

        if kind == "opening_delivered":
            return bool(event.get("opening_delivered", True))

        if kind == "silence_seconds":
            threshold = float(params.get("min_seconds", params.get("gte", 8.0)))
            return float(event.get("silence_seconds", 0.0)) >= threshold

        if kind == "duration_seconds":
            threshold = float(params.get("min_seconds", params.get("gte", 140.0)))
            return float(event.get("duration_seconds", 0.0)) >= threshold

        if kind == "turn_count":
            threshold = int(params.get("min_turns", params.get("gte", 2)))
            return int(event.get("turn_count", 0)) >= threshold

        if kind == "ai_farewell":
            return bool(text) and any(phrase in text for phrase in FAREWELL_PHRASES)

        return False

    @staticmethod
    def _build_outcome(rule: SkillRule, hit_index: int, event: dict[str, Any]) -> SkillOutcome:
        outcome = SkillOutcome(matched_rule_id=rule.id, hit_index=hit_index)
        if not rule.steps:
            return outcome
        if hit_index in rule.steps:
            actions = rule.steps[hit_index]
        else:
            eligible = [idx for idx in rule.steps if idx <= hit_index]
            step_key = max(eligible) if eligible else min(rule.steps)
            actions = rule.steps[step_key]

        for action in actions:
            akind = action.kind
            aparams = action.params
            if akind == "block_interruption":
                outcome.block_interruption = True
            elif akind == "skip_turn":
                outcome.skip_turn = True
            elif akind == "canned_reply":
                event_key = aparams.get("event_key")
                if event_key and event.get(event_key):
                    outcome.canned_reply = str(event[event_key])
                else:
                    outcome.canned_reply = str(aparams.get("text", ""))
            elif akind == "inject_attention":
                outcome.inject_attention = str(aparams.get("text", ""))
            elif akind == "hangup":
                outcome.should_hangup = True
                if "disposition" in aparams:
                    outcome.disposition = aparams["disposition"]
            elif akind == "boost_volume":
                outcome.boost_volume = True
        return outcome

    @staticmethod
    def lookup_trigger_spec(trigger_type: str) -> Any | None:
        """Optional lookup into the extensible 22x34 skill_registry trigger catalog."""
        from services.conversation.skill_registry import TRIGGER_CATALOG

        return TRIGGER_CATALOG.get(trigger_type)

    @staticmethod
    def lookup_action_spec(action_type: str) -> Any | None:
        """Optional lookup into the extensible 22x34 skill_registry action catalog."""
        from services.conversation.skill_registry import ACTION_CATALOG

        return ACTION_CATALOG.get(action_type)


# ─────────────────────────────────────────────────────────────────────────────
# 回合控制器（委托 SkillEngine，100% 兼容既有 TurnPolicyEngine 接口）
# ─────────────────────────────────────────────────────────────────────────────

_GRADED_BREAKER_RULE_IDS: tuple[str, ...] = (
    "hostile_hangup",
    "wrong_number_hangup",
    "biz_reject_soft_guide",
)


@dataclass
class TurnDecision:
    """代码级回合决策结果。"""

    canned_reply: str | None = None  # 非 None 时直接播报该句，跳过 LLM
    skip_turn: bool = False          # True 时静默跳过本轮（如已开场后对方只说「嗯。」）
    should_hangup: bool = False      # 播完后是否立即挂断（第 3 次喂转微信 / 暴躁 / 打错号）
    boost_volume: bool = False       # 是否建议提高音量（第 2 次喂）
    interruption_directive: str | None = None  # 注入给 LLM 的打断恢复/让话指令
    hello_streak: int = 0
    interruption_streak: int = 0
    disposition: str | None = None   # 处置标签（F_assistant / E_hostile / F_wrong_number）
    attention_note: str | None = None  # 注入本轮 Slot 4 (LineEvent) 的单次注意力提醒
    matched_skill_id: str | None = None


class TurnPolicyEngine:
    """委托声明式 SkillEngine 的回合策略状态机（保持既有接口与 CallState 同步）。"""

    @property
    def call_state(self):
        return self._call_state

    @call_state.setter
    def call_state(self, value) -> None:
        self._call_state = value
        if value is not None:
            if self._local_opening_delivered:
                value.opening_delivered = True
            if self._local_hello_streak:
                value.hello_streak = max(value.hello_streak, self._local_hello_streak)
            if self._local_interruption_streak:
                value.interruption_streak = max(value.interruption_streak, self._local_interruption_streak)

    @property
    def opening_delivered(self) -> bool:
        return self._local_opening_delivered if self.call_state is None else self.call_state.opening_delivered

    @opening_delivered.setter
    def opening_delivered(self, value: bool) -> None:
        if self.call_state is None:
            self._local_opening_delivered = value
        else:
            self.call_state.opening_delivered = value

    @property
    def hello_streak(self) -> int:
        return self._local_hello_streak if self.call_state is None else self.call_state.hello_streak

    @hello_streak.setter
    def hello_streak(self, value: int) -> None:
        if self.call_state is None:
            self._local_hello_streak = value
        else:
            self.call_state.hello_streak = value

    @property
    def interruption_streak(self) -> int:
        return self._local_interruption_streak if self.call_state is None else self.call_state.interruption_streak

    @interruption_streak.setter
    def interruption_streak(self, value: int) -> None:
        if self.call_state is None:
            self._local_interruption_streak = value
        else:
            self.call_state.interruption_streak = value

    @property
    def enable_graded_breakers(self) -> bool:
        return self._enable_graded_breakers

    @enable_graded_breakers.setter
    def enable_graded_breakers(self, value: bool) -> None:
        self._enable_graded_breakers = bool(value)
        self._sync_skill_overrides()

    def __init__(
        self,
        *,
        buyer_short: str = "",
        biz_short: str = "",
        supplier_short: str = "",
        opening_line: str = "",
        call_state=None,
        skill_overrides: dict[str, dict[str, Any]] | None = None,
        enable_graded_breakers: bool = True,
        domain: str = "procurement",
    ) -> None:
        self.buyer_short = buyer_short
        self.biz_short = biz_short
        self.supplier_short = supplier_short
        self.domain = domain
        self.opening_line = opening_line or self._default_opening_line()
        self._local_opening_delivered: bool = False
        self._local_hello_streak: int = 0
        self._local_interruption_streak: int = 0
        self._call_state = call_state
        self._raw_skill_overrides: dict[str, dict[str, Any]] = {
            str(k): dict(v) for k, v in (skill_overrides or {}).items() if isinstance(v, dict)
        }
        self._enable_graded_breakers: bool = bool(enable_graded_breakers)
        self.skill_engine = SkillEngine(
            rules=_default_skill_rules(self.domain),
            overrides=self._effective_skill_overrides(),
        )

    def _effective_skill_overrides(self) -> dict[str, dict[str, Any]]:
        effective: dict[str, dict[str, Any]] = {
            k: dict(v) for k, v in self._raw_skill_overrides.items()
        }
        if not self._enable_graded_breakers:
            for rule_id in _GRADED_BREAKER_RULE_IDS:
                explicit_cfg = self._raw_skill_overrides.get(rule_id)
                if not (isinstance(explicit_cfg, dict) and explicit_cfg.get("enabled") is True):
                    effective.setdefault(rule_id, {})["enabled"] = False
        return effective

    def _sync_skill_overrides(self) -> None:
        if hasattr(self, "skill_engine"):
            self.skill_engine.set_overrides(self._effective_skill_overrides())

    def set_skill_overrides(self, overrides: dict[str, dict[str, Any]] | None) -> None:
        """动态更新场景档案的 skill_overrides。"""
        self._raw_skill_overrides = {
            str(k): dict(v) for k, v in (overrides or {}).items() if isinstance(v, dict)
        }
        self._sync_skill_overrides()

    def _default_opening_line(self) -> str:
        if self.supplier_short and self.buyer_short:
            return f"喂您好，是{self.supplier_short}那边吧？我是{self.buyer_short}，想问下{self.biz_short or '业务'}的事。"
        if self.supplier_short:
            return f"喂您好，是{self.supplier_short}那边吧？您好，想跟您咨询下业务。"
        return "您好，想跟您咨询下业务。"

    def mark_opening_delivered(self) -> None:
        """开场音频已由 agent.py 预缓存直播时（callee 未先开口），在此标记完成。"""
        self.opening_delivered = True

    def note_assistant_outcome(self, *, interrupted: bool) -> None:
        """每次 AI 播报结束时记录是否被中途打断。"""
        if interrupted:
            self.interruption_streak += 1
        else:
            self.interruption_streak = 0

    def evaluate_opening_asr(self, text: str) -> SkillOutcome:
        """开场不可打断期间并行监听 ASR 文本，检测智能助理/语音信箱/空号。"""
        return self.skill_engine.evaluate("on_opening_asr", {"text": (text or "").strip()})

    def evaluate_barge_in(self, text: str) -> SkillOutcome:
        """AI 播报期间对方插话判定（如 <=2 字纯听讲语气词屏蔽打断）。"""
        return self.skill_engine.evaluate("on_barge_in", {"text": (text or "").strip()})

    def evaluate_ai_output(self, text: str, *, turn_count: int) -> SkillOutcome:
        """AI 播报结束后的输出钩子（如 >=2 轮后说出告别词兜底挂断）。"""
        return self.skill_engine.evaluate(
            "on_ai_output",
            {"text": (text or "").strip(), "turn_count": turn_count},
        )

    def evaluate_timer(
        self,
        *,
        silence_seconds: float = 0.0,
        duration_seconds: float = 0.0,
    ) -> SkillOutcome:
        """定时器心跳钩子（静音阶梯与时长收尾提醒）。"""
        return self.skill_engine.evaluate(
            "on_timer",
            {"silence_seconds": silence_seconds, "duration_seconds": duration_seconds},
        )

    def evaluate_user_turn(self, user_text: str) -> TurnDecision:
        """根据用户最新一句话与当前状态，委托 SkillEngine 返回确定性回合策略。"""
        clean = (user_text or "").strip()
        was_opening_delivered = self.opening_delivered
        if not was_opening_delivered:
            self.opening_delivered = True

        self.skill_engine.hit_counts["hello_ladder"] = self.hello_streak
        outcome = self.skill_engine.evaluate(
            "on_user_asr",
            {
                "text": clean,
                "opening_delivered": was_opening_delivered,
                "opening_line": self.opening_line,
            },
        )

        if outcome.matched_rule_id == "opening_first_hello":
            self.hello_streak = 1
            self.skill_engine.hit_counts["hello_ladder"] = 1
            return TurnDecision(
                canned_reply=outcome.canned_reply,
                hello_streak=1,
                interruption_streak=self.interruption_streak,
                matched_skill_id=outcome.matched_rule_id,
            )

        if outcome.matched_rule_id == "hello_ladder":
            self.hello_streak = outcome.hit_index
            return TurnDecision(
                canned_reply=outcome.canned_reply,
                should_hangup=outcome.should_hangup,
                boost_volume=outcome.boost_volume,
                hello_streak=self.hello_streak,
                interruption_streak=self.interruption_streak,
                disposition=outcome.disposition,
                matched_skill_id=outcome.matched_rule_id,
            )

        # 非连喂回合（思考口癖 / 分级熔断 / 软引导 / 实质业务问答）：清零连喂计数。
        self.hello_streak = 0
        self.skill_engine.hit_counts["hello_ladder"] = 0

        if outcome.matched_rule_id is not None:
            return TurnDecision(
                canned_reply=outcome.canned_reply,
                skip_turn=outcome.skip_turn,
                should_hangup=outcome.should_hangup,
                boost_volume=outcome.boost_volume,
                interruption_directive=None,
                hello_streak=0,
                interruption_streak=self.interruption_streak,
                disposition=outcome.disposition,
                attention_note=outcome.inject_attention,
                matched_skill_id=outcome.matched_rule_id,
            )

        return TurnDecision(
            interruption_directive=None,
            hello_streak=0,
            interruption_streak=self.interruption_streak,
        )


def format_turn_text_with_interruption(text: str, *, interrupted: bool) -> str:
    """给截断的 assistant 历史消息追加显式打断标记，避免 LLM 误以为对方听完了整句。"""
    clean = (text or "").strip()
    if not clean:
        return clean
    if interrupted and INTERRUPTED_TAG not in clean:
        return f"{clean}{INTERRUPTED_TAG}"
    return clean
