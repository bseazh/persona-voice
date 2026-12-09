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
from services.inquiry.schemas import GoalEvent, GoalEventType, GoalStatus

DASHSCOPE_COMPAT_MODE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com/v1"

# M7 T7.1: unplanned hidden clauses / constraints -> dynamically spawned follow-up
# goals (SUB_GOAL_SPAWNED). ``covered_by`` lists static field IDs that already own
# the topic: when that static goal exists for the target offer the spawn is skipped
# and the existing static routing (e.g. rule 8 extra_fees_and_deposit) stays in
# charge, so planned scenarios keep their exact M1-M5 behaviour.
HIDDEN_CLAUSE_SPAWN_RULES: list[dict[str, Any]] = [
    {
        "keywords": ("管理费",),
        "field_id": "hidden_management_fee",
        "label": "管理费",
        "question_hint": "每月管理费具体金额、是否含在租金内、能否减免",
        "covered_by": (),
    },
    {
        "keywords": ("装机费", "安装费", "上门费"),
        "field_id": "hidden_installation_fee",
        "label": "装机/安装费",
        "question_hint": "装机或安装费金额、是否一次性收取",
        "covered_by": (),
    },
    {
        "keywords": ("押三付一", "押金"),
        "field_id": "hidden_deposit_terms",
        "label": "押金与押付方式",
        "question_hint": "押金金额、押付方式（如押三付一）与退还条件",
        "covered_by": ("extra_fees_and_deposit",),
    },
    {
        "keywords": ("顺丰到付", "运费到付", "德邦到付", "物流到付", "只能到付"),
        "field_id": "hidden_shipping_restriction",
        "label": "物流/到付方式",
        "question_hint": "发货物流方式、运费承担方与到付细节",
        "covered_by": (),
    },
    {
        "keywords": ("最低两年", "最少两年", "最低租期", "至少租", "起租期", "最低签约"),
        "field_id": "hidden_min_lease_term",
        "label": "最低租期",
        "question_hint": "最低签约/租期时长与提前退租条款",
        "covered_by": (),
    },
]

_SPAWN_RULES_BY_FIELD_ID = {r["field_id"]: r for r in HIDDEN_CLAUSE_SPAWN_RULES}


def _spawn_topic_covered(ledger: GoalLedger, offer_id: str, field_id: str) -> bool:
    """True when a hidden-clause topic is already owned by a static goal (this offer)
    or by any previously spawned dynamic goal (any offer) — no second spawn needed."""
    rule = _SPAWN_RULES_BY_FIELD_ID.get(field_id)
    if rule is None:
        return False
    if any(g.field_id == field_id and g.is_dynamic for g in ledger.goals.values()):
        return True
    return any(ledger.get_goal(offer_id, sid) for sid in rule["covered_by"])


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
        # DashScope 也代售 deepseek 系模型（deepseek-v4.x）：端点指向 dashscope 时
        # key 必须配套，否则会出现「dashscope 端点 + deepseek 官方 key」的 401/402 错配。
        preferred = dash_key if "dashscope" in resolved_url else ds_key
        resolved_key = api_key or preferred or ds_key or dash_key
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
    # qwen-flash occasionally mixes case in enum literals ("FIELD_OBServed", M5 A08);
    # the schema enums are all-caps, so normalise before validation.
    event_type = event_item.get("event_type")
    if isinstance(event_type, str):
        event_item["event_type"] = event_type.strip().upper()


