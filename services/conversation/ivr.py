"""IVR / 400 总机自动按键导航状态机（0ms 纯 Python，零 LiveKit 依赖）。

负责：
1. 识别企业总机 / 400 按键语音菜单（单级、多级、查号拨0、拨分机号）；
2. 已知分机号（SupplierRef.extension）规则优先直接输出；
3. 守卫防死循环：合法字符白名单 [0-9*#]{1,8}、单通最多 5 次、同键同菜单不连按、
   连续 2 轮卡死或累计超过 45 秒自动熔断（ivr_no_human）；
4. 检测到真实人工应答后自动退出 IVR 静默态，恢复正常身份确认与询价。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import time

from services.conversation.de_robotize import char_bigram_jaccard

VALID_DTMF_RE = re.compile(r"^[0-9*#]{1,8}$")

# 典型中文企业总机 / 400 IVR 菜单语音特征
_IVR_PROMPT_RE = re.compile(
    r"(请按\s*[0-9零一二三四五六七八九\*#井星]|"
    r"请拨\s*[0-9零一二三四五六七八九\*#井星]|"
    r"按\s*[0-9零一二三四五六七八九]\s*(?:号|键|转|进入)?|"
    r"重听请按|返回上一级|语音导航|播分机|拨分机|分机号|输入分机|"
    r"查号请拨|查号，请拨|人工服务请按|转人工请按|"
    r"商务询价请按|技术咨询请按|产品报修请按|投诉与建议请按)"
)

_EXTENSION_PROMPT_RE = re.compile(r"(播分机|拨分机|分机号|输入分机|直拨分机)")
_SALES_MENU_RE = re.compile(
    r"(?:业务咨询|商务询价|商务咨询|购买(?:及|与)?(?:其他)?咨询|销售部|销售咨询|销售|采购|租赁|产品选型|产品咨询)"
    r"[^，。；\n]{0,8}?请?[按拨]\s*([0-9零一二三四五六七八九\*#])"
)
_OPERATOR_MENU_RE = re.compile(
    r"(?:人工服务|转人工|人工坐席|人工台|人工|总机|查号)"
    r"[^，。；\n]{0,8}?请?[按拨]\s*([0-9零一二三四五六七八九\*#])"
)

# 企业总机转接/排队过渡播报：处于 IVR 静默态时收到此类语音应继续静默等待，不得开口与播报对话。
_IVR_HOLD_RE = re.compile(
    r"(请稍候|请稍等|正在为您转接|正在转接|为您转接中|由总机为您服务|总机为您服务|"
    r"人工坐席忙|坐席全忙|电话正在接通)"
)

# 仅含非目标选项（技术/售后/报修/投诉/财务/人事/英文）的分段菜单识别
_NON_TARGET_MENU_RE = re.compile(
    r"(技术咨询|技术支持|售后服务|产品报修|报修|维修|投诉|建议|财务|人事|招聘|英文|English)"
)

# 对端 PBX 未检测到 DTMF 按键时的超时提示（用于触发单次通道回退 inband <-> rfc4733）
_IVR_KEY_TIMEOUT_RE = re.compile(
    r"(?:按键超时|未检测到按键|输入超时|您没有按键|没有收到您的按键)"
)

MAX_PRESSES = 5
MAX_STUCK_ROUNDS = 2
MAX_IVR_SECONDS = 45.0
PRESS_COOLDOWN_S = 3.0
SAME_MENU_JACCARD = 0.70
MAX_WAIT_NON_TARGET_CHUNKS = 2


def normalize_digits(raw: str | None) -> str:
    """清理空格与中文口语字（如「井号」→「#」「星号」→「*」「零」→「0」）。"""
    text = (raw or "").strip()
    replacements = (
        ("井号键", "#"), ("井号", "#"), ("井", "#"),
        ("星号键", "*"), ("星号", "*"), ("星", "*"),
        ("零", "0"), ("一", "1"), ("二", "2"), ("三", "3"), ("四", "4"),
        ("五", "5"), ("六", "6"), ("七", "7"), ("八", "8"), ("九", "9"),
        (" ", ""), ("-", ""),
    )
    for src, dst in replacements:
        text = text.replace(src, dst)
    return text


