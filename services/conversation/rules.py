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
import os
import re
import time

# ─────────────────────────────────────────────────────────────────────────────
# 阈值常量（RULES 清单的机器可读形态；消费方从这里 import，禁止再写死字面量）
# ─────────────────────────────────────────────────────────────────────────────

# R-13 Wait-for-Hello 开场窗口：对方先开口则 AI 不抢话（agent.py HELLO_WINDOW_SECONDS 默认）。
# 历史：wait_for_hello 库内兜底默认曾是 2.0s，与 agent 实际用的 1.2s 漂移；已统一为 1.2s。
# 2026-12-12 提出人真机反馈「接通后等得久」→ 缩到 0.6s（仍保留「对方先说喂不抢话」的防撞车保护）。
WAIT_FOR_HELLO_WINDOW_S = 0.6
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
# 主脑主导对话总开关（brain-led 第 1 步，A7：环境变量、默认 0；放 rules 是因为
# 它是 conversation 里最底层的模块——context / turn / ledger 护栏都要读它）
# ─────────────────────────────────────────────────────────────────────────────


def brain_led_enabled() -> bool:
    """VOICE_BRAIN_LED=1 时对话层换主脑主导的新行为；默认关、关着与今天逐字相同。"""
    return os.getenv("VOICE_BRAIN_LED", "0").strip().lower() in ("1", "true", "yes")


# 开关打开后的 prompt_version（A7/D8：改前改后的电话靠它在 voice.benchmark_config 里分开算）
BRAIN_LED_PROMPT_VERSION = "brain-led-v1"

# ─────────────────────────────────────────────────────────────────────────────
# 规则清单（Phase 3：20 条合并为 10 条；brain-led 第 1 步起按开关打开后的样子记：
# R-04「连续被打断让话」由档案的 on=interrupted 准则承担，从清单移除，10 条变 9 条）
# ─────────────────────────────────────────────────────────────────────────────

