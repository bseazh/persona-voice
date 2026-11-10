"""E2E against a real Postgres+pgvector: migrations, ingest, dual-path recall, tool contract.

Skips cleanly when asyncpg/jieba or the database (KB_PG_DSN, default
localhost:15432 via docker compose pgvector) are unavailable.
"""
import asyncio
import importlib.util
import json
import os
import re
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/agent'))

DSN = os.getenv('KB_PG_DSN', 'postgresql://postgres:postgres@localhost:15432/persona_voice')

try:
    import asyncpg
    from local_retrieval import DualRetriever, PgStore, build_embedder, split_chunks, tokenize_for_index
    from procurement_knowledge_local import LocalDualKnowledge
except ImportError as error:  # optional dependency set
    raise unittest.SkipTest(f'local retrieval deps missing: {error}')

MODEL = re.compile(r'(phoenix|tss|tds)[\s_-]*([0-9]{3,4})(?![0-9])', re.IGNORECASE)


async def db_ready():
    try:
        connection = await asyncpg.connect(DSN, timeout=3)
        await connection.close()
        return True
    except Exception:
        return False


if not asyncio.run(db_ready()):
    raise unittest.SkipTest(f'Postgres+pgvector unreachable at {DSN}')

# Guard against pointing KB_PG_DSN at production: this suite drops kb_chunks.
_host = DSN.split('@')[-1].split('/')[0].split(':')[0]
if _host not in ('localhost', '127.0.0.1', '::1') and os.getenv('KB_E2E_ALLOW_REMOTE') != '1':
    raise unittest.SkipTest(f'refuse to run against non-local DSN host={_host} (set KB_E2E_ALLOW_REMOTE=1 to override)')


async def apply_migrations(store):
    for path in sorted((ROOT / 'ops/pg').glob('*.sql')):
        statements = [s.strip() for s in path.read_text().split(';') if s.strip()]
        async with store.pool().acquire() as connection:
            for statement in statements:
                await connection.execute(statement)


async def build_store():
    store = PgStore(DSN)
    await store.connect()
    await store.pool().execute('DROP TABLE IF EXISTS kb_chunks')
    await apply_migrations(store)
    return store


async def ingest_corpus(store):
    embedder = build_embedder()
    scope = 'viking://resources/procurement_local'
    count = 0
    for path in sorted((ROOT / 'knowledge').glob('*/*.md')):
        group = path.parent.name
        match = MODEL.search(path.stem)
        slug = f'{match.group(1).lower()}-{match.group(2)}' if match else path.stem.lower()
        text = path.read_text(encoding='utf-8')
        title = next((line.lstrip('# ') for line in text.splitlines() if line.startswith('# ')), slug)
        chunks = split_chunks(text)
        for index, chunk in enumerate(chunks):
            uri = f'{scope}/{group}/{slug}/c{index:02d}'
            embedding = await embedder.embed(f'{title}\n{chunk}')
            await store.add_chunk(uri, title, chunk, embedding,
                                  tokenize_for_index(f'{title} {chunk}'))
            count += 1
    return count


class KnowledgePgE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loop = asyncio.new_event_loop()
        cls.store = cls.loop.run_until_complete(build_store())
        cls.chunk_count = cls.loop.run_until_complete(ingest_corpus(cls.store))

    @classmethod
    def tearDownClass(cls):
        cls.loop.run_until_complete(cls.store.close())
        cls.loop.close()

    def run_async(self, coroutine):
        return self.loop.run_until_complete(coroutine)

    def test_migrations_created_indexes(self):
        async def run():
            connection = await asyncpg.connect(DSN)
            rows = await connection.fetch("SELECT indexname FROM pg_indexes WHERE tablename='kb_chunks'")
            await connection.close()
            return {r['indexname'] for r in rows}

        names = self.run_async(run())
        self.assertIn('idx_kb_chunks_hnsw', names)
        self.assertIn('idx_kb_chunks_tsv', names)
        self.assertIn('idx_kb_chunks_content_trgm', names)

    def test_dual_path_recall_hits_both_and_returns_evidence(self):
        async def run():
            retriever = DualRetriever(self.store, build_embedder())
            started = time.monotonic()
            chunks, meta = await retriever.retrieve('Phoenix 2100 的筛筒长度是多少')
            return chunks, meta, round((time.monotonic() - started) * 1000)

        chunks, meta, elapsed_ms = self.run_async(run())
        self.assertGreaterEqual(meta['vector_hits'], 1, '向量路应有召回')
        self.assertGreaterEqual(meta['keyword_hits'], 1, '关键词路应有召回')
        self.assertFalse(meta['prefetch_reused'])
        self.assertTrue(any('Phoenix' in c.title for c in chunks), 'Top 结果应为 Phoenix 系列文档')
        self.assertTrue(any('6.45' in c.content or '筛筒' in c.content for c in chunks))
        self.assertLess(elapsed_ms, 300, f'本地双路检索应 <300ms, 实际 {elapsed_ms}ms')

    def test_tool_contract_output_matches_cloud_shape(self):
        async def run():
            knowledge = LocalDualKnowledge(audit=lambda *_: None)
            await knowledge.connect()
            knowledge.retriever = DualRetriever(self.store, build_embedder())
            output = await knowledge.invoke_tool('Phoenix 2100 筛筒直径')
            started = time.monotonic()
            await knowledge.cached_search('Phoenix 2100 筛筒直径')
            cache_ms = round((time.monotonic() - started) * 1000)
            await knowledge.aclose()
            return output, cache_ms

        output, cache_ms = self.run_async(run())
        payload = json.loads(output)
        self.assertEqual(payload['status'], 'ok')
        self.assertTrue(payload['results'])
        self.assertTrue(payload['results'][0]['uri'].startswith('viking://resources/'))
        self.assertIn('直径', payload['results'][0]['content'])
        self.assertLess(cache_ms, 50, f'缓存命中应 <50ms, 实际 {cache_ms}ms')

    def test_prefetch_reuse_on_identical_final(self):
        async def run():
            retriever = DualRetriever(self.store, build_embedder())
            retriever.prefetch('Phoenix 2100 的筛筒长度是多少')
            return await retriever.retrieve('Phoenix 2100 的筛筒长度是多少')

        chunks, meta = self.run_async(run())
        self.assertTrue(meta['prefetch_reused'])
        self.assertTrue(chunks)

    def test_ingest_volume_sanity(self):
        self.assertGreaterEqual(self.chunk_count, 7, '每篇文档至少一个分块')


if __name__ == '__main__':
    unittest.main()
