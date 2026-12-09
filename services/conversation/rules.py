"""回合规则清单 + 回合策略逻辑（Phase 1 公共底座，FR-001/FR-006）。

本模块是真机（consultation_voice.llm_node）、评测场（live_session）与
文字演练（text_sim）三处共享的唯一策略来源：

1. TurnPolicyEngine / HalloEchoGate / 文本判定函数：从
   ``services/inquiry/phone_agent/turn_policy.py`` 原样迁入（R8 语义不变）；
2. ``RULES``：20 条回合规则清单，每条带编号、说明、阈值、来源文件与测试；
3. 阈值常量：agent.py / turn_profile.py / filler_audio.py / wait_for_hello.py /
   consultation_voice.py 中的规则阈值统一从这里读取（改一处全局生效）。

依赖约束：本模块不得导入 livekit 或任何重依赖——回合决策层必须能脱离
LiveKit 在普通 Python 进程里直接调用（FR-001 验收标准）。
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

# ─────────────────────────────────────────────────────────────────────────────
# 阈值常量（RULES 清单的机器可读形态；消费方从这里 import，禁止再写死字面量）
# ─────────────────────────────────────────────────────────────────────────────

# R-13 Wait-for-Hello 开场窗口：对方先开口则 AI 不抢话（agent.py HELLO_WINDOW_SECONDS 默认）。
# 历史：wait_for_hello 库内兜底默认曾是 2.0s，与 agent 实际用的 1.2s 漂移；已统一为 1.2s。
WAIT_FOR_HELLO_WINDOW_S = 1.2
# R-16 LiveKit 打断门槛：最少 2 词；误打断恢复窗口 1.2s（agent.py 默认）。
INTERRUPTION_MIN_WORDS = 2
FALSE_INTERRUPTION_TIMEOUT_S = 1.2
# R-14 decoupled 模式历史滑动窗口（consultation_voice VOICE_HISTORY_MAX_ITEMS 默认）。
HISTORY_MAX_ITEMS = 20
# R-08 文字垫音窗口：首字超 1.0s 未到则先垫一句（VOICE_TIMEOUT_FILLER_S 默认）。
TEXT_FILLER_TIMEOUT_S = 1.0
# R-09 文字垫音整通上限 2 次。
TEXT_FILLER_MAX_PER_CALL = 2
# R-10 垫音资格的对方话长下限：文字垫音 ≥4 字；音频微垫音资格 ≥3 字。
TEXT_FILLER_MIN_USER_CHARS = 4
TURN_FILLER_MIN_CHARS = 3
# R-11 音频微垫音竞态窗口 0.18s（VOICE_AUDIO_FILLER_DELAY_S 默认）。
AUDIO_FILLER_DELAY_S = 0.18
# R-12 音频垫音硬顶 420ms；「长话轮」分类下限 10 字。
AUDIO_FILLER_MAX_MS = 420
AUDIO_FILLER_LONG_MIN_CHARS = 10
# R-17 告别兜底：播完告别后 2.0s 内挂断（force_close_after_farewell 默认）。
FAREWELL_FORCE_CLOSE_S = 2.0
# R-18 第 3 次连喂（转微信）后的挂断延迟 4.5s。
HELLO_HANGUP_FORCE_CLOSE_S = 4.5
# R-19 收尾预留：电话截止前 40s 进入收尾（VoiceController.WRAPUP_MARGIN）。
WRAPUP_MARGIN_S = 40
# R-20 单条文本记录上限 8000 字（journal 事件与生成文本的截断）。
TRANSCRIPT_MAX_CHARS = 8000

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
# 规则清单（FR-006：20 条回合规则，每条带编号 / 说明 / 阈值 / 来源 / 测试）
# ─────────────────────────────────────────────────────────────────────────────

RULES: list[dict] = [
    {"id": "R-01", "name": "主叫开场前置",
     "desc": "未完成开场前对方首声「喂」→ 0ms 播 opening_line，不走 LLM，不回「哎在在」",
     "threshold": "opening_delivered=False 时的首个 hello_probe",
     "source": "services/conversation/rules.py TurnPolicyEngine.evaluate_user_turn",
     "test": "tests/inquiry/test_conversation_rules.py::R01"},
    {"id": "R-02", "name": "连喂第 1 次轻应",
     "desc": "已开场后第 1 次纯「喂」→ 固定「哎，在的。」（无业务内容的电话气口）",
     "threshold": "hello_streak == 1",
     "source": "services/conversation/rules.py HELLO_STEP1_REPLY",
     "test": "tests/inquiry/test_conversation_rules.py::R02"},
    {"id": "R-03", "name": "连喂第 2 次轻应 + 提音量",
     "desc": "第 2 次纯「喂」→「哎，听得到，您说。」并提音量 ×1.25（上限 2.0），仍不走 LLM",
     "threshold": "hello_streak == 2",
     "source": "services/conversation/rules.py HELLO_STEP2_REPLY",
     "test": "tests/inquiry/test_conversation_rules.py::R03"},
    {"id": "R-04", "name": "连喂第 3 次线路故障挂断",
     "desc": "第 3 次纯「喂」→ 微信安全话术 + 播完 4.5s 内挂断（R-18）",
     "threshold": "hello_streak >= 3",
     "source": "services/conversation/rules.py HELLO_STEP3_WECHAT_HANGUP",
     "test": "tests/inquiry/test_conversation_rules.py::R04"},
    {"id": "R-05", "name": "思考口癖静默跳过",
     "desc": "已开场后对方只说「嗯。」「啊。」「呃。」→ skip_turn，0ms 空回复等待对方说完",
     "threshold": "纯 [嗯啊呃哦噢] 1~2 字 + 标点",
     "source": "services/conversation/rules.py is_post_opening_thinking_ack",
     "test": "tests/inquiry/test_conversation_rules.py::R05"},
    {"id": "R-06", "name": "连续被打断 ≥2 让话",
     "desc": "连续 ≥2 次被打断 → 注入一句极轻让话提示（简短回应让对方先说完）；≤1 次不注入",
     "threshold": "interruption_streak >= 2",
     "source": "services/conversation/rules.py TurnPolicyEngine.evaluate_user_turn",
     "test": "tests/inquiry/test_conversation_rules.py::R06"},
    {"id": "R-07", "name": "纯口癖跳过记账提取",
     "desc": "≤4 字且不含数字的本轮没有可记账事实，跳过 LLM 提取",
     "threshold": "len<=4 且无数字",
     "source": "services/conversation/rules.py should_skip_extraction",
     "test": "tests/inquiry/test_conversation_rules.py::R07"},
    {"id": "R-08", "name": "文字垫音窗口",
     "desc": "主脑首字超窗未到先垫一句单字口语盖住空白",
     "threshold": "TEXT_FILLER_TIMEOUT_S = 1.0s",
     "source": "services/agent/consultation_voice.py llm_node",
     "test": "tests/inquiry/test_conversation_rules.py::R08"},
    {"id": "R-09", "name": "文字垫音整通上限",
     "desc": "文字垫音整通最多 2 次，防止垫词本身变成口头禅",
     "threshold": "TEXT_FILLER_MAX_PER_CALL = 2",
     "source": "services/agent/consultation_voice.py llm_node",
     "test": "tests/inquiry/test_conversation_rules.py::R09"},
    {"id": "R-10", "name": "垫音资格话长下限",
     "desc": "对方话太短不垫（避免对「好」垫音）：文字垫音 ≥4 字，音频微垫音资格 ≥3 字",
     "threshold": "TEXT_FILLER_MIN_USER_CHARS = 4 / TURN_FILLER_MIN_CHARS = 3",
     "source": "services/agent/consultation_voice.py llm_node",
     "test": "tests/inquiry/test_conversation_rules.py::R10"},
    {"id": "R-11", "name": "音频微垫音竞态窗口",
     "desc": "TTS 首帧超窗即播内存 PCM 微垫音，正文到达无缝续播",
     "threshold": "AUDIO_FILLER_DELAY_S = 0.18s",
     "source": "services/agent/filler_audio.py filler_delay_seconds",
     "test": "tests/inquiry/test_conversation_rules.py::R11"},
    {"id": "R-12", "name": "音频垫音硬顶与分类",
     "desc": "垫音音频硬顶 420ms（尾部 20ms 淡出）；对方话 ≥10 字归入 long 分类",
     "threshold": "AUDIO_FILLER_MAX_MS = 420 / AUDIO_FILLER_LONG_MIN_CHARS = 10",
     "source": "services/agent/filler_audio.py cap_duration / classify_filler_category",
     "test": "tests/inquiry/test_conversation_rules.py::R12"},
    {"id": "R-13", "name": "Wait-for-Hello 开场窗口",
     "desc": "接通后先给对方窗口期说「喂」，对方先开口 AI 不抢话",
     "threshold": "WAIT_FOR_HELLO_WINDOW_S = 1.2s",
     "source": "services/agent/agent.py entrypoint / services/agent/wait_for_hello.py",
     "test": "tests/inquiry/test_conversation_rules.py::R13"},
    {"id": "R-14", "name": "历史滑动窗口",
     "desc": "decoupled 模式每轮把历史裁剪到最近 N 条（truncate 自动保留首条 system 指令）",
     "threshold": "HISTORY_MAX_ITEMS = 20",
     "source": "services/agent/consultation_voice.py llm_node",
     "test": "tests/inquiry/test_conversation_rules.py::R14"},
    {"id": "R-15", "name": "端点化 profile",
     "desc": "真机默认 phone-balanced-v1：vad_silence 0.40 / endpoint 0.30~1.5 / interruption_min 0.65",
     "threshold": "ENDPOINTING_PROFILES['phone-balanced-v1']",
     "source": "services/agent/turn_profile.py（数据迁入 rules.ENDPOINTING_PROFILES）",
     "test": "tests/inquiry/test_conversation_rules.py::R15"},
    {"id": "R-16", "name": "LiveKit 打断门槛",
     "desc": "打断判定最少 2 词；误打断（回声碎片）1.2s 内自动恢复",
     "threshold": "INTERRUPTION_MIN_WORDS = 2 / FALSE_INTERRUPTION_TIMEOUT_S = 1.2",
     "source": "services/agent/agent.py entrypoint",
     "test": "tests/inquiry/test_conversation_rules.py::R16"},
    {"id": "R-17", "name": "告别兜底挂断",
     "desc": "AI 播出可听告别（≥2 轮后）→ 2.0s 内强制挂断，即使账本未满",
     "threshold": "FAREWELL_FORCE_CLOSE_S = 2.0s",
     "source": "services/agent/consultation_voice.py VoiceController.force_close_after_farewell",
     "test": "tests/inquiry/test_conversation_rules.py::R17"},
    {"id": "R-18", "name": "连喂转微信挂断延迟",
     "desc": "第 3 次连喂播完微信话术后 4.5s 挂断（给对方反应时间）",
     "threshold": "HELLO_HANGUP_FORCE_CLOSE_S = 4.5s",
     "source": "services/agent/consultation_voice.py llm_node canned 分支",
     "test": "tests/inquiry/test_conversation_rules.py::R04"},
    {"id": "R-19", "name": "收尾预留窗口",
     "desc": "电话剩余时长截止前预留收尾余量，到点注入收尾指令",
     "threshold": "WRAPUP_MARGIN_S = 40s",
     "source": "services/agent/consultation_voice.py VoiceController.WRAPUP_MARGIN",
     "test": "tests/inquiry/test_conversation_rules.py::R19"},
    {"id": "R-20", "name": "单条文本记录上限",
     "desc": "journal 事件与生成文本单条截断 8000 字，防单条事件超库限制",
     "threshold": "TRANSCRIPT_MAX_CHARS = 8000",
     "source": "services/agent/consultation_voice.py VoiceJournal.emit / llm_node",
     "test": "tests/inquiry/test_conversation_rules.py::R20"},
]

assert len(RULES) == 20, f"规则清单必须恰好 20 条，当前 {len(RULES)}"


# ─────────────────────────────────────────────────────────────────────────────
# 回合策略逻辑（自 services/inquiry/phone_agent/turn_policy.py 原样迁入）
# ─────────────────────────────────────────────────────────────────────────────

_BACKCHANNEL_RE = re.compile(r"^[喂嗯啊哦嘿欸诶哈呀呃]{1,4}[\s。！!？?~～，,]*$")
# R5：已开场后对方单说「嗯。」「啊。」「呃。」属于思考/应和口癖，不是线路试探。
_POST_OPENING_THINKING_ACK_RE = re.compile(r"^[嗯啊呃哦噢]{1,2}[\s。！!？?~～，,]*$")
_HELLO_CALLOUT_RE = re.compile(
    r"^(?:[喂哎诶嗯]+[\s，,。！!？?]*)+(?:你好|您好|在吗|听得到吗|能听到吗)?[\s，,。！!？?~～]*$"
)

# 兼容旧单测导出
HELLO_ECHO_REPLY = "哎，在的，您说。"

# R9 迭代：第 1/2 次纯「喂」的极短物理轻应（无业务内容的电话气口，非台词样本）。
HELLO_STEP1_REPLY = "哎，在的。"
HELLO_STEP2_REPLY = "哎，听得到，您说。"
HELLO_STEP3_WECHAT_HANGUP = "可能信号不太好，我用这个号加您微信聊哈，先挂啦。"
INTERRUPTED_TAG = "（被打断，后半句对方没听到）"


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


class HalloEchoGate:
    """兼容旧单测的轻量「喂喂喂」合并器。"""

    def __init__(self, quiet_window_s: float = 60.0, clock=time.monotonic):
        self._quiet = quiet_window_s
        self._clock = clock
        self._last_echo: float | None = None
        self._streak = 0

    def on_turn(self, text: str) -> str | None:
        if is_pure_backchannel(text):
            self._streak += 1
            now = self._clock()
            if self._streak > 1 and self._last_echo is not None and now - self._last_echo < self._quiet:
                self._last_echo = now
                return HELLO_ECHO_REPLY
            self._last_echo = now
            return None
        self._streak = 0
        self._last_echo = None
        return None


@dataclass
class TurnDecision:
    """代码级回合决策结果。"""

    canned_reply: str | None = None  # 非 None 时直接播报该句，跳过 LLM
    skip_turn: bool = False          # True 时静默跳过本轮（如已开场后对方只说「嗯。」）
    should_hangup: bool = False      # 播完后是否立即挂断（第 3 次喂转微信）
    boost_volume: bool = False       # 是否建议提高音量（第 2 次喂）
    interruption_directive: str | None = None  # 注入给 LLM 的打断恢复/让话指令
    hello_streak: int = 0
    interruption_streak: int = 0


class TurnPolicyEngine:
    """把「三级连喂阶梯」与「打断 1 补 2 让」写死在代码里的回合控制器。"""

    def __init__(
        self,
        *,
        buyer_short: str = "",
        biz_short: str = "",
        supplier_short: str = "",
        opening_line: str = "",
    ) -> None:
        self.buyer_short = buyer_short
        self.biz_short = biz_short
        self.supplier_short = supplier_short
        # R2 复盘改动 1：主叫开场状态机。接通后无论对方是否先说「喂」，
        # 都必须由我方主动完成「确认对方 + 自报家门 + 一句话来意」。
        # R8：零硬编码人设——buyer_short 由外部从 CallTaskSpec.buyer_identity 注入。
        self.opening_line = opening_line or self._default_opening_line()
        self.opening_delivered: bool = False
        self.hello_streak: int = 0
        self.interruption_streak: int = 0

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

    def evaluate_user_turn(self, user_text: str) -> TurnDecision:
        """根据用户最新一句话与当前打断计数，返回确定性回合策略。"""
        clean = (user_text or "").strip()

        # R2 复盘改动 1：未完成开场前，任何首声都不回「哎在在，您说。」——
        # 对方先说「喂」→ 立刻主动完成开场（0ms 固定句，不走 LLM）；
        # 对方第一句是实质内容（「哪位啊」「什么事」）→ 走 LLM 正常回复，
        # 但同样视为开场已完成（LLM 按提示词跳步自报家门）。
        if not self.opening_delivered:
            self.opening_delivered = True
            if is_hello_probe(clean):
                # R9：首声喂播开场也计入连喂计数（hello_streak=1）——否则对方
                # 连续喊喂永远累计不到 3 次，线路故障保护形同虚设。
                self.hello_streak = 1
                return TurnDecision(
                    canned_reply=self.opening_line,
                    hello_streak=1,
                    interruption_streak=self.interruption_streak,
                )

        # R5 修复：已开场后对方只说一声「嗯。」「啊。」「呃。」属于思考/听讲口癖，
        # 不应误触发「哎在的在的，能听到吧？」打断对方，静默等待对方说完即可。
        if is_post_opening_thinking_ack(clean):
            self.hello_streak = 0
            return TurnDecision(
                skip_turn=True,
                hello_streak=0,
                interruption_streak=self.interruption_streak,
            )

        if is_hello_probe(clean):
            self.hello_streak += 1
            # R9 迭代：第 1/2 次纯「喂」改用极短物理轻应——R8 基线实测交主脑
            # 自由接话会逐字重播完整开场白（逐字复读一票否决）；3~6 字轻应
            # 无业务内容、每次措辞不同，既不冷场也不复读。
            if self.hello_streak == 1:
                return TurnDecision(
                    canned_reply=HELLO_STEP1_REPLY,
                    hello_streak=1,
                    interruption_streak=self.interruption_streak,
                )
            if self.hello_streak == 2:
                return TurnDecision(
                    canned_reply=HELLO_STEP2_REPLY,
                    boost_volume=True,
                    hello_streak=2,
                    interruption_streak=self.interruption_streak,
                )
            return TurnDecision(
                canned_reply=HELLO_STEP3_WECHAT_HANGUP,
                should_hangup=True,
                hello_streak=self.hello_streak,
                interruption_streak=self.interruption_streak,
            )

        # 对方说了实质内容：清零连喂计数。R8 大减法——删除 R5/R7 的整段场景化
        # 强指令（没听清/套预算/自报公司等），LiveKit 历史里已有实际播出文本，
        # 高智商主脑天然看得懂；仅连续 ≥2 次被打断时给一句极轻提示。
        self.hello_streak = 0
        directive: str | None = None
        if self.interruption_streak >= 2:
            directive = "（提示：刚才连续两次话音重叠，本轮请简短回应并让对方先说完）"
        return TurnDecision(
            interruption_directive=directive,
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
