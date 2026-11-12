"""Manual probe for the local dual-path knowledge tool (阶段 B 手动测试用).

Usage: python scripts/probe-local-knowledge.py "Phoenix 2100 的筛筒长度是多少"
       python scripts/probe-local-knowledge.py "phone next 1600 尺寸" --raw
Prints the exact tool-boundary JSON plus dual-path meta and elapsed ms.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/agent'))


async def main_async(args):
    from procurement_knowledge_local import LocalDualKnowledge

    events = []
    knowledge = LocalDualKnowledge(audit=lambda name, data: events.append((name, data)))
    await knowledge.connect()
    started = time.monotonic()
    outcome = await knowledge.cached_search(args.query)
    elapsed_ms = round((time.monotonic() - started) * 1000)
    output = await knowledge.invoke_tool(args.query) if args.raw else None
    await knowledge.aclose()

    print(f'query: {args.query}')
    print(f"status: {outcome['status']}  elapsed: {elapsed_ms}ms  (cache 状态: {'命中' if outcome.get('request_id') and not outcome.get('retrieval_meta') else '未命中'})")
    meta = outcome.get('retrieval_meta') or {}
    if meta:
        print(f"双路: vector_hits={meta.get('vector_hits')} keyword_hits={meta.get('keyword_hits')} "
              f"prefetch_reused={meta.get('prefetch_reused')}")
    for index, result in enumerate(outcome.get('results', []), 1):
        print(f"\n[{index}] {result['uri']}")
        print('    ' + result['content'][:200].replace('\n', '\n    '))
    if not outcome.get('results'):
        print('\n(无结果 — KB_BACKEND=auto 时将回落云端)')
    if args.raw:
        print('\n--- tool 边界 JSON ---')
        print(output)
    print(f"\n审计事件: {[name for name, _ in events]}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='本地双路检索手动探针')
    parser.add_argument('query', help='自然语言问句')
    parser.add_argument('--raw', action='store_true', help='同时打印工具边界 JSON')
    asyncio.run(main_async(parser.parse_args()))