def is_ivr_prompt(text: str | None) -> bool:
    """判定对方本段语音是否属于自动按键菜单 / 总机语音导航。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_IVR_PROMPT_RE.search(clean))


def is_ivr_hold_announcement(text: str | None) -> bool:
    """判定对方本段语音是否属于总机转接/排队过渡播报（应继续静默等待）。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_IVR_HOLD_RE.search(clean))


def is_ivr_key_timeout(text: str | None) -> bool:
    """判定对方本段语音是否提示按键超时/未检测到按键。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_IVR_KEY_TIMEOUT_RE.search(clean))


def is_non_target_menu_only(text: str | None) -> bool:
    """判定对方本段 IVR 语音是否仅含非目标选项（无销售/人工/分机选项）。"""
    clean = (text or "").strip()
    if not clean or not is_ivr_prompt(clean):
        return False
    if _EXTENSION_PROMPT_RE.search(clean) or _SALES_MENU_RE.search(clean) or _OPERATOR_MENU_RE.search(clean):
        return False
    return bool(_NON_TARGET_MENU_RE.search(clean))


def should_listen_for_ivr(phone: str | None, extension: str | None = None) -> bool:
    """仅对 400 热线、区号座机（0 开头）或配置了分机号的号码启用首句静听，直拨手机保持 0s 接通即说。"""
    if extension and extension.strip():
        return True
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("86") and len(digits) > 10:
        digits = digits[2:]
    return digits.startswith("400") or digits.startswith("0") or digits in ("10086", "10010", "10000")


@dataclass
class IvrNavigator:
    known_extension: str | None = None
    max_presses: int = MAX_PRESSES
    max_stuck_rounds: int = MAX_STUCK_ROUNDS
    max_ivr_seconds: float = MAX_IVR_SECONDS
    press_cooldown_s: float = PRESS_COOLDOWN_S

    active: bool = False
    started_at: float | None = None
    last_press_at: float | None = None
    press_count: int = 0
    last_digits: str | None = None
    last_menu_text: str = ""
    stuck_rounds: int = 0
    waited_non_target_chunks: int = 0
    fallback_used: bool = False
    history: list[dict] = field(default_factory=list)

    def note_menu_heard(self, menu_text: str, *, now: float | None = None) -> tuple[bool, str | None]:
        """记录听到 IVR 菜单。若处于 IVR 阶段超 45s 返回 (False, 'ivr_timeout')。"""
        ts = time.monotonic() if now is None else now
        if not self.active:
            self.active = True
            self.started_at = ts
        if self.started_at is not None and (ts - self.started_at) > self.max_ivr_seconds:
            return False, "ivr_timeout"
        return True, None

    def in_cooldown(self, *, now: float | None = None) -> bool:
        """刚发完按键后的静默冷却窗：忽略 ASR 切碎的同句菜单尾段，避免 1 秒内连按两键。"""
        if self.last_press_at is None or self.press_cooldown_s <= 0:
            return False
        ts = time.monotonic() if now is None else now
        return (ts - self.last_press_at) < self.press_cooldown_s

    def rule_digits(self, menu_text: str) -> tuple[str, str] | None:
        """规则优先直拨（0ms 静默发键，不进 LLM）：
        1) 已知分机号 + 听到「拨分机号」提示；
        2) 明确商务/销售/业务咨询菜单选项；
        3) 无销售选项时，明确转人工/总机/查号菜单选项。
        """
        text = menu_text or ""
        if self.known_extension and _EXTENSION_PROMPT_RE.search(text):
            digits = normalize_digits(self.known_extension)
            if VALID_DTMF_RE.fullmatch(digits) and self.last_digits != digits:
                return digits, "known_extension"
        for pattern, reason in ((_SALES_MENU_RE, "rule_sales_menu"), (_OPERATOR_MENU_RE, "rule_operator_menu")):
            match = pattern.search(text)
            if match:
                digits = normalize_digits(match.group(1))
                if VALID_DTMF_RE.fullmatch(digits):
                    return digits, reason
        return None

    def should_wait_for_more_menu(self, menu_text: str) -> bool:
        """分段播报的 IVR 菜单首段仅为非目标选项时先静默等下一段，最多等 2 段防死等。"""
        if self.rule_digits(menu_text) is not None:
            return False
        if not is_non_target_menu_only(menu_text):
            return False
        if self.waited_non_target_chunks >= MAX_WAIT_NON_TARGET_CHUNKS:
            return False
        self.waited_non_target_chunks += 1
        return True

    def validate_and_record(
        self,
        raw_digits: str,
        menu_text: str = "",
        *,
        reason: str = "",
        now: float | None = None,
    ) -> tuple[bool, str]:
        """校验按键合法性与防死循环守卫。通过返回 (True, normalized_digits)，拦截返回 (False, abort_reason)。"""
        ts = time.monotonic() if now is None else now
        digits = normalize_digits(raw_digits)
        if not VALID_DTMF_RE.fullmatch(digits):
            return False, f"invalid_digits:{raw_digits!r}"

        if self.started_at is None:
            self.started_at = ts
        self.active = True

        if (ts - self.started_at) > self.max_ivr_seconds:
            return False, "ivr_timeout"

        if self.press_count >= self.max_presses:
            return False, "ivr_max_presses"

        same_menu = bool(
            self.last_menu_text
            and menu_text
            and char_bigram_jaccard(self.last_menu_text, menu_text) >= SAME_MENU_JACCARD
        )
        if same_menu:
            self.stuck_rounds += 1
        else:
            self.stuck_rounds = 0

        if self.last_digits == digits and same_menu:
            return False, "ivr_same_key_loop"

        if self.stuck_rounds >= self.max_stuck_rounds:
            return False, "ivr_stuck_menu"

        self.press_count += 1
        self.last_digits = digits
        self.last_press_at = ts
        self.waited_non_target_chunks = 0
        if menu_text:
            self.last_menu_text = menu_text
        self.history.append({
            "digits": digits,
            "reason": reason,
            "press_count": self.press_count,
        })
        return True, digits

    def alternate_dtmf_mode(self, current_mode: str) -> str | None:
        """按键超时后切换另一条 DTMF 通道（inband <-> rfc4733），每段 IVR 最多回退一次。"""
        if self.fallback_used:
            return None
        self.fallback_used = True
        return "rfc4733" if current_mode == "inband" else "inband"

    def on_human_turn(self, text: str | None) -> bool:
        """非 IVR 语音到达时退出 IVR 静默态，返回是否刚刚完成切换。"""
        if not self.active:
            return False
        if is_ivr_prompt(text) or is_ivr_hold_announcement(text) or is_ivr_key_timeout(text):
            return False
        self.active = False
        self.started_at = None
        self.stuck_rounds = 0
        self.last_menu_text = ""
        self.last_digits = None
        self.last_press_at = None
        self.waited_non_target_chunks = 0
        self.fallback_used = False
        return True

    def ivr_system_message(self, menu_text: str) -> str:
        """IVR 态下注入主脑的极简系统提示（以【通话情况】开头，原位替换旧消息）。"""
        ext_hint = f"已知分机号：{self.known_extension}。" if self.known_extension else ""
        prev_hint = (
            f"已按过：{','.join(h['digits'] for h in self.history)}（剩余 {self.max_presses - self.press_count} 次）。"
            if self.history
            else ""
        )
        return (
            "【通话情况】\n"
            f"本轮模式：IVR 语音菜单导航（静默按键）。{ext_hint}{prev_hint}\n"
            "对方当前是自动语音菜单，不要开口跟机器说话！\n"
            "请按优先级选择并只调用 send_dtmf(digits, reason)：\n"
            "1) 商务询价 / 销售 / 产品选型优先；\n"
            "2) 若无销售选项，选人工服务 / 总机 / 查号（通常为 0）；\n"
            "3) 若确认没有任何按键或纯通知录音无人工，调用 end_call(reason='ivr_no_human')。\n"
            f"当前菜单语音：「{(menu_text or '')[:120]}」"
        )
