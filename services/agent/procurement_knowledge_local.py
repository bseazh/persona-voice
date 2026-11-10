"""Local dual-path (pgsql keyword + pgvector) procurement knowledge tool.

Same tool contract and output JSON shape as ProcurementKnowledge (OpenViking
cloud), so the agent, audits and downstream consumers stay unchanged; selected
via knowledge_router with KB_BACKEND=openviking|local_dual|auto.
"""
import asyncio
import copy
import hashlib
import json
import os
import time
import uuid

from livekit.agents import function_tool

from local_retrieval import DualRetriever, PgStore, build_embedder, tokenize
from procurement_knowledge import INSTRUCTIONS, focused_content, retrieval_query

DEFAULT_SCOPE = 'viking://resources/procurement_local'


class LocalDualKnowledge:
    def __init__(self, audit=None):
        self.audit = audit or (lambda *_: None)
        self.dsn = os.getenv('KB_PG_DSN', 'postgresql://postgres:postgres@localhost:15432/persona_voice')
        self.scope = (os.getenv('OPENVIKING_PROCUREMENT_URI') or DEFAULT_SCOPE).rstrip('/')
        self.calls = 0
        self.store = None
        self.retriever = None
        self.cache = {}  # Per-session only; never shared across accounts or calls.
        self.cache_lock = asyncio.Lock()

    async def connect(self):
        if self.retriever is None:
            self.store = PgStore(self.dsn)
            await self.store.connect()
            self.retriever = DualRetriever(self.store, build_embedder())
            # jieba loads its dictionary lazily (~1s CPU); keep that off the realtime loop.
            await asyncio.to_thread(tokenize, '检索预热')
            self.audit('knowledge.local.connected', {'dsn_host': self.dsn.split('@')[-1], 'at': time.time()})

    async def aclose(self):
        if self.store is not None:
            await self.store.close()
            self.store = self.retriever = None

    async def cached_search(self, query):
        cache_key = (self.scope, query.strip())
        async with self.cache_lock:
            cached = self.cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < 120:
                self.audit('knowledge.cache_hit', {'at': time.time(), 'query': query,
                    'age_ms': round((time.monotonic() - cached[0]) * 1000)})
                return copy.deepcopy(cached[1])
            outcome = await self.search(query)
            if outcome.get('status') == 'ok':
                if len(self.cache) >= 20:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[cache_key] = (time.monotonic(), copy.deepcopy(outcome))
            return outcome

    async def search(self, query):
        started = time.monotonic()
        request_id = hashlib.sha256(f'{time.time_ns()}:{query}'.encode()).hexdigest()[:16]
        query = query.strip()
        if not query or len(query) > 500:
            return {'status': 'invalid_query', 'results': []}
        self.calls += 1
        if self.calls > 20:
            return {'status': 'session_limit', 'results': []}
        expanded = retrieval_query(query)
        self.audit('knowledge.started', {'request_id': request_id, 'query': query,
            'retrieval_query': expanded, 'backend': 'local_dual', 'scope': self.scope, 'at': time.time()})
        try:
            await self.connect()
            chunks, meta = await self.retriever.retrieve(expanded)
            results = [{'uri': chunk.uri, 'content': chunk.content[:1600],
                        'content_sha256': hashlib.sha256(chunk.content.encode()).hexdigest(),
                        'source_type': 'public_reference_demo'} for chunk in chunks]
            outcome = {'status': 'ok' if results else 'no_evidence', 'results': results,
                       'notice': '公开演示参考，不是当前供应商能力证明或采购承诺。',
                       'retrieval_meta': meta}
        except Exception as error:  # Connection refused/timeout -> explicit unavailable, never fabricated evidence.
            outcome = {'status': 'unavailable', 'results': [], 'error_type': type(error).__name__}
        outcome['request_id'] = request_id
        self.audit('knowledge.completed', {**{k: v for k, v in outcome.items() if k != 'results'},
                    'results_count': len(outcome['results']),
                    'elapsed_ms': round((time.monotonic() - started) * 1000), 'at': time.time()})
        return outcome

    async def invoke_tool(self, query: str) -> str:
        """Audit the exact tool boundary; output JSON matches the cloud tool byte-for-byte shape."""
        tool_id = uuid.uuid4().hex
        started = time.monotonic()
        self.audit('knowledge.tool_input', {
            'tool_id': tool_id, 'tool': 'search_procurement_knowledge',
            'at': time.time(), 'input': {'query': query}})
        try:
            outcome = await self.cached_search(query)
            output = json.dumps({'status': outcome['status'], 'results': [
                {'uri': r['uri'], 'content': focused_content(r['content'], query)}
                for r in outcome.get('results', [])]}, ensure_ascii=False)
            self.audit('knowledge.tool_output', {
                'tool_id': tool_id, 'request_id': outcome.get('request_id'),
                'tool': 'search_procurement_knowledge', 'at': time.time(),
                'elapsed_ms': round((time.monotonic() - started) * 1000),
                'output': output, 'output_sha256': hashlib.sha256(output.encode()).hexdigest()})
            self.audit('knowledge.evidence_size', {'tool_id': tool_id,
                'source_characters': sum(len(r['content']) for r in outcome.get('results', [])),
                'returned_characters': sum(len(focused_content(r['content'], query)) for r in outcome.get('results', []))})
            return output
        except asyncio.CancelledError:
            self.audit('knowledge.tool_cancelled', {'tool_id': tool_id, 'at': time.time()})
            raise
        except Exception as exc:
            self.audit('knowledge.tool_failed', {
                'tool_id': tool_id, 'at': time.time(), 'error_type': type(exc).__name__})
            raise

    def tool(self):
        @function_tool(name='search_procurement_knowledge', description='检索本项目允许公开的采购演示资料。涉及产品型号、配置、技术参数时使用，不能用来猜测采购方未知需求。')
        async def search_procurement_knowledge(query: str) -> str:
            return await self.invoke_tool(query)
        return search_procurement_knowledge


__all__ = ['LocalDualKnowledge', 'DEFAULT_SCOPE', 'INSTRUCTIONS']
