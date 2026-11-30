"""Background semantic GoalEvent extractors (real LLM + deterministic offline heuristic) (M3)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any, Protocol

import aiohttp
from pydantic import ValidationError

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.schemas import GoalEvent, GoalEventType

DASHSCOPE_COMPAT_MODE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com/v1"


def resolve_llm_endpoint(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> tuple[str, str, str]:
    """Resolve (base_url, api_key, model) so the provider key matches the provider endpoint.

    Priority: explicit args > model-name inference > env defaults. Prevents the classic
    mismatch of sending a DASHSCOPE key to the DeepSeek endpoint (401) or vice versa.
    """
    resolved_model = (model or os.getenv("LLM_MODEL") or "qwen-flash").strip()
    dash_key = os.getenv("DASHSCOPE_API_KEY", "")
    ds_key = os.getenv("DEEPSEEK_API_KEY", "")
    if resolved_model.startswith("qwen"):
        resolved_url = base_url or os.getenv("DASHSCOPE_BASE_URL", DASHSCOPE_COMPAT_MODE_BASE_URL)
        resolved_key = api_key or dash_key or ds_key
    elif resolved_model.startswith("deepseek"):
        resolved_url = base_url or os.getenv("DEEPSEEK_BASE_URL", DEEPSEEK_DEFAULT_BASE_URL)
        resolved_key = api_key or ds_key or dash_key
    else:
        resolved_url = base_url or os.getenv("DEEPSEEK_BASE_URL", DEEPSEEK_DEFAULT_BASE_URL)
        resolved_key = api_key or dash_key or ds_key
    return resolved_url.rstrip("/"), resolved_key, resolved_model


def parse_llm_events_json(raw_content: str) -> list[Any]:
    """Tolerant JSON parsing: strip markdown fences / prose, return the events list."""
    text = (raw_content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise
        parsed = json.loads(text[start : end + 1])
    if isinstance(parsed, dict):
        return parsed.get("events", [])
    if isinstance(parsed, list):
        return parsed
    return []


def _coerce_numeric_value(event_item: dict) -> None:
    """LLMs often emit prices as JSON strings ("48000"); downstream verifier requires int/float."""
    value = event_item.get("value")
    if isinstance(value, str):
        stripped = value.strip().replace(",", "")
        if stripped.isdigit():
            event_item["value"] = int(stripped)
        else:
            try:
                event_item["value"] = float(stripped)
            except ValueError:
                return


EXTRACTOR_SYSTEM_PROMPT = """你是商业询价通话的后台语义事件提取器。只依据供应商（supplier）最新一轮发言中明确说出的事实，输出 JSON：{"events": [ ... ]}

【输出契约】
- 只输出一个 JSON 对象，形如 {"events": [...]}；最新发言没有任何业务事实进展时输出 {"events": []}。
- 每条事件必须包含 event_type、offer_id、evidence；字段事件还必须包含 field_id。
- 数值类 value 一律填纯数字（如 904），单位放 unit（如 "CNY/月"）。

【允许的 event_type（仅 6 种）】
1. FIELD_OBSERVED：完整给出某字段信息。
2. FIELD_PARTIAL：只给了一半信息（如报了价没说是否含税、只说"三天"没说起算日），须填 missing_detail。
3. FIELD_DEFERRED：对方表示需要查库房/问同事/稍后回复，须填 missing_detail。
4. OFFER_ADDED：对方主动推荐计划外替代型号（如 5080），填 offer_id="alt_1"、alt_label="型号名"。
5. NOT_MATCHED：对方明确表示不做此业务（如只做云算力、只卖不租）。
6. CALL_REJECTED：对方打错了或明确拒绝沟通；错号必须填 is_wrong_number=true（如"你打错了"），单纯拒绝填 false 或省略（如"别再打了"）。

【ID 对齐（最重要，违反会被静默丢弃）】
- offer_id、field_id、dimension_key 必须从「当前账本目标列表」逐字复制；列表中不存在的 offer_id/field_id/dimension_key 组合不要输出。
- 同一字段有多个 dimension_key（如 term_months=6 与 term_months=12）且对方都报了价时，每个期限各输出一条事件，dimension_key 分别照抄列表原值。
- 供应商级资质字段（offer_id="supplier"，如能否做该业务）出现在列表里时：对方确认能做 → FIELD_OBSERVED 且 value 必须显式填布尔 true（不能省略、不能填 null）；明确不做 → NOT_MATCHED 事件（不是 FIELD_OBSERVED）。
- 替代型号：同一批事件里先输出 OFFER_ADDED（offer_id="alt_1"），紧随其后输出该型号的字段事件，offer_id 一律用 "alt_1"。

