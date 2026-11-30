"""Background semantic GoalEvent extractors (real LLM + deterministic offline heuristic) (M3)."""
from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

import aiohttp
from pydantic import ValidationError

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.schemas import GoalEvent, GoalEventType

EXTRACTOR_SYSTEM_PROMPT = """你是商业询价通话的后台语义事件提取器。
根据当前目标账本和最近对话，只提取供应商最新一轮发言中**明确说出**的事实，输出 JSON：
{"events": [ ... ]}

允许的 event_type（仅限 6 种）：
- FIELD_OBSERVED：完整给出某字段信息（必须带非空 evidence，必须是对方原话片段）
- FIELD_PARTIAL：只给了一半信息（如报了价格没说是否含税、只说“三天”没说起算日），须填 missing_detail
- FIELD_DEFERRED：对方表示需要查库房/问同事/稍后回复，须填 missing_detail
- OFFER_ADDED：对方主动推荐计划外替代型号（如 5080），填 offer_id="alt_1", alt_label="型号名"
- NOT_MATCHED：对方明确表示不做此业务（如只卖不租、纯云算力）
- CALL_REJECTED：对方打错了或明确拒绝沟通

硬规则：
1. 每条事件必须带 evidence（对方原话片段，严禁编造）。
2. 如果对方说“4090没有现货”，这是 FIELD_OBSERVED（field_id="stock_status", value="out_of_stock"），不是没问到。
3. 如果最新发言没有任何业务事实进展，输出 {"events": []}。
"""


class EventExtractor(Protocol):
    async def extract(
        self,
        ledger: GoalLedger,
        turns: list[tuple[str, str]],
        turn_id: int,
    ) -> list[GoalEvent]: ...