RULES: list[dict] = [
    {"id": "R-01", "name": "主叫开场前置", "merged_from": ["R-01"],
     "desc": "未完成开场前对方首声「喂」→ 0ms 播 opening_line，不走 LLM，不回「哎在在」",
     "threshold": "opening_delivered=False 时的首个 hello_probe",
     "source": "services/conversation/rules.py TurnPolicyEngine.evaluate_user_turn",
     "test": "tests/inquiry/test_conversation_rules.py::R01"},
    {"id": "R-02", "name": "线路保护（三级连喂阶梯与转微信挂断）", "merged_from": ["R-02", "R-03", "R-04", "R-18"],
     "desc": "【N1 改名】第 1 次纯「喂」固定轻应；第 2 次轻应并提音量 ×1.25（上限 2.0）；第 3 次播微信安全话术后 4.5s 内挂断。"
             "它保护的是线路通不通，不是对话策略",
     "threshold": "hello_streak 1 / 2 / ≥3；HELLO_HANGUP_FORCE_CLOSE_S = 4.5s",
     "source": "services/conversation/rules.py TurnPolicyEngine.evaluate_user_turn",
     "test": "tests/inquiry/test_conversation_rules.py::R02 / R03 / R04"},
    {"id": "R-03", "name": "思考口癖静默跳过", "merged_from": ["R-05"],
     "desc": "已开场后对方只说「嗯。」「啊。」「呃。」→ skip_turn，0ms 空回复等待对方说完"
             "（第 1 步先保留；第 2 步轻应不打断上线后由「回给提出人」第 2 条定去留）",
     "threshold": "纯 [嗯啊呃哦噢] 1~2 字 + 标点",
     "source": "services/conversation/rules.py is_post_opening_thinking_ack",
     "test": "tests/inquiry/test_conversation_rules.py::R05"},
    {"id": "R-05", "name": "短话轮跳过记账提取", "merged_from": ["R-07"],
     "desc": "≤4 字且不含数字的本轮没有可记账事实，跳过 LLM 提取",
     "threshold": "len<=4 且无数字",
     "source": "services/conversation/rules.py should_skip_extraction",
     "test": "tests/inquiry/test_conversation_rules.py::R07"},
    {"id": "R-06", "name": "静音看门狗与垫音资格", "merged_from": ["R-08", "R-09", "R-10", "R-11", "R-12"],
     "desc": "文字垫音：首字超 1.0s 先垫一句、整通最多 2 次、对方话 ≥4 字才垫；"
             "音频微垫音：0.18s 竞态窗口、硬顶 420ms（尾部 20ms 淡出）、≥3 字有资格、≥10 字归 long 分类；"
             "静音看门狗（2.4 新并入本条，不新增条目）：双方都不出声时 打断后 1.5s 主脑接话（on=silent）、"
             "6s 垫一声、8s 问「还在吗」（整通问句最多 2 次）→ 没人应收尾；任何一方开口计时即清零；"
             "看门狗让主脑开口的那一轮不走回合策略（对方没有新发言，事件记 proactive_*）",
     "threshold": "TEXT_FILLER_TIMEOUT_S=1.0 / TEXT_FILLER_MAX_PER_CALL=2 / TEXT_FILLER_MIN_USER_CHARS=4 / "
                  "TURN_FILLER_MIN_CHARS=3 / AUDIO_FILLER_DELAY_S=0.18 / AUDIO_FILLER_MAX_MS=420 / "
                  "AUDIO_FILLER_LONG_MIN_CHARS=10 / "
                  "WATCHDOG resume=1.5s filler=6s check=8s recheck=8s max_checks=2 / "
                  "WATCHDOG_POLL_S=0.25 / WATCHDOG_GIVEUP_CLOSE_S=30",
     "source": "services/agent/consultation_voice.py llm_node；services/agent/filler_audio.py；"
               "services/agent/silence_watchdog.py + VoiceController._watchdog_loop",
     "test": "tests/inquiry/test_conversation_rules.py::R08 / R09 / R10 / R11 / R12；"
             "tests/inquiry/test_silence_watchdog.py；tests/inquiry/test_silence_watchdog_glue.py"},
    {"id": "R-07", "name": "Wait-for-Hello 开场窗口", "merged_from": ["R-13"],
     "desc": "接通后先给对方窗口期说「喂」，对方先开口 AI 不抢话"
             "（2026-12-12 提出人真机反馈接通等待偏久，窗口 1.2s→0.6s）",
     "threshold": "WAIT_FOR_HELLO_WINDOW_S = 0.6s",
     "source": "services/agent/agent.py entrypoint / services/agent/wait_for_hello.py",
     "test": "tests/inquiry/test_conversation_rules.py::R13"},
    {"id": "R-08", "name": "端点化 profile 与打断门槛", "merged_from": ["R-06", "R-15", "R-16"],
     "desc": "真机默认 phone-balanced-v1：vad_silence 0.40 / endpoint 0.30~1.5 / interruption_min 0.65；"
             "打断判定最少 2 词，误打断（回声碎片）1.2s 内自动恢复。"
             "原 R-04「连续被打断让话」（merged 的原 R-06）开关打开时由档案的 on=interrupted 准则承担，不再注入代码指令",
     "threshold": "ENDPOINTING_PROFILES['phone-balanced-v1']；INTERRUPTION_MIN_WORDS=2 / FALSE_INTERRUPTION_TIMEOUT_S=1.2",
     "source": "services/agent/turn_profile.py（数据迁入 rules.ENDPOINTING_PROFILES）；services/agent/agent.py",
     "test": "tests/inquiry/test_conversation_rules.py::R15 / R16"},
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
    # 状态转发（M2）：接了 call_state 就读写那边，没接用本地兜底。
    @property
    def call_state(self):
        return self._call_state

    @call_state.setter
    def call_state(self, value) -> None:
        # 绑定时把本地兜底里已有的状态一次性搬过去（绑定常常发生在置位之后）。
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
        # buyer-talk 5.2（M2）：三个状态字段挪到 CallState（core.call_state）；
        # 没接 call_state 的旧调用方（含旧 llm_node）走本地兜底，行为不变。
        self._local_opening_delivered: bool = False
        self._local_hello_streak: int = 0
        self._local_interruption_streak: int = 0
        self._call_state = None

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
        # brain-led（1.7）：开关打开时这条代码指令不再生效，由档案的
        # on=interrupted 准则承担（带「你上一句只说到…」）；开关关着保持原样。
        self.hello_streak = 0
        directive: str | None = None
        if self.interruption_streak >= 2 and not brain_led_enabled():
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