【关键判断规则】
- stock_status 的 value 只能是字符串 "in_stock" 或 "out_of_stock"（库存数量说进 evidence，不放 value）："4090没有现货/没现货" → value="out_of_stock"；"有N台现货/有现货/现装" → value="in_stock"。
- 报了价格但没说是否含税 → FIELD_PARTIAL，missing_detail="未明确是否含税及开票类型"；之后对方用"含税/专票"补全或修正（如"800是未税，含税904"）→ 输出 FIELD_OBSERVED，value 填最终含税价。
- "我得问下库房/下午回复价格" → FIELD_DEFERRED，missing_detail 填待确认内容（如"价格与交期待查库房后回复"）。
- 只说"下单后三天"没说起算日与是否到现场 → FIELD_PARTIAL（value 放原句）；后续对方补充明确起算日和送达地点（如"从收到付款起算，3个工作日送到深圳现场"）→ 必须升级为 FIELD_OBSERVED，value 放这句完整澄清原话，覆盖之前的 PARTIAL。
- 一句话里含多个型号、多个字段、多个期限：拆成多条事件逐条输出，每条独立带 evidence。
- 泛指适用（没点名具体型号的交期/押金/售后/配送等，对多档报价通用）时：对列表中每个非替代报价对象各输出一条相同内容的事件；点名了具体型号则只输出该型号。
- 同一对象的同一字段有多项信息（如"押金1000，免运费"）合并为一条事件，value 放完整原句，不要拆成多条互相覆盖。
- 保修三年、上门服务、备用机等售后承诺 → FIELD_OBSERVED, field_id 照抄列表（warranty_terms 或 after_sales）。
- 押金/运费/送装/成色/报价有效期等附加条件 → FIELD_OBSERVED, field_id 照抄列表（extra_fees_and_deposit）。

【证据红线（0 幻觉容忍）】
- evidence 必须是对方原话的**连续片段**：保持词序原样，只能截断，不能重排、概括、改写、跨句拼接。
- 反例：对方说"含税单价48000元一台，包安装调试"，evidence="48000元一台，含税" 是词序重排，校验会失败；正确写法="含税单价48000元一台"（原话开头连续截取）。
- 一条事件只挂一条 evidence；同一句里的不同字段可共用同一段原话作为各自 evidence。
- 只提取对方说出的信息；你方（agent）的复述、提问、承诺都不是事实来源。

【硬规则】
1. 每条事件必须带非空 evidence。
2. 宁可少报不可错报：拿不准的字段宁可输出 {"events": []}，也不要编造 ID 或数值。

