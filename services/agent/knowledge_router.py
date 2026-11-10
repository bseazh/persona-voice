"""Knowledge backend selection: KB_BACKEND=openviking|local_dual|auto.

auto = local dual-path first (sub-10ms, no cloud dependency); when it returns
no_evidence/unavailable the cloud OpenViking search runs as fallback. The
default stays openviking so production behavior is unchanged until opted in.
"""
import asyncio
import json
import os
import time
import uuid

from livekit.agents import function_tool

from procurement_knowledge import ProcurementKnowledge


class AutoKnowledge:
    """Local-first wrapper; falls back to the cloud backend on weak/failed local results."""

    FALLBACK_STATUS = ('no_evidence', 'unavailable', 'not_configured', 'session_limit')

    def __init__(self, primary, fallback, audit=None):
        self.primary = primary
        self.fallback = fallback
        self.audit = audit or (lambda *_: None)

    async def connect(self):
        if hasattr(self.primary, 'connect'):
            await self.primary.connect()

    async def aclose(self):
        for backend in (self.primary, self.fallback):
            if hasattr(backend, 'aclose'):
                await backend.aclose()

    async def cached_search(self, query):
        outcome = await self.primary.cached_search(query)
        if outcome.get('status') in self.FALLBACK_STATUS:
            self.audit('knowledge.auto.cloud_fallback', {
                'at': time.time(), 'query': query, 'local_status': outcome.get('status')})
            cloud = await self.fallback.cached_search(query)
            if cloud.get('status') == 'ok':
                return cloud
        return outcome

    async def invoke_tool(self, query: str) -> str:
        tool_id = uuid.uuid4().hex
        self.audit('knowledge.tool_input', {'tool_id': tool_id, 'tool': 'search_procurement_knowledge',
                                            'at': time.time(), 'input': {'query': query}})
        output = await self.primary.invoke_tool(query)
        if json.loads(output).get('status') in self.FALLBACK_STATUS:
            cloud_output = await self.fallback.invoke_tool(query)
            if json.loads(cloud_output).get('status') == 'ok':
                self.audit('knowledge.auto.cloud_fallback', {
                    'at': time.time(), 'tool_id': tool_id, 'query': query})
                return cloud_output
        return output

    def tool(self):
        @function_tool(name='search_procurement_knowledge', description='检索本项目允许公开的采购演示资料。涉及产品型号、配置、技术参数时使用，不能用来猜测采购方未知需求。')
        async def search_procurement_knowledge(query: str) -> str:
            return await self.invoke_tool(query)
        return search_procurement_knowledge


async def select_knowledge(audit=None):
    """Async factory used by agent.py; returns None when the backend is unknown."""
    backend = os.getenv('KB_BACKEND') or 'openviking'
    if backend == 'local_dual':
        from procurement_knowledge_local import LocalDualKnowledge
        knowledge = LocalDualKnowledge(audit=audit)
        await knowledge.connect()
        return knowledge
    if backend == 'auto':
        from procurement_knowledge_local import LocalDualKnowledge
        local = LocalDualKnowledge(audit=audit)
        try:
            await local.connect()
        except Exception:
            audit('knowledge.auto.local_unavailable', {'at': time.time()})
            return ProcurementKnowledge(audit=audit)
        return AutoKnowledge(local, ProcurementKnowledge(audit=audit), audit=audit)
    if backend == 'openviking':
        return ProcurementKnowledge(audit=audit)
    return None