EXTRACTOR_SYSTEM_PROMPT = """你是商业询价通话的后台语义事件提取器。只依据供应商（supplier）最新一轮发言中明确说出的事实，输出 JSON：{"events": [ ... ]}

【输出契约】
- 只输出一个 JSON 对象，形如 {"events": [...]}；最新发言没有任何业务事实进展时输出 {"events": []}。
- 每条事件必须包含 event_type、offer_id、evidence；字段事件还必须包含 field_id。
- 数值类 value 一律填纯数字（如 904），单位放 unit（如 "CNY/月"）。

【允许的 event_type（仅 7 种）】
1. FIELD_OBSERVED：完整给出某字段信息。
2. FIELD_PARTIAL：只给了一半信息（如报了价没说是否含税、只说"三天"没说起算日），须填 missing_detail。
3. FIELD_DEFERRED：对方表示需要查库房/问同事/稍后回复，须填 missing_detail。
4. OFFER_ADDED：对方主动推荐计划外替代型号（如 5080），填 offer_id="alt_1"、alt_label="型号名"。
5. NOT_MATCHED：对方明确表示不做此业务（如只做云算力、只卖不租）。
6. CALL_REJECTED：对方打错了或明确拒绝沟通；错号必须填 is_wrong_number=true（如"你打错了"），单纯拒绝填 false 或省略（如"别再打了"）。
7. SUB_GOAL_SPAWNED：对方冒出**计划外**的隐性费用/限制条款（账本目标列表里没有对应字段）时，派生一个追问子目标。field_id 只能用以下固定映射（自造 ID 会被丢弃）：管理费→"hidden_management_fee"；装机费/安装费/上门费→"hidden_installation_fee"；押金/押三付一→"hidden_deposit_terms"；顺丰到付/物流到付→"hidden_shipping_restriction"；最低两年/最低租期→"hidden_min_lease_term"。必须同时填 spawn_label（中文短标签，如"管理费"）与 spawn_question_hint（要追问什么，如"每月管理费金额与是否可免"），evidence 必须是含该条款的原话连续片段。若账本列表里已有覆盖该话题的字段（如 extra_fees_and_deposit），不要派生，按原字段输出事件即可。

【ID 对齐（最重要，违反会被静默丢弃）】
- offer_id、field_id、dimension_key 必须从「当前账本目标列表」逐字复制；列表中不存在的 offer_id/field_id/dimension_key 组合不要输出。唯一例外：SUB_GOAL_SPAWNED 的 field_id 用上面第 7 条的固定映射，offer_id 仍照抄列表中的 offer_id（泛指未点名型号时用 "supplier"）。
- 同一字段有多个 dimension_key（如 term_months=6 与 term_months=12）且对方都报了价时，每个期限各输出一条事件，dimension_key 分别照抄列表原值。
- 供应商级资质字段（offer_id="supplier"，如能否做该业务）出现在列表里时：对方确认能做 → FIELD_OBSERVED 且 value 必须显式填布尔 true（不能省略、不能填 null）；明确不做 → NOT_MATCHED 事件（不是 FIELD_OBSERVED）。
- 替代型号：对方每主动推荐一款计划外型号，各输出一条 OFFER_ADDED，offer_id 按出现顺序依次为 "alt_1"、"alt_2"（alt_label 填型号名，如 "RTX 5080 整机"）；紧随其后输出该型号的字段事件，offer_id 用对应编号。

【关键判断规则】
- NOT_MATCHED 严格限定：只用于对方明确表示**不做这类业务**（如"我们只做云算力""只卖不租""不做租赁"）。对方质疑你是 AI、要求真人对接、骂人或情绪化表达，都**不是** NOT_MATCHED（对方仍可能做这门生意，只是情绪不好）。对方仅说某型号没货/缺货、某型号做得少、"价格我不知道/得问同事"，都**不是** NOT_MATCHED：缺货 → 该型号 stock_status="out_of_stock"；不知道价格/要问同事 → FIELD_DEFERRED。业务整体仍在做时不要输出 NOT_MATCHED，也不要让一个型号的状况改变 supplier 级资质字段的值。
- 对方拒口头报价、要加微信/发报价单/配置单后才给价格的（如"价格我不口头报，加微信发你配置单"）：对相应价格目标输出 FIELD_DEFERRED，missing_detail 写"待对方微信发送书面报价单"；同时可对 written_quote_contact 输出 FIELD_OBSERVED（value 放原句）。
- stock_status 的 value 只能是字符串 "in_stock" 或 "out_of_stock"（库存数量说进 evidence，不放 value）："4090没有现货/没现货" → value="out_of_stock"；"有N台现货/有现货/现装" → value="in_stock"。对方用「目前没有/暂时没货/都没有」等裸否定回答你上一轮的现机/现货问题时：对上一轮问到的全部档位各输出一条 stock_status="out_of_stock"（offer_id 按账本对应档位，evidence=对方原话）。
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
{"events": [{"event_type": "FIELD_OBSERVED", "offer_id": "low_4070", "field_id": "delivery_time", "value": "从收到付款起算，3个工作日送到深圳现场", "evidence": "从收到付款起算，3个工作日送到深圳现场"}, {"event_type": "FIELD_OBSERVED", "offer_id": "high_4090", "field_id": "delivery_time", "value": "从收到付款起算，3个工作日送到深圳现场", "evidence": "从收到付款起算，3个工作日送到深圳现场"}]}
例5（对方说"除了租金每月还要另收200元管理费，押金押三付一"，列表里没有管理费/押金字段）：
{"events": [{"event_type": "SUB_GOAL_SPAWNED", "offer_id": "supplier", "field_id": "hidden_management_fee", "spawn_label": "管理费", "spawn_question_hint": "每月管理费200元是否含在租金内、能否减免", "evidence": "除了租金每月还要另收200元管理费"}, {"event_type": "SUB_GOAL_SPAWNED", "offer_id": "supplier", "field_id": "hidden_deposit_terms", "spawn_label": "押金与押付方式", "spawn_question_hint": "押金金额与押三付一的退还条件", "evidence": "押金押三付一"}]}"""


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
        self.disable_thinking: bool = self.model.startswith(("qwen", "deepseek"))
        # Live-eval observability: total LLM calls and cumulative latency.
        self.call_count = 0
        self.total_latency_seconds = 0.0
        self.retry_count = 0
        self.supplement_count = 0
        self.last_error: str | None = None
        # M5 cost ledger: cumulative prompt/completion tokens from response usage.
        self.prompt_tokens = 0
        self.completion_tokens = 0
        # M5 evidence sanitisation: LLM events whose evidence is not verbatim in the
        # supplier turns (hallucination) or replays an earlier turn (stale overwrite)
        # are anchored back / dropped before they can reach the last-write-wins reducer.
        self.dropped_events = 0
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
                "is_dynamic": g.is_dynamic,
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
                        usage = body.get("usage") or {}
                        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
                        self.completion_tokens += int(usage.get("completion_tokens") or 0)
                except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                    self.call_count += 1
                    self.total_latency_seconds += time.monotonic() - started
                    last_error = err
                    continue
                raw_content = body["choices"][0]["message"]["content"]
                try:
                    raw_events = parse_llm_events_json(raw_content)
                    validated: list[GoalEvent] = []
                    # Per-event tolerance: one malformed event (e.g. missing evidence,
                    # M5 A14) must not void the whole turn's extraction.
                    for item in raw_events:
                        if not isinstance(item, dict):
                            continue
                        item.setdefault("turn_id", turn_id)
                        _coerce_numeric_value(item)
                        try:
                            validated.append(GoalEvent.model_validate(item))
                        except ValidationError as item_err:
                            self.dropped_events += 1
                            self.last_error = f"turn_{turn_id}: event dropped: {item_err}"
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
        # 两次尝试均失败：单轮降级为确定性逐字规则事件（M5 A14——此前降级为 0 事件，
        # 连 reply_channel 等规则兜底也一并丢失），保证通话不因后台提取抖动而中断。
        self.last_error = f"turn_{turn_id}: {last_error}"
        return await self._rule_extractor.extract(ledger, turns, turn_id)

    async def _merge_grounding_supplement(
        self,
        ledger: GoalLedger,
        turns: list[tuple[str, str]],
        turn_id: int,
        llm_events: list[GoalEvent],
    ) -> list[GoalEvent]:
        """Append grounded verbatim-rule events: fill keys the LLM missed, recalibrate
        numeric/enum keys it may have drifted. Counts kept for live-eval reporting."""
        # Evidence sanitisation (M5, 0-hallucination defence in depth — the verbatim
        # red line normally catches fakes at reduce time, but a hallucinated event can
        # still poison a goal whose key the rules never cover, and an event replaying an
        # earlier turn's verbatim line would overwrite a newer value via last-write-wins).
        supplier_corpus_turns = [t for r, t in turns if r == "supplier"]
        latest_supplier_text = supplier_corpus_turns[-1] if supplier_corpus_turns else ""
        cleaned_events: list[GoalEvent] = []
        for ev in llm_events:
            if not ev.field_id:
                cleaned_events.append(ev)  # OFFER_ADDED / NOT_MATCHED / CALL_REJECTED
                continue
            if ev.event_type == GoalEventType.SUB_GOAL_SPAWNED:
                # M7: spawns must use the fixed hidden-clause mapping, be verbatim in
                # the latest supplier turn, and not duplicate a static goal that
                # already owns the topic (or a previously spawned dynamic goal).
                if ev.field_id not in _SPAWN_RULES_BY_FIELD_ID or _spawn_topic_covered(
                    ledger, ev.offer_id, ev.field_id
                ) or ev.evidence not in latest_supplier_text:
                    self.dropped_events += 1
                    continue
                cleaned_events.append(ev)
                continue
            if ev.evidence in latest_supplier_text:
                # Price sanity: qwen-flash occasionally emits value=0 noise events on
                # invoice-only lines; a non-positive price is never a real quote (M5 A19).
                if (
                    ev.field_id in ("rental_price", "unit_price_tax_included")
                    and isinstance(ev.value, (int, float))
                    and ev.value <= 0
                ):
                    self.dropped_events += 1
                    continue
                cleaned_events.append(ev)
                continue
            key = (ev.offer_id, ev.field_id, ev.dimension_key)
            anchor = self._rule_anchor_history.get(key)
            fabricated = not any(ev.evidence in t for t in supplier_corpus_turns)
            if fabricated and ev.field_id in self._RECALIBRATE_FIELDS and anchor is not None:
                # Evidence fabricated (not verbatim anywhere): fall back to the anchored
                # verbatim rule event for this key.
                cleaned_events.append(
                    ev.model_copy(update={"evidence": anchor.evidence, "value": anchor.value})
                )
                continue
            # Fabricated with no anchor, or verbatim but only from an earlier turn
            # (stale replay that would overwrite a newer value): drop it.
            self.dropped_events += 1
        llm_events = cleaned_events

        rule_events = await self._rule_extractor.extract(ledger, turns, turn_id)
        if not rule_events:
            return llm_events
        covered_keys = {
            (e.offer_id, e.field_id, e.dimension_key) for e in llm_events if e.field_id
        }
        llm_offer_added = any(e.event_type == GoalEventType.OFFER_ADDED for e in llm_events)
        llm_spawn_field_ids = {
            e.field_id for e in llm_events
            if e.event_type == GoalEventType.SUB_GOAL_SPAWNED and e.field_id
        }
        supplement: list[GoalEvent] = []
        current_rule_keys: set[tuple[str, str, str | None]] = set()
        for ev in rule_events:
            if ev.event_type == GoalEventType.OFFER_ADDED:
                if not llm_offer_added:
                    supplement.append(ev)
                continue
            if ev.event_type == GoalEventType.SUB_GOAL_SPAWNED:
                # Both channels caught the same hidden clause in one turn: keep only
                # the LLM spawn (its evidence already passed the verbatim sanitiser)
                # so one clause never yields two dynamic goals under different offers.
                if ev.field_id in llm_spawn_field_ids:
                    continue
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
    def _text_segment_for(text: str, tag: str) -> str:
        """Substring from the first occurrence of ``tag`` to the next model token
        (4070/4090/5080), so stock words match only the tier they were spoken about."""
        idx = text.find(tag)
        if idx < 0:
            return ""
        rest = text[idx + len(tag):]
        m = re.search(r"4070|4090|5080", rest)
        return (tag + rest[: m.start()]) if m else text[idx:]

    @staticmethod
    def _price_segments_by_model(text: str) -> dict[str, str]:
        """Concatenate per-model segments: each model token owns text from its own
        position up to the next model token (4070/4090/5080). Prices mentioned after
        a repeated model name stay with that model."""
        segments: dict[str, list[str]] = {}
        tokens = [(m.start(), m.group()) for m in re.finditer(r"4070|4090|5080", text)]
        for i, (pos, tag) in enumerate(tokens):
            end = tokens[i + 1][0] if i + 1 < len(tokens) else len(text)
            segments.setdefault(tag, []).append(text[pos:end])
        return {tag: "".join(parts) for tag, parts in segments.items()}

    @staticmethod
    def _tier_segments(text: str) -> dict[str, str]:
        """M9-B: split dialogue text into 低配/高配 segments by tier markers.

        EVERY occurrence of a marker starts a span that runs to the next marker
        occurrence (of either tier); spans of the same marker are concatenated, so
        repeated mentions ("低配…；高配…；低配付款后3天…；高配付款后5天…") all stay
        with their own tier and never cross-contaminate.
        """
        positions = [
            (m.group(), m.start())
            for m in re.finditer("低配|高配", text)
        ]
        segments: dict[str, str] = {}
        for i, (marker, pos) in enumerate(positions):
            end = positions[i + 1][1] if i + 1 < len(positions) else len(text)
            segments[marker] = segments.get(marker, "") + text[pos:end]
        return segments

    @staticmethod
    def _detect_offer_id(ledger: GoalLedger, text: str) -> str:
        # M9-B: dual-tier markers win when the profile uses low_spec/high_spec.
        if "低配" in text and "low_spec" in ledger.offer_labels:
            return "low_spec"
        if "高配" in text and "high_spec" in ledger.offer_labels:
            return "high_spec"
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
            # M5 A05/A15/A19: suppliers often confirm availability via stock talk
            # ("4070有2台现货") without the literal word "能做"; out-of-stock talk
            # ("没现货") must NOT mark the business as available.
            stock_positive = bool(
                re.search(r"有\s*\d*\s*台?.{0,4}现货|有现货|都有现货|现装", text)
            ) and not re.search(r"(没|无|缺)现货|没有现货|不做了|做不了", text)
            if stock_positive or any(
                k in text for k in ("能做", "可以租", "专做企业实体工作站租赁", "都能配", "都能弄", "有实体工作站租赁")
            ):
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

        # Second alternative slot (M5 A10: supplier pushes 4080Super alongside 5080).
        # The reducer assigns alt_2 on the OFFER_ADDED, then field events follow.
        if "4080" in text and "5080" in text:
            events.append(
                GoalEvent(
                    event_type=GoalEventType.OFFER_ADDED,
                    turn_id=turn_id,
                    offer_id="alt_2",
                    alt_label="RTX 4080Super 整机",
                    evidence=quote,
                )
            )
            m_alt2 = re.search(r"4080\s*Super[^\d]{0,16}(\d{3,5})", text)
            if m_alt2:
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id="alt_2",
                        field_id="rental_price",
                        dimension_key="term_months=12",
                        value=int(m_alt2.group(1)),
                        unit="CNY/月",
                        evidence=quote,
                    )
                )

        # 3. Deferred check (e.g. need to ask warehouse / reply later).
        # M5 A16: a written-quote promise ("价格我不口头报，加微信发您报价单") IS a
        # price deferral — the quote will arrive out-of-band — so the written-quote
        # clause no longer skips the deferral branch; it emits its own marker.
        is_written_quote_only = ("报价单" in text or "配置单" in text) and not any(
            k in text for k in ("库房", "调货", "查一下", "问一下", "问下")
        )
        if is_written_quote_only and any(k in text for k in ("价格", "报价")) and "rental_price" in ledger.field_specs:
            target_offer = self._detect_offer_id(ledger, text)
            for tm in (6, 12):
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_DEFERRED,
                        turn_id=turn_id,
                        offer_id=target_offer,
                        field_id="rental_price",
                        dimension_key=f"term_months={tm}",
                        missing_detail="待对方微信发送书面报价单",
                        evidence=quote,
                    )
                )
        elif not is_written_quote_only and any(
            # M5 A17: "得问我同事，明天答复" is a deferral even without 库房/下午 words.
            k in text for k in ("问下库房", "查下库房", "问库房", "下午", "微信发你", "晚点回复",
                                "问同事", "问我同事", "明天答复", "明天回复", "不知道")
        ):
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

        # 5. Stock status (explicit out_of_stock vs in_stock). Each tier is matched
        # only inside its own text segment (model token up to the next model token)
        # so "4070没货了，不过5080有现货" cannot hand 5080's stock to the 4070 goal.
        for oid, tag in (("low_4070", "4070"), ("high_4090", "4090")):
            if oid not in ledger.offer_labels:
                continue
            segment = self._text_segment_for(text, tag)
            if not segment:
                continue
            if re.search(r"(没现货|没有现货|缺货|无现货|没货|不现货)", segment):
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
            elif re.search(r"(有\d*台?(?:整机)?现货|现装|现货\d+台|有现货|九成新)", segment):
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
        # M5 fixes: (a) "调货" alone says nothing about on-hand stock of the primary
        # tier, so it no longer triggers this fallback; (b) a 5080-alternative clause
        # ("5080有现货") must not land on the primary offer — the rule layer cannot
        # resolve alt ids before OFFER_ADDED reduces, so leave it to the LLM event.
        if (
            not any(e.field_id == "stock_status" for e in events)
            and "5080" not in text
            and any(k in text for k in ("现货", "现装"))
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

        # R7 改动 4：裸否定兜底——对方对「有没有现机/现货」直接答「目前没有。」「暂时没货」
        # 等（无 4070/4090/低配/高配锚点）时，LLM 提取器因无 offer 锚点整轮漏记
        # （R6 真机 events_applied=0）。规则层在「上一轮 AI 正在问现货/现机」的语境下，
        # 对账本中全部待答 stock_status 目标补 out_of_stock（0-token、原话锚定）。
        if not any(e.field_id == "stock_status" for e in events) and re.fullmatch(
            r"(?:目前|现在|暂时|最近|这阵子)?(?:都)?没有(?:现货|现机|货|了)?[的了吗吧哦呀哈呢。．，,！!]?",
            (text or "").strip(),
        ):
            last_agent_turn = next(
                (t for r, t in reversed(turns[:-1]) if r == "agent"), ""
            )
            if re.search(r"现机|现货|有货|有现|货吗", last_agent_turn or ""):
                stock_offer_ids: list[str] = []
                for goal in ledger.goals.values():
                    if getattr(goal, "field_id", "") == "stock_status" and getattr(
                        goal, "offer_id", ""
                    ) not in ("supplier",) and getattr(goal, "offer_id", "") not in stock_offer_ids:
                        stock_offer_ids.append(goal.offer_id)
                for oid in stock_offer_ids:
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

        # 6. Rental prices (supports 6m / 12m, partial tax-unknown -> tax-included correction)
        has_tax_info = any(k in text for k in ("含税", "专票", "普票", "不含税", "未税"))
        tax_included_flag = any(k in text for k in ("含税", "含13%", "开13%")) and not (
            "不含税" in text and "含税" not in text
        )
        # Check explicit 4070 / 4090 / generic price segments. M5 fix (A02): segment by
        # every model-token boundary instead of the first two occurrences —
        # "4070有2台现货4090有1台，价格4070半年1100…4090半年2100…" previously cut
        # at the FIRST mention and handed 4070's prices to high_4090.
        price_targets: list[tuple[str, str]] = []
        seg_texts = self._price_segments_by_model(text)
        for oid, tag in (("low_4070", "4070"), ("high_4090", "4090")):
            if oid in ledger.offer_labels and seg_texts.get(tag):
                price_targets.append((oid, seg_texts[tag]))
        if not price_targets:
            primary_text = text.split("5080", 1)[0] if "5080" in text else text
            if primary_text.strip():
                price_targets = [(self._detect_offer_id(ledger, primary_text), primary_text)]

        for oid, seg in price_targets:
            if oid not in ledger.offer_labels or "rental_price" not in ledger.field_specs:
                continue
            m6 = re.search(r"(?:半年|六个月|6个月)[^\d]{0,12}(\d{3,5})", seg)
            m12 = re.search(r"(?:一年|十二个月|12个月)[^\d]{0,12}(\d{3,5})", seg)
            # Also support tax correction sentence like "800是未税，开13%专票含税904".
            # The gap is capped at 2 chars so "含税价，押金1000" cannot read the
            # deposit as the corrected monthly price (M5 A19).
            m_corr = re.search(r"含税[^\d]{0,2}(\d{3,5})", seg)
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
            elif not m6 and not m_corr:
                # M5 A19 loose fallback: "租金1100每个月" carries no 半年/一年 marker
                # (supplier answers the currently-asked term). Route it to the first
                # not-yet-ANSWERED rental_price dimension of this offer instead of
                # losing the quote when the LLM turn fails/truncates.
                m_loose = re.search(r"(\d{3,5})", seg)
                # Rent context OR a correction clause ("刚才记岔了，是1150", M5 A05).
                rent_word = any(
                    k in seg for k in ("租金", "月租", "每个月", "一个月", "不对", "记岔", "改口", "更正")
                )
                if m_loose and rent_word:
                    open_terms = [
                        g.dimension_key for g in ledger.goals.values()
                        if g.offer_id == oid and g.field_id == "rental_price"
                        and g.status not in (GoalStatus.ANSWERED, GoalStatus.NOT_APPLICABLE)
                    ]
                    if open_terms:
                        events.append(
                            GoalEvent(
                                event_type=GoalEventType.FIELD_PARTIAL,
                                turn_id=turn_id,
                                offer_id=oid,
                                field_id="rental_price",
                                dimension_key=open_terms[0],
                                value=int(m_loose.group(1)),
                                unit="CNY/月",
                                missing_detail="未明确租期期限",
                                evidence=quote,
                            )
                        )

        # 6b. M9-B: dual-tier workstation profile (low_spec/high_spec ×
        # monthly_rent/half_year_rent/annual_rent + stock/delivery/after_sales).
        # Activated only when the dual rent fields exist, so other industries and
        # the M1 workstation profile (rental_price dimensions) behave unchanged.
        if "monthly_rent" in ledger.field_specs and "half_year_rent" in ledger.field_specs:
            tier_segments = self._tier_segments(text)
            for tier_id, marker in (("low_spec", "低配"), ("high_spec", "高配")):
                if tier_id not in ledger.offer_labels:
                    continue
                seg = tier_segments.get(marker, "")
                if not seg:
                    continue
                tier_rent_specs = [fid for fid in ("monthly_rent", "half_year_rent", "annual_rent") if fid in ledger.field_specs]
                for fid, pattern in (
                    ("monthly_rent", r"(?:按?月租|每个月?租)[^\d]{0,6}(\d{3,5})"),
                    ("half_year_rent", r"(?:签?半年[租]?|半年租)[^\d]{0,6}(\d{3,5})"),
                    ("annual_rent", r"(?:签?一年[租]?|年租)[^\d]{0,6}(\d{3,5})"),
                ):
                    if fid not in tier_rent_specs:
                        continue
                    m_price = re.search(pattern, seg)
                    if m_price and ledger.get_goal(tier_id, fid):
                        events.append(
                            GoalEvent(
                                event_type=GoalEventType.FIELD_OBSERVED if (has_tax_info and tax_included_flag) else GoalEventType.FIELD_PARTIAL,
                                turn_id=turn_id,
                                offer_id=tier_id,
                                field_id=fid,
                                value=int(m_price.group(1)),
                                unit="CNY/月",
                                missing_detail=None if (has_tax_info and tax_included_flag) else "未明确是否含税",
                                evidence=quote,
                            )
                        )
                # stock / delivery / after_sales for this tier
                if ledger.get_goal(tier_id, "stock_status") and re.search(r"(有\d*台?(?:整机)?现货|有现货|没现货|缺货)", seg):
                    val = "out_of_stock" if re.search(r"(没现货|缺货|无现货)", seg) else "in_stock"
                    events.append(
                        GoalEvent(
                            event_type=GoalEventType.FIELD_OBSERVED,
                            turn_id=turn_id,
                            offer_id=tier_id,
                            field_id="stock_status",
                            value=val,
                            evidence=quote,
                        )
                    )
                if ledger.get_goal(tier_id, "delivery_time"):
                    m_del = re.search(r"付款后\s*\d+\s*天|\d+\s*(?:个?工作)?日?\s*(?:能|可)?到", seg)
                    if m_del:
                        events.append(
                            GoalEvent(
                                event_type=GoalEventType.FIELD_OBSERVED,
                                turn_id=turn_id,
                                offer_id=tier_id,
                                field_id="delivery_time",
                                value=m_del.group(0),
                                evidence=quote,
                            )
                        )
                if ledger.get_goal(tier_id, "after_sales") and any(
                    k in seg for k in ("上门", "换新", "售后", "质保", "备用机", "响应")
                ):
                    events.append(
                        GoalEvent(
                            event_type=GoalEventType.FIELD_OBSERVED,
                            turn_id=turn_id,
                            offer_id=tier_id,
                            field_id="after_sales",
                            value=seg.strip()[:60],
                            evidence=quote,
                        )
                    )
            # supplier-level brand/agent identity (qualify group)
            if ledger.get_goal("supplier", "brand_agent_info") and any(
                k in text for k in ("代理商", "厂家直租", "厂家直销", "经销")
            ):
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id="supplier",
                        field_id="brand_agent_info",
                        value=quote,
                        evidence=quote,
                    )
                )

        # 6b-1. M9-E: wrong number / not this company → immediate hard reject.
        if re.search(r"打错了|打错电话|不是这家|不是(我们|本人)的?号|私人号(码|机)|我不做这个|我们不做(这个|租赁)", text):
            events.append(
                GoalEvent(
                    event_type=GoalEventType.CALL_REJECTED,
                    turn_id=turn_id,
                    offer_id="supplier",
                    is_wrong_number=True,
                    evidence=quote,
                )
            )

        # 6b-2. M9-D: impatience / already-answered → skip current focus goals.
        if re.search(r"刚才不是说了吗|不是(刚|才)说了|说过好几次|我又说了|都说过了|行行行|先这样|别问了", text):
            events.append(
                GoalEvent(
                    event_type=GoalEventType.IMPATIENCE_SIGNAL,
                    turn_id=turn_id,
                    offer_id="supplier",
                    field_id="impatience",
                    evidence=quote,
                )
            )

        # 6c. M9-B: real-call contingencies → outcome bookkeeping events.
        if re.search(r"回头打给你|稍后回你|晚点回你|再(给|回)你电话|问下仓库.{0,12}(回复|电话)|明天(答复|回复|给你)", text):
            events.append(
                GoalEvent(
                    event_type=GoalEventType.CALLBACK_PROMISED,
                    turn_id=turn_id,
                    offer_id="supplier",
                    field_id="callback_time",
                    evidence=quote,
                )
            )
        # M9-G: also the supplier-side phrasing "你加我微信 / 加个微信吧" (导流微信).
        if re.search(r"加(?:我|你|一下|一个|个)?微信|微信(上)?发(?:你|给您|我)|微信上给你", text):
            events.append(
                GoalEvent(
                    event_type=GoalEventType.CONTACT_PROVIDED,
                    turn_id=turn_id,
                    offer_id="supplier",
                    field_id="sales_contact",
                    value="微信",
                    evidence=quote,
                )
            )
        m_referral = re.search(r"(1[3-9]\d{9}|400[-\s]?\d{3}[-\s]?\d{4})", text)
        if m_referral and any(k in text for k in ("销售", "同事", "转", "负责")):
            events.append(
                GoalEvent(
                    event_type=GoalEventType.CONTACT_PROVIDED,
                    turn_id=turn_id,
                    offer_id="supplier",
                    field_id="sales_contact",
                    value=m_referral.group(1),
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

        # 8. Extra fees & deposit (M5 A08: discount/payment-terms clauses belong here too)
        if any(k in text for k in ("押金", "送装", "运费", "成色", "有效期", "提前退租", "九五折", "折扣", "打折", "付清")):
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
        if not is_after_sales_only and any(k in text for k in ("发货", "送到", "到场", "明天能到", "当天发", "天到", "三天", "工作日", "自然日", "装好", "调货")):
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

        # 12. Contact person self-introduction (M5 A15: "您好我是王工" — the ledger
        # field existed but nothing ever wrote it, so verifier emitted None).
        m_person = re.search(r"我(?:是|叫|姓)([一-鿿]{1,3}?(?:工|总|经理))", text)
        if m_person and ledger.contact_person is None:
            ledger.contact_person = m_person.group(1)

        # 13. M7 T7.1: unplanned hidden clause (management/installation fee, deposit
        # terms like 押三付一, SF-collect-only shipping, minimum lease term) ->
        # SUB_GOAL_SPAWNED so the goal manager derives a REQUIRED follow-up goal.
        # Skipped when a static goal already covers the topic (rules above keep
        # their exact M1-M5 behaviour) or when this clause already spawned a goal
        # (idempotent across turns; the reducer cap of 3 per offer is the last resort).
        spawn_offer = self._detect_offer_id(ledger, text)
        for rule in HIDDEN_CLAUSE_SPAWN_RULES:
            if not any(k in text for k in rule["keywords"]):
                continue
            if _spawn_topic_covered(ledger, spawn_offer, rule["field_id"]):
                continue
            events.append(
                GoalEvent(
                    event_type=GoalEventType.SUB_GOAL_SPAWNED,
                    turn_id=turn_id,
                    offer_id=spawn_offer,
                    field_id=rule["field_id"],
                    spawn_label=rule["label"],
                    spawn_question_hint=rule["question_hint"],
                    evidence=quote,
                )
            )

        # 14. M7: answer an already-spawned dynamic goal when the supplier states the
        # detail again (offline rule-channel path; online the LLM fills the value via
        # FIELD_OBSERVED against the goal list, which now contains the spawned goal).
        for rule in HIDDEN_CLAUSE_SPAWN_RULES:
            if not any(k in text for k in rule["keywords"]):
                continue
            goal = ledger.get_goal(spawn_offer, rule["field_id"])
            if goal is not None and goal.is_dynamic and goal.status != GoalStatus.ANSWERED:
                events.append(
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=turn_id,
                        offer_id=spawn_offer,
                        field_id=rule["field_id"],
                        value=quote,
                        evidence=quote,
                    )
                )

        return events