class OpenAICompatibleExtractor:
    """Real LLM semantic event extractor with Pydantic validation & 1-shot retry (instructor style)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 18.0,
    ) -> None:
        self.base_url = (base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")).rstrip("/")
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or ""
        self.model = model or os.getenv("LLM_MODEL", "qwen-flash")
        self.timeout_seconds = timeout_seconds

    def _build_user_payload(self, ledger: GoalLedger, turns: list[tuple[str, str]], turn_id: int) -> str:
        goals_brief = [
            {
                "offer_id": g.offer_id,
                "field_id": g.field_id,
                "dimension_key": g.dimension_key,
                "label": g.label,
                "status": g.status.value,
                "completion_hint": g.completion_hint,
            }
            for g in ledger.goals.values()
        ]
        recent = "\n".join(f"{role}: {text}" for role, text in turns[-6:])
        return (
            f"当前 turn_id={turn_id}\n"
            f"当前账本目标列表：{json.dumps(goals_brief, ensure_ascii=False)}\n\n"
            f"最近对话：\n{recent}\n\n"
            "请提取供应商最后一句话对应的 GoalEvent JSON："
        )

    async def extract(
        self,
        ledger: GoalLedger,
        turns: list[tuple[str, str]],
        turn_id: int,
    ) -> list[GoalEvent]:
        if not self.api_key:
            raise RuntimeError("extractor_api_key_missing")
        messages: list[dict[str, str]] = [
            {"role": "system", "content": EXTRACTOR_SYSTEM_PROMPT},
            {"role": "user", "content": self._build_user_payload(ledger, turns, turn_id)},
        ]
        async with aiohttp.ClientSession() as http:
            for attempt in range(2):
                async with http.post(
                    f"{self.base_url}/chat/completions",
                    json={
                        "model": self.model,
                        "messages": messages,
                        "response_format": {"type": "json_object"},
                        "temperature": 0.1,
                        "max_tokens": 900,
                    },
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                ) as resp:
                    if resp.status != 200:
                        raise RuntimeError(f"extractor_llm_status_{resp.status}")
                    body = await resp.json()
                raw_content = body["choices"][0]["message"]["content"]
                try:
                    parsed = json.loads(raw_content)
                    raw_events = parsed.get("events", []) if isinstance(parsed, dict) else []
                    validated: list[GoalEvent] = []
                    for item in raw_events:
                        if not isinstance(item, dict):
                            continue
                        item.setdefault("turn_id", turn_id)
                        validated.append(GoalEvent.model_validate(item))
                    return validated
                except (json.JSONDecodeError, ValidationError) as err:
                    if attempt == 1:
                        return []
                    messages.append({"role": "assistant", "content": raw_content})
                    messages.append(
                        {
                            "role": "user",
                            "content": f"校验失败：{err}。请修正后重新只输出合法 JSON。",
                        }
                    )
        return []


class HeuristicRuleExtractor:
    """Deterministic 0-token semantic extractor for offline L1 CI & walking-skeleton verification."""

    @staticmethod
    def _detect_offer_id(ledger: GoalLedger, text: str) -> str:
        if "5080" in text and "alt_1" in ledger.offer_labels:
            return "alt_1"
        if "4090" in text and "high_4090" in ledger.offer_labels:
            return "high_4090"
        if "4070" in text and "low_4070" in ledger.offer_labels:
            return "low_4070"
        if "37" in text or "空压机" in text:
            if "compressor_37kw" in ledger.offer_labels:
                return "compressor_37kw"
        if ledger.active_offer_id and ledger.active_offer_id != "supplier":
            return ledger.active_offer_id
        for oid in ledger.offer_labels:
            if oid != "supplier":
                return oid
        return "supplier"

    async def extract(
        self,
        ledger: GoalLedger,
        turns: list[tuple[str, str]],
        turn_id: int,
    ) -> list[GoalEvent]:
        if not turns:
            return []
        role, text = turns[-1]
        if role != "supplier":
            return []
        quote = text.strip()[:115]
        if not quote:
            return []

        events: list[GoalEvent] = []

        # 1. Cross-scenario supplier qualification (workstation rental & equipment purchase)
        if "rental_available" in ledger.field_specs:
            if any(k in text for k in ("能做", "可以租", "专做企业实体工作站租赁", "都能配", "有实体工作站租赁")):
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id="supplier",
                        field_id="rental_available",
                        value=True,
                        evidence=quote,
                    )
                )
        if "supply_available" in ledger.field_specs:
            if any(k in text for k in ("厂家直供", "有在售", "有37千瓦", "可以供货", "有现货")):
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id="supplier",
                        field_id="supply_available",
                        value=True,
                        evidence=quote,
                    )
                )

        # 2. Alternative offer (e.g. RTX 5080)
        if "5080" in text and "alt_1" not in ledger.offer_labels:
            events.append(
                GoalEvent(
                    event_type=GoalEventType.OFFER_ADDED,
                    turn_id=turn_id,
                    offer_id="alt_1",
                    alt_label="RTX 5080 整机",
                    evidence=quote,
                )
            )
            m_alt = re.search(r"5080[^\d]{0,16}(\d{3,5})", text)
            if m_alt:
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id="alt_1",
                        field_id="rental_price",
                        dimension_key="term_months=12",
                        value=int(m_alt.group(1)),
                        unit="CNY/月",
                        evidence=quote,
                    )
                )

        # 3. Deferred check (e.g. need to ask warehouse / reply later; ignore "报价单下午微信发您")
        is_written_quote_only = "报价单" in text and not any(k in text for k in ("库房", "调货", "查一下", "问一下", "问下"))
        if not is_written_quote_only and any(k in text for k in ("问下库房", "查下库房", "问库房", "下午", "微信发你", "晚点回复")):
            target_offer = self._detect_offer_id(ledger, text)
            if "4090" in text and "high_4090" in ledger.offer_labels:
                target_offer = "high_4090"
            if any(k in text for k in ("价格", "报价")) and "rental_price" in ledger.field_specs:
                for tm in (6, 12):
                    events.append(
                        GoalEvent(
                            event_type=GoalEventType.FIELD_DEFERRED,
                            turn_id=turn_id,
                            offer_id=target_offer,
                            field_id="rental_price",
                            dimension_key=f"term_months={tm}",
                            missing_detail="供应商需查库房后回复",
                            evidence=quote,
                        )
                    )
            if any(k in text for k in ("交期", "调货", "到货", "库房")) and "delivery_time" in ledger.field_specs:
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_DEFERRED,
                        turn_id=turn_id,
                        offer_id=target_offer,
                        field_id="delivery_time",
                        missing_detail="供应商需查库房后回复",
                        evidence=quote,
                    )
                )

        # 4. Configuration capability
        if any(k in text for k in ("都能配", "配齐", "128G", "万兆", "750瓦", "1100瓦", "七彩虹", "华硕")):
            offers_to_mark = []
            if "两档都能配" in text or ("4070" in text and "4090" in text):
                offers_to_mark = [oid for oid in ("low_4070", "high_4090") if oid in ledger.offer_labels]
            else:
                offers_to_mark = [self._detect_offer_id(ledger, text)]
            for oid in offers_to_mark:
                if ledger.get_goal(oid, "config_capability"):
                    events.append(
                        GoalEvent(
                            event_type=GoalEventType.FIELD_OBSERVED,
                            turn_id=turn_id,
                            offer_id=oid,
                            field_id="config_capability",
                            value=quote,
                            evidence=quote,
                        )
                    )

        # 5. Stock status (explicit out_of_stock vs in_stock)
        for oid, tag in (("low_4070", "4070"), ("high_4090", "4090")):
            if oid not in ledger.offer_labels:
                continue
            if re.search(rf"{tag}[^。；]{{0,12}}(没现货|没有现货|缺货|无现货)", text):
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id=oid,
                        field_id="stock_status",
                        value="out_of_stock",
                        evidence=quote,
                    )
                )
            elif re.search(rf"{tag}[^。；]{{0,16}}(有\d*台?(?:整机)?现货|现装|现货\d+台|有现货|九成新)", text):
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id=oid,
                        field_id="stock_status",
                        value="in_stock",
                        evidence=quote,
                    )
                )
        if not any(e.field_id == "stock_status" for e in events) and any(
            k in text for k in ("现货", "现装", "调货")
        ):
            oid = self._detect_offer_id(ledger, text)
            if ledger.get_goal(oid, "stock_status"):
                val = "out_of_stock" if any(k in text for k in ("没现货", "没有现货", "缺货")) else "in_stock"
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id=oid,
                        field_id="stock_status",
                        value=val,
                        evidence=quote,
                    )
                )

        # 6. Rental prices (supports 6m / 12m, partial tax-unknown -> tax-included correction)
        has_tax_info = any(k in text for k in ("含税", "专票", "普票", "不含税", "未税"))
        tax_included_flag = any(k in text for k in ("含税", "含13%", "开13%")) and not (
            "不含税" in text and "含税" not in text
        )
        # Check explicit 4070 / 4090 / generic price segments (isolate any 5080 alternative clause)
        primary_text = text.split("5080", 1)[0] if "5080" in text else text
        price_targets: list[tuple[str, str]] = []
        if "4070" in primary_text and "4090" in primary_text:
            idx4090 = primary_text.find("4090")
            idx4070 = primary_text.find("4070")
            if idx4070 < idx4090:
                price_targets = [("low_4070", primary_text[idx4070:idx4090]), ("high_4090", primary_text[idx4090:])]
            else:
                price_targets = [("high_4090", primary_text[idx4090:idx4070]), ("low_4070", primary_text[idx4070:])]
        elif primary_text.strip():
            price_targets = [(self._detect_offer_id(ledger, primary_text), primary_text)]

        for oid, seg in price_targets:
            if oid not in ledger.offer_labels or "rental_price" not in ledger.field_specs:
                continue
            m6 = re.search(r"(?:半年|六个月|6个月)[^\d]{0,12}(\d{3,5})", seg)
            m12 = re.search(r"(?:一年|十二个月|12个月)[^\d]{0,12}(\d{3,5})", seg)
            # Also support tax correction sentence like "800是未税，开13%专票含税904"
            m_corr = re.search(r"含税[^\d]{0,6}(\d{3,5})", seg)
            if m6:
                val6 = int(m_corr.group(1)) if (m_corr and "未税" in seg) else int(m6.group(1))
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED if (has_tax_info and tax_included_flag) else GoalEventType.FIELD_PARTIAL,
                        turn_id=turn_id,
                        offer_id=oid,
                        field_id="rental_price",
                        dimension_key="term_months=6",
                        value=val6,
                        unit="CNY/月",
                        missing_detail=None if (has_tax_info and tax_included_flag) else "未明确是否含税及开票类型",
                        evidence=quote,
                    )
                )
            elif m_corr and ("未税" in seg or "含税" in seg):
                # Tax correction on active partial 6m goal
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id=oid,
                        field_id="rental_price",
                        dimension_key="term_months=6",
                        value=int(m_corr.group(1)),
                        unit="CNY/月(含税)",
                        evidence=quote,
                    )
                )
            if m12:
                val12 = int(m12.group(1))
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED if (has_tax_info and tax_included_flag) else GoalEventType.FIELD_PARTIAL,
                        turn_id=turn_id,
                        offer_id=oid,
                        field_id="rental_price",
                        dimension_key="term_months=12",
                        value=val12,
                        unit="CNY/月",
                        missing_detail=None if (has_tax_info and tax_included_flag) else "未明确是否含税及开票类型",
                        evidence=quote,
                    )
                )

        # 7. Equipment purchase price (cross-scenario S12)
        if "unit_price_tax_included" in ledger.field_specs:
            m_unit = re.search(r"(\d{4,6})\s*元|(\d+(?:\.\d+)?)\s*万", text)
            if m_unit:
                price_val = int(m_unit.group(1)) if m_unit.group(1) else int(float(m_unit.group(2)) * 10000)
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id=self._detect_offer_id(ledger, text),
                        field_id="unit_price_tax_included",
                        value=price_val,
                        unit="CNY",
                        evidence=quote,
                    )
                )

        # 8. Extra fees & deposit
        if any(k in text for k in ("押金", "送装", "运费", "成色", "有效期", "提前退租")):
            offers_fee = (
                [oid for oid in ("low_4070", "high_4090") if oid in ledger.offer_labels]
                if ("押金" in text and ("低配" in text or "高配" in text or "都是" in text or "免运费" in text or "免费送装" in text))
                else [self._detect_offer_id(ledger, text)]
            )
            for oid in offers_fee:
                if ledger.get_goal(oid, "extra_fees_and_deposit"):
                    events.append(
                        GoalEvent(
                            event_type=GoalEventType.FIELD_OBSERVED,
                            turn_id=turn_id,
                            offer_id=oid,
                            field_id="extra_fees_and_deposit",
                            value=quote,
                            evidence=quote,
                        )
                    )

        # 9. Delivery time (handles ambiguous "三天" -> PARTIAL, clarified basis -> ANSWERED; ignore after-sales SLA)
        is_after_sales_only = any(k in text for k in ("备用机", "保修", "质保")) and not any(
            k in text for k in ("发货", "送到", "到场", "明天能到", "当天发")
        )
        if not is_after_sales_only and any(k in text for k in ("发货", "送到", "到场", "明天能到", "当天发", "天到", "三天", "工作日", "自然日", "装好")):
            has_basis = any(k in text for k in ("工作日", "自然日", "付款", "下单", "明天", "当天"))
            has_arrival = any(k in text for k in ("到场", "送到", "明天能到", "第二天到", "到深圳", "装好", "到东莞"))
            target_field = "delivery_lead_time" if "delivery_lead_time" in ledger.field_specs else "delivery_time"
            if target_field in ledger.field_specs:
                if ("低配" in text and "高配" in text) or ("两档" in text) or (
                    not any(k in text for k in ("4070", "4090", "低配", "高配", "5080"))
                    and "low_4070" in ledger.offer_labels
                ):
                    offers_deliv = [oid for oid in ("low_4070", "high_4090") if oid in ledger.offer_labels]
                else:
                    offers_deliv = [self._detect_offer_id(ledger, text)]
                for oid in offers_deliv:
                    if ledger.get_goal(oid, target_field):
                        if has_basis and has_arrival:
                            events.append(
                                GoalEvent(
                                    event_type=GoalEventType.FIELD_OBSERVED,
                                    turn_id=turn_id,
                                    offer_id=oid,
                                    field_id=target_field,
                                    value=quote,
                                    evidence=quote,
                                )
                            )
                        else:
                            events.append(
                                GoalEvent(
                                    event_type=GoalEventType.FIELD_PARTIAL,
                                    turn_id=turn_id,
                                    offer_id=oid,
                                    field_id=target_field,
                                    value=quote,
                                    missing_detail="需确认起算日、工作日还是自然日，以及是发货还是到现场时间",
                                    evidence=quote,
                                )
                            )

        # 10. After-sales & warranty
        if any(k in text for k in ("保修", "质保", "备用机", "上门", "停机", "售后")):
            target_field = "warranty_terms" if "warranty_terms" in ledger.field_specs else "after_sales"
            if target_field in ledger.field_specs:
                offers_as = (
                    [oid for oid in ("low_4070", "high_4090") if oid in ledger.offer_labels]
                    if "low_4070" in ledger.offer_labels
                    else [self._detect_offer_id(ledger, text)]
                )
                for oid in offers_as:
                    if ledger.get_goal(oid, target_field):
                        events.append(
                            GoalEvent(
                                event_type=GoalEventType.FIELD_OBSERVED,
                                turn_id=turn_id,
                                offer_id=oid,
                                field_id=target_field,
                                value=quote,
                                evidence=quote,
                            )
                        )

        # 11. Written quote & contact channel
        if any(k in text for k in ("微信", "邮箱", "报价单")) and "written_quote_contact" in ledger.field_specs:
            events.append(
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=turn_id,
                    offer_id="supplier",
                    field_id="written_quote_contact",
                    value=quote,
                    evidence=quote,
                )
            )
            ledger.reply_channel = quote

        return events