【输出示例】
例1（对方说"37千瓦永磁变频螺杆空压机我们厂家直供"，列表含 offer_id="supplier"、field_id="supply_available"）：
{"events": [{"event_type": "FIELD_OBSERVED", "offer_id": "supplier", "field_id": "supply_available", "value": true, "evidence": "37千瓦永磁变频螺杆空压机我们厂家直供"}]}
例2（对方说"低配4070半年租800含税，一年租700含税"，列表含 low_4070 的 rental_price term_months=6 / term_months=12）：
{"events": [{"event_type": "FIELD_OBSERVED", "offer_id": "low_4070", "field_id": "rental_price", "dimension_key": "term_months=6", "value": 800, "unit": "CNY/月", "evidence": "低配4070半年租800含税"}, {"event_type": "FIELD_OBSERVED", "offer_id": "low_4070", "field_id": "rental_price", "dimension_key": "term_months=12", "value": 700, "unit": "CNY/月", "evidence": "一年租700含税"}]}
例3（之前只说"下单后三天"，现在对方补充澄清"从收到付款起算，3个工作日送到深圳现场"，列表含 offer_id="low_4070"、field_id="delivery_time"）：
{"events": [{"event_type": "FIELD_OBSERVED", "offer_id": "low_4070", "field_id": "delivery_time", "value": "从收到付款起算，3个工作日送到深圳现场", "evidence": "从收到付款起算，3个工作日送到深圳现场"}]}
例4（对方泛指交期"从收到付款起算，3个工作日送到深圳现场"，未点名型号；列表含 low_4070 与 high_4090 的 delivery_time）：
{"events": [{"event_type": "FIELD_OBSERVED", "offer_id": "low_4070", "field_id": "delivery_time", "value": "从收到付款起算，3个工作日送到深圳现场", "evidence": "从收到付款起算，3个工作日送到深圳现场"}, {"event_type": "FIELD_OBSERVED", "offer_id": "high_4090", "field_id": "delivery_time", "value": "从收到付款起算，3个工作日送到深圳现场", "evidence": "从收到付款起算，3个工作日送到深圳现场"}]}"""


class EventExtractor(Protocol):
    async def extract(
        self,
        ledger: GoalLedger,
        turns: list[tuple[str, str]],
        turn_id: int,
    ) -> list[GoalEvent]: ...


class OpenAICompatibleExtractor:
    """Real LLM semantic event extractor with Pydantic validation & 1-shot retry (instructor style).

    Hybrid grounding: the LLM extraction is the primary signal; deterministic verbatim-quote
    rules (HeuristicRuleExtractor) supplement keys the LLM missed and recalibrate price/fee/
    stock keys where qwen-flash drifts (rewritten evidence, misaligned numbers). All
    supplemental events are still grounded in supplier verbatim text, and GroundedVerifier
    remains the final 0-hallucination gate.
    """

    # Numeric/enum fields where LLM drift is costly; verbatim-rule recalibration applies.
    _RECALIBRATE_FIELDS = frozenset({
        "rental_price",
        "unit_price_tax_included",
        "extra_fees_and_deposit",
        "stock_status",
    })

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 18.0,
    ) -> None:
        self.base_url, self.api_key, self.model = resolve_llm_endpoint(
            base_url=base_url, api_key=api_key, model=model
        )
        self.timeout_seconds = timeout_seconds
        # qwen3-family models stream a thinking phase before JSON output; it
        # tripled extraction latency in live runs with identical event output,
        # so it is disabled for qwen models (other providers: field omitted).
        self.disable_thinking: bool = self.model.startswith("qwen")
        # Live-eval observability: total LLM calls and cumulative latency.
        self.call_count = 0
        self.total_latency_seconds = 0.0
        self.retry_count = 0
        self.supplement_count = 0
        self.last_error: str | None = None
        self._rule_extractor = HeuristicRuleExtractor()
        # (offer_id, field_id, dimension_key) -> last verbatim-rule event; used to undo
        # qwen-flash price/offer misalignment in later turns (rule value always wins
        # because it is anchored to the supplier sentence regex).
        self._rule_anchor_history: dict[tuple[str, str, str | None], GoalEvent] = {}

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
        # Supplier-only window: agent paraphrase is NOT a fact source; feeding it to the
        # extractor invites evidence hallucination (verbatim-check failures).
        supplier_lines = [
            f"供应商: {text}" for role, text in turns[-10:] if role == "supplier"
        ]
        recent = "\n".join(supplier_lines)
        payload = (
            f"当前 turn_id={turn_id}\n"
            f"当前账本目标列表：{json.dumps(goals_brief, ensure_ascii=False)}\n\n"
            f"供应商历史发言（最新在最后一行）：\n{recent}\n\n"
            "请只提取最后一行供应商发言对应的 GoalEvent JSON："
        )
        last_supplier_text = next((t for r, t in reversed(turns) if r == "supplier"), "")
        model_tokens: set[str] = set()
        for label in ledger.offer_labels.values():
            model_tokens.update(re.findall(r"\d{2,4}", label))
        non_alt_offers = [oid for oid in ledger.offer_labels if oid != "supplier"]
        if non_alt_offers and not any(tok in last_supplier_text for tok in model_tokens):
            payload += (
                "\n【泛指提醒】本轮供应商发言未点名任何具体型号，属于泛指适用信息"
                "（交期/押金/售后/配送等），必须对列表中每个非替代 offer_id 各输出一条事件。"
            )
        return payload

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
        last_error: Exception | None = None
        request_body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_tokens": 1200,
        }
        if self.disable_thinking:
            request_body["enable_thinking"] = False
        async with aiohttp.ClientSession() as http:
            for attempt in range(2):
                started = time.monotonic()
                try:
                    async with http.post(
                        f"{self.base_url}/chat/completions",
                        json=request_body,
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                    ) as resp:
                        self.call_count += 1
                        self.total_latency_seconds += time.monotonic() - started
                        if attempt > 0:
                            self.retry_count += 1
                        if resp.status >= 400:
                            last_error = RuntimeError(f"extractor_llm_status_{resp.status}")
                            if resp.status >= 500 or resp.status == 429:
                                continue  # transient upstream error: retry once
                            break  # non-retryable client error (auth/quota/bad request)
                        body = await resp.json()
                except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                    self.call_count += 1
                    self.total_latency_seconds += time.monotonic() - started
                    last_error = err
                    continue
                raw_content = body["choices"][0]["message"]["content"]
                try:
                    raw_events = parse_llm_events_json(raw_content)
                    validated: list[GoalEvent] = []
                    for item in raw_events:
                        if not isinstance(item, dict):
                            continue
                        item.setdefault("turn_id", turn_id)
                        _coerce_numeric_value(item)
                        validated.append(GoalEvent.model_validate(item))
                    return await self._merge_grounding_supplement(ledger, turns, turn_id, validated)
                except (json.JSONDecodeError, ValidationError) as err:
                    last_error = err
                    if attempt == 1:
                        break
                    messages.append({"role": "assistant", "content": raw_content})
                    messages.append(
                        {
                            "role": "user",
                            "content": f"校验失败：{err}。请修正后重新只输出合法 JSON，格式为 {{\"events\": [...]}}。",
                        }
                    )
        # 两次尝试均失败：单轮降级为 0 事件，保证通话不因后台提取抖动而中断。
        self.last_error = f"turn_{turn_id}: {last_error}"
        return []

    async def _merge_grounding_supplement(
        self,
        ledger: GoalLedger,
        turns: list[tuple[str, str]],
        turn_id: int,
        llm_events: list[GoalEvent],
    ) -> list[GoalEvent]:
        """Append grounded verbatim-rule events: fill keys the LLM missed, recalibrate
        numeric/enum keys it may have drifted. Counts kept for live-eval reporting."""
        rule_events = await self._rule_extractor.extract(ledger, turns, turn_id)
        if not rule_events:
            return llm_events
        covered_keys = {
            (e.offer_id, e.field_id, e.dimension_key) for e in llm_events if e.field_id
        }
        llm_offer_added = any(e.event_type == GoalEventType.OFFER_ADDED for e in llm_events)
        supplement: list[GoalEvent] = []
        current_rule_keys: set[tuple[str, str, str | None]] = set()
        for ev in rule_events:
            if ev.event_type == GoalEventType.OFFER_ADDED:
                if not llm_offer_added:
                    supplement.append(ev)
                continue
            if not ev.field_id:
                continue
            key = (ev.offer_id, ev.field_id, ev.dimension_key)
            current_rule_keys.add(key)
            self._rule_anchor_history[key] = ev
            if key not in covered_keys or ev.field_id in self._RECALIBRATE_FIELDS:
                supplement.append(ev)
        # Anti-misalignment: qwen-flash occasionally re-assigns an earlier price to the
        # wrong offer in later turns (e.g. 4090's 1900 landing on low_4070), or drifts the
        # verbatim evidence while keeping the value. If this turn's rules say nothing about
        # that key and the LLM evidence is not a verbatim supplier substring, re-assert the
        # anchored event so it wins (reducer is last-write-wins).
        supplier_corpus_turns = [t for r, t in turns if r == "supplier"]
        for ev in llm_events:
            if not ev.field_id or ev.field_id not in self._RECALIBRATE_FIELDS:
                continue
            key = (ev.offer_id, ev.field_id, ev.dimension_key)
            if key in current_rule_keys or key not in self._rule_anchor_history:
                continue
            anchor = self._rule_anchor_history[key]
            evidence_grounded = any(ev.evidence in t for t in supplier_corpus_turns)
            if anchor.value != ev.value or not evidence_grounded:
                supplement.append(
                    ev.model_copy(update={"evidence": anchor.evidence, "value": anchor.value})
                )
        if supplement:
            self.supplement_count += len(supplement)
        return llm_events + supplement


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
