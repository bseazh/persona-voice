"""0ms 机器人腔实时口语替换 + 跨通话口头禅频次统计（去 AI 味双保险）。

设计原则：
1. 通话热路径绝不二次调用 LLM 重写（避免 +500ms 时延），只做 <0.1ms 确定性口语替换；
2. 每次命中机器人腔词表或重复句首口头禅时，异步/落盘统计到 data/phrase-freq.json，
   用于离线复盘与 30 题难场景回归集打分。
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_FREQ_PATH = ROOT / "data" / "phrase-freq.json"

# (pattern, replacement, tag_name) —— 按先后顺序执行，保证自然口语且不破坏原意
ROBOTIC_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"您好[，,\s]*请问这边是"), "喂您好，是", "请问这边是"),
    (re.compile(r"请问这边是"), "是", "请问这边是"),
    (re.compile(r"请问你们这边是"), "是", "请问你们这边是"),
    (re.compile(r"我这边是"), "我是", "我这边是"),
    (re.compile(r"请问贵司|贵司|贵公司"), "你们这边", "贵司"),
    (re.compile(r"请问还有什么可以帮您[的吗？?。！!]*"), "", "客服反问腔"),
    (re.compile(r"好[的]?[，,\s]*我记一下[。，,\s]*"), "行，", "好我记一下"),
    (re.compile(r"烦请告知"), "麻烦说下", "烦请告知"),
    (re.compile(r"烦请您|烦请"), "麻烦", "烦请"),
    (re.compile(r"针对([^，。！？]{1,12})[，,]"), r"\1这块，", "针对"),
    (re.compile(r"以便进行后续|以便后续"), "方便后面", "以便后续"),
    (re.compile(r"请问您是否方便|请问现在方便"), "现在方便", "请问是否方便"),
    (re.compile(r"智能询价助手"), "采购小陈", "自爆机器头衔"),
)

# 仅检测不盲目硬替的书面腔词（用于回归打分与跨通频次告警）
DETECT_ONLY_WORDS: tuple[str, ...] = (
    "首先",
    "其次",
    "此外",
    "综上所述",
    "总之",
    "进行确认",
    "相关事宜",
    "祝您生活愉快",
)


def de_robotize_text(text: str) -> tuple[str, list[str]]:
    """0ms 替换机器人腔短语，返回 (口语化后文本, 命中的标签列表)。"""
    if not text:
        return text, []
    out = text
    hits: list[str] = []
    for pattern, repl, tag in ROBOTIC_RULES:
        if pattern.search(out):
            out = pattern.sub(repl, out)
            hits.append(tag)
    for word in DETECT_ONLY_WORDS:
        if word in out:
            hits.append(word)
    # 清理替换可能留下的多余标点
    out = re.sub(r"[，,]{2,}", "，", out).strip()
    return out, hits


# 流式替换用的触发词：这些字符串是机器人腔规则的开头，跨 chunk 截断时需暂扣尾巴。
_STREAM_TRIGGERS: tuple[str, ...] = (
    "您好，请问这边是",
    "请问这边是",
    "请问你们这边是",
    "我这边是",
    "请问还有什么可以帮您",
    "好我记一下",
    "烦请",
    "针对",
    "以便",
    "智能询价助手",
)


def holdback_length(text: str) -> int:
    """流式安全刷新点：返回需要暂扣的尾部长度（最长触发词前缀）。

    只在尾部可能被截断成半条机器人腔规则时暂扣，其余情况返回 0——不引入额外时延。
    只暂扣长度 ≥4 的前缀：像「您好」这种过短前缀几乎不可能是被截断的规则，
    扣住反而会把「您好，」和后面的句子黏成一片，改变流式分片。
    """
    best = 0
    for trigger in _STREAM_TRIGGERS:
        for k in range(4, len(trigger)):
            if text.endswith(trigger[:k]):
                best = max(best, k)
    return best


def detect_robotic_hits(text: str) -> list[str]:
    """只检测不修改（用于评估原始 LLM 输出的机器人腔命中数）。"""
    if not text:
        return []
    hits: list[str] = []
    for pattern, _, tag in ROBOTIC_RULES:
        if pattern.search(text):
            hits.append(tag)
    for word in DETECT_ONLY_WORDS:
        if word in text:
            hits.append(word)
    return hits


def char_bigram_jaccard(a: str, b: str) -> float:
    """相邻两轮 AI 回复的字符二元组重合度（衡量自我复读）。"""
    clean_a = re.sub(r"\s+|[^\w\u4e00-\u9fff]", "", a or "")
    clean_b = re.sub(r"\s+|[^\w\u4e00-\u9fff]", "", b or "")
    if len(clean_a) < 2 or len(clean_b) < 2:
        return 0.0
    set_a = {clean_a[i : i + 2] for i in range(len(clean_a) - 1)}
    set_b = {clean_b[i : i + 2] for i in range(len(clean_b) - 1)}
    union = set_a | set_b
    return round(len(set_a & set_b) / len(union), 3) if union else 0.0


class PhraseFrequencyTracker:
    """跨通话统计高频机器人腔与固定句首口头禅（落盘 JSON）。"""

    def __init__(self, path: Path = DEFAULT_FREQ_PATH) -> None:
        self.path = path

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"total_turns": 0, "robotic_hits": {}, "openers_4char": {}}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {"total_turns": 0, "robotic_hits": {}, "openers_4char": {}}

    def record_turn(self, raw_text: str, hits: list[str] | None = None) -> None:
        clean = re.sub(r"^\s+", "", raw_text or "")
        if not clean:
            return
        data = self._load()
        data["total_turns"] = int(data.get("total_turns", 0)) + 1
        found = hits if hits is not None else detect_robotic_hits(clean)
        rh = data.setdefault("robotic_hits", {})
        for h in found:
            rh[h] = int(rh.get(h, 0)) + 1
        opener = re.sub(r"[^\w\u4e00-\u9fff]", "", clean)[:4]
        if len(opener) >= 3:
            op = data.setdefault("openers_4char", {})
            op[opener] = int(op.get(opener, 0)) + 1
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
