"""Phase 1 公共底座：主脑统一成可替换的调用接口（FR-002，D-001）。

ChatBrain 协议：输入拼好的上下文（``BrainRequest`` 或 LiveKit 会话对象），
输出流式文字。两个实现：

- ``OpenAICompatibleChatBrain``：直接调 OpenAI 兼容 chat/completions SSE
  （自 ``text_sim.OpenAICompatibleResponder`` 迁入，评测场与演练使用）；
- ``LiveKitPipelineBrain``：委托 LiveKit ``Agent.default.llm_node`` 的
  pipeline 调用（真机使用，流式输出/工具调用/打断处理全部不动）。

依赖约束：本模块导入 livekit 仅出现在 LiveKitPipelineBrain 分支路径，
OpenAICompatibleChatBrain 不依赖 livekit。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator, Protocol

import aiohttp

from services.conversation.rules import TRANSCRIPT_MAX_CHARS


class ChatBrain(Protocol):
    """主脑接口：输入拼好的上下文，输出流式文字（FR-002 验收锚点）。"""

    async def stream(self, request: Any) -> AsyncIterator[str]:
        """逐段产出文本；request 是 BrainRequest（OpenAI 兼容）或
        LiveKitBrainRequest（pipeline）。"""
        ...


class LiveKitBrainRequest:
    """真机 pipeline 主脑的输入载体（chat_ctx / tools / model_settings 原样透传）。"""

    __slots__ = ("chat_ctx", "tools", "model_settings")

    def __init__(self, chat_ctx, tools, model_settings) -> None:  # noqa: ANN001
        self.chat_ctx = chat_ctx
        self.tools = tools
        self.model_settings = model_settings


class LiveKitPipelineBrain:
    """真机主脑：包装 LiveKit 内置 pipeline 调用，行为与 Agent.default 一致。"""

    def __init__(self, agent) -> None:  # noqa: ANN001 — livekit.agents.Agent
        self._agent = agent

    async def stream(self, request: LiveKitBrainRequest) -> AsyncIterator[str]:
        # Agent.default 在调用时解析（而非绑定在 import 时），
        # 使测试可以用假 pipeline 替换（对比测试依赖这一点）。
        from livekit.agents import Agent

        stream = Agent.default.llm_node(
            self._agent, request.chat_ctx, request.tools, request.model_settings
        ).__aiter__()
        while True:
            try:
                chunk = await stream.__anext__()
            except StopAsyncIteration:
                break
            if isinstance(chunk, str):
                piece = chunk
            else:
                piece = (getattr(getattr(chunk, "delta", None), "content", None) or "")
            if piece:
                yield piece
            else:
                yield chunk


class OpenAICompatibleChatBrain:
    """直接调用 OpenAI 兼容接口的主脑实现（SSE 流式，带用量与延迟台账）。"""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 20.0,
        endpoint_resolver=None,
    ) -> None:
        # endpoint_resolver 注入可测（默认 resolve_llm_endpoint）。
        if endpoint_resolver is None:
            from services.inquiry.phone_agent import resolve_llm_endpoint as endpoint_resolver
        self.base_url, self.api_key, self.model = endpoint_resolver(
            base_url=base_url, api_key=api_key, model=model
        )
        self.timeout_seconds = timeout_seconds
        # Live-eval observability: total LLM calls and cumulative latency.
        self.call_count = 0
        self.total_latency_seconds = 0.0
        self.retry_count = 0
        self.last_error: str | None = None
        # T2.1 streaming voice probes: per-call first-token / full-reply latency.
        self.first_token_latencies: list[float] = []
        self.total_latencies: list[float] = []
        # M5 cost ledger: cumulative usage tokens + last-call first-token (per turn).
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.last_first_token_seconds: float | None = None

    async def stream(self, request) -> AsyncIterator[str]:  # noqa: ANN001 — BrainRequest
        """SSE 流式产出 content 增量；失败重试一次，最终为空抛 RuntimeError。"""
        if not self.api_key:
            raise RuntimeError("agent_b_api_key_missing")
        messages = request.messages
        params = request.params

        last_error: Exception | None = None
        produced = False
        async with aiohttp.ClientSession() as http:
            for attempt in range(2):
                started = time.monotonic()
                first_token: float | None = None
                chunks: list[str] = []
                try:
                    # Streaming SSE: first content delta is the voice-path
                    # "first packet" — the metric the 1.2-1.5s budget bounds.
                    # qwen3-family: thinking phase must be off (it delays the
                    # first audible packet by ~6s in live probes).
                    request_body: dict = {
                        "model": self.model,
                        "messages": messages,
                        "temperature": params.temperature,
                        "presence_penalty": params.presence_penalty,
                        "max_tokens": params.max_tokens,
                        "stream": True,
                        # M5 cost ledger: final SSE chunk carries usage accounting.
                        "stream_options": {"include_usage": True},
                    }
                    if self.model.startswith(("qwen", "deepseek")):
                        request_body["enable_thinking"] = False
                    async with http.post(
                        f"{self.base_url}/chat/completions",
                        json=request_body,
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                    ) as resp:
                        self.call_count += 1
                        if attempt > 0:
                            self.retry_count += 1
                        if resp.status >= 400:
                            last_error = RuntimeError(f"agent_b_llm_status_{resp.status}")
                            if resp.status >= 500 or resp.status == 429:
                                continue  # transient upstream error: retry once
                            break  # non-retryable client error (auth/quota/bad request)
                        async for raw in resp.content:
                            line = raw.decode("utf-8", "ignore").strip()
                            if not line.startswith("data:"):
                                continue
                            payload = line[len("data:"):].strip()
                            if payload == "[DONE]":
                                break
                            sse = json.loads(payload)
                            usage = sse.get("usage")
                            if usage:
                                self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
                                self.completion_tokens += int(usage.get("completion_tokens") or 0)
                            delta = (sse.get("choices") or [{}])[0].get("delta") or {}
                            piece = delta.get("content") or ""
                            if piece:
                                if first_token is None:
                                    first_token = time.monotonic() - started
                                chunks.append(piece)
                                yield piece
                        elapsed = time.monotonic() - started
                        text = "".join(chunks).strip()
                        self.total_latency_seconds += elapsed
                        self.total_latencies.append(round(elapsed, 3))
                        self.first_token_latencies.append(
                            round(first_token if first_token is not None else elapsed, 3)
                        )
                        self.last_first_token_seconds = self.first_token_latencies[-1]
                        if text:
                            produced = True
                        break
                except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError) as err:
                    self.call_count += 1
                    self.total_latency_seconds += time.monotonic() - started
                    last_error = err
                    continue
        if not produced:
            self.last_error = str(last_error)
            raise RuntimeError(f"agent_b_llm_failed_after_retry: {last_error}")

    async def generate(self, request) -> str:  # noqa: ANN001
        """一次性取回全文（评测与演练的完整回复语义）。"""
        parts: list[str] = []
        async for piece in self.stream(request):
            if isinstance(piece, str):
                parts.append(piece)
        return "".join(parts).strip()[:TRANSCRIPT_MAX_CHARS]

    def latency_stats(self) -> dict[str, float | int | None]:
        """P50/P95 over per-call streaming latencies (T2.1 delay table)."""
        first = sorted(self.first_token_latencies)
        total = sorted(self.total_latencies)

        def _pct(values: list[float], q: float) -> float | None:
            if not values:
                return None
            idx = min(len(values) - 1, max(0, round(q * (len(values) - 1))))
            return round(values[idx], 3)

        return {
            "calls": len(total),
            "first_token_p50": _pct(first, 0.5),
            "first_token_p95": _pct(first, 0.95),
            "total_p50": _pct(total, 0.5),
            "total_p95": _pct(total, 0.95),
            "retries": self.retry_count,
        }
