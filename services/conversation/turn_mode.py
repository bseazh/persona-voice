"""0ms 提及预算（DialogueBudget）：公司名与对标型号全称整通只说一次。

上下文收敛（context-facts-not-scripts，2026-12-22）：本模块原来的语义分流
（classify_turn_mode + 7 条正则 + respond_only/wechat_handoff 两段模板）已删——
「对方这句话像什么」的判断交主脑，代码只留非语义机制；逐轮禁词与句首禁词
也一并删除（实验证明它们永远晚一拍，只是把口头禅挤到下一个词）。

保留的只有一个纯函数：扫描历史里我方说过的话，算出公司名 / 型号全称是否已经
提过，触发时输出 ≤1 行提示，随【通话情况】一起注入。
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from services.conversation.de_robotize import strip_turn_read_tag


@dataclass(frozen=True)
class DialogueBudget:
    """通话级 0ms 提及预算快照（只盯「整通只说一次」的实体）。"""

    mentioned_buyer: bool = False
    mentioned_supplier: bool = False
    mentioned_model: bool = False

    def render_hint(self) -> str:
        """压缩为 ≤1 行的紧凑提示；无触发项时返回空串（零上下文膨胀）。"""
        mentioned: list[str] = []
        if self.mentioned_buyer or self.mentioned_supplier:
            mentioned.append("公司名")
        if self.mentioned_model:
            mentioned.append("型号全称")
        if not mentioned:
            return ""
        return f"【表达约束】已提过{'与'.join(mentioned)}，改用「我们/咱们/这款」勿再重复全称。"


def _short_buyer_name(identity: str) -> str:
    clean = re.sub(r"[（(][^）)]*[）)]", "", (identity or "")).strip()
    for suffix in (
        "机器人科技有限公司",
        "信息科技有限公司",
        "电子科技有限公司",
        "网络科技有限公司",
        "科技有限公司",
        "有限责任公司",
        "股份有限公司",
        "有限公司",
        "公司",
    ):
        if clean.endswith(suffix) and len(clean) > len(suffix) + 1:
            clean = clean[: -len(suffix)]
            break
    if clean.startswith("深圳市") and len(clean) > 4:
        clean = "深圳" + clean[3:]
    return clean


def _model_keywords(call_task: Any) -> list[str]:
    keys: list[str] = []
    if call_task is None:
        return keys
    for subj in getattr(call_task, "subjects", None) or []:
        for ref in getattr(subj, "reference_models", None) or []:
            if isinstance(ref, str) and len(ref.strip()) >= 4:
                keys.append(ref.strip())
                # 也提取纯型号段（如 "S7-1200"）
                m = re.search(r"[A-Za-z][A-Za-z0-9\-]{3,}", ref)
                if m:
                    keys.append(m.group(0))
        req = getattr(subj, "requirements", None) or {}
        if isinstance(req, dict):
            bm = req.get("benchmark_brand")
            if isinstance(bm, str) and len(bm.strip()) >= 4:
                keys.append(bm.strip())
    return list(dict.fromkeys(keys))


def compute_dialogue_budget(core: Any) -> DialogueBudget:
    """0ms 扫描 core.turns 历史 agent 轮次，计算公司名 / 型号全称是否已提过。"""
    turns = getattr(core, "turns", None) or []
    agent_texts: list[str] = []
    for role, raw in turns:
        if role != "agent":
            continue
        cleaned, _ = strip_turn_read_tag(raw or "")
        cleaned = cleaned.replace("（被打断，后半句对方没听到）", "").strip()
        if cleaned:
            agent_texts.append(cleaned)

    if not agent_texts:
        return DialogueBudget()

    call_task = getattr(core, "call_task", None)
    buyer_short = _short_buyer_name(getattr(call_task, "buyer_identity", "") or "") if call_task else ""
    supplier_name = getattr(getattr(call_task, "supplier", None), "name", "") or ""
    from services.conversation.prompt_builder import _brief_supplier

    supplier_short = _brief_supplier(supplier_name) if supplier_name else ""
    models = _model_keywords(call_task)

    joined = "\n".join(agent_texts)
    return DialogueBudget(
        mentioned_buyer=bool(buyer_short and len(buyer_short) >= 2 and buyer_short in joined),
        mentioned_supplier=bool(supplier_short and len(supplier_short) >= 2 and supplier_short in joined),
        mentioned_model=any(mk.lower() in joined.lower() for mk in models),
    )
