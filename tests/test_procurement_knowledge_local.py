import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/agent'))
from local_retrieval import (Chunk, CachedEmbedder, DualRetriever, HashingEmbedder,
                             HeuristicReranker, build_tsquery, fuse_rrf, split_chunks,
                             tokenize, tokenize_for_index)
from procurement_knowledge_local import LocalDualKnowledge
from knowledge_router import AutoKnowledge


def chunk(uri, score=0.0, meta=None, title='Phoenix 2100 滚筒筛', content='筛筒长度 6.45 m。'):
    return Chunk(uri, title, content, score, meta or {})


class TokenizeTest(unittest.TestCase):
    def test_chinese_question_tokens_and_tsquery_safety(self):
        tokens = tokenize('Phoenix 2100 的筛筒长度是多少？')
        self.assertTrue(any('2100' in t for t in tokens))
        self.assertTrue(any('筛筒' in t for t in tokens))
        self.assertNotIn('？', tokens)
        tsquery = build_tsquery(tokens)
        self.assertNotIn('&', tsquery)
        self.assertNotIn('!', tsquery)

    def test_index_tokenization_is_space_separated(self):
        self.assertIn(' ', tokenize_for_index('筛筒长度 6.45 m'))


class ChunkingTest(unittest.TestCase):
    def test_sections_stay_whole_and_long_sections_split(self):
        text = '# 标题\n## 来源与版本\n' + '版本行。\n' * 10 + '## 可回答的产品事实\n筛筒长度 6.45 m，直径 1.94 m。'
        chunks = split_chunks(text, max_chars=200)
        self.assertTrue(any('筛筒长度' in c for c in chunks))
        self.assertTrue(all(len(c) <= 220 or '\n' for c in chunks))


class FusionTest(unittest.TestCase):
    def test_dual_hit_leads_and_dedup(self):
        vector = [chunk('u1', 0.9, {'vector_score': 0.9}), chunk('u2', 0.8, {'vector_score': 0.8})]
        keyword = [chunk('u2', 0.25, {'keyword_score': 0.25}), chunk('u3', 0.2, {'keyword_score': 0.2})]
        fused = fuse_rrf(vector, keyword)
        self.assertEqual([c.uri for c in fused][:1], ['u2'])  # 两路都命中
        self.assertEqual(len(fused), 3)

    def test_rerank_prefers_dual_evidence_and_title_hit(self):
        strong = chunk('kb/a/u1', 0.02, {'vector_score': 0.9, 'keyword_score': 0.2}, title='Phoenix 2100 滚筒筛')
        weak = chunk('kb/b/u2', 0.008, {'keyword_score': 0.1}, title='营业时间')
        ranked = HeuristicReranker().rank('Phoenix 2100 筛筒长度', [weak, strong], top_k=2)
        self.assertEqual(ranked[0].uri, 'kb/a/u1')
        self.assertGreater(ranked[0].score, ranked[1].score)

    def test_rerank_top_k(self):
        candidates = [chunk(f'u{i}', 0.01, {'vector_score': 1.0 / i}) for i in range(1, 6)]
        self.assertEqual(len(HeuristicReranker().rank('q', candidates, top_k=3)), 3)


class EmbedderTest(unittest.TestCase):
    def test_deterministic_and_normalized(self):
        embedder = HashingEmbedder(dim=128)

        async def run():
            v1 = await embedder.embed('筛筒长度')
            v2 = await embedder.embed('筛筒长度')
            v3 = await embedder.embed('营业时间')
            return v1, v2, v3

        v1, v2, v3 = asyncio.run(run())
        self.assertEqual(v1, v2)
        self.assertAlmostEqual(sum(x * x for x in v1), 1.0, places=5)

    def test_cache_hits(self):
        embedder = HashingEmbedder(dim=64)

        async def run():
            cached = CachedEmbedder(embedder, maxsize=8)
            first = await cached.embed('同一句')
            again = await cached.embed('同一句')
            return first, again, cached.hits

        first, again, hits = asyncio.run(run())
        self.assertIs(first, again)
        self.assertEqual(hits, 1)


class DualRetrieverTest(unittest.TestCase):
    def test_prefetch_reused_when_final_close(self):
        store = type('S', (), {})()

        async def fake_vector(query, k):
            return [chunk('u1', 0.9, {'vector_score': 0.9})]

        async def fake_keyword(query, k):
            return [chunk('u2', 0.2, {'keyword_score': 0.2})]

        store.search_vector = fake_vector
        store.search_tsquery = fake_keyword
        store.search_trgm = fake_keyword
        retriever = DualRetriever(store, HashingEmbedder(dim=64))

        async def run():
            retriever.prefetch('Phoenix 2100 的筛筒长度')
            return await retriever.retrieve('Phoenix 2100 的筛筒长度')

        (chunks, meta) = asyncio.run(run())
        self.assertTrue(meta['prefetch_reused'])
        self.assertEqual(len(chunks), 2)

    def test_parallel_paths_both_reported(self):
        store = type('S', (), {})()
        store.search_vector = lambda query, k: _async([chunk('u1', 0.9, {'vector_score': 0.9})])
        store.search_tsquery = lambda query, k: _async([chunk('u2', 0.2, {'keyword_score': 0.2})])
        store.search_trgm = lambda query, k: _async([])
        retriever = DualRetriever(store, HashingEmbedder(dim=64))
        chunks, meta = asyncio.run(retriever.retrieve('筛筒长度'))
        self.assertEqual(meta['vector_hits'], 1)
        self.assertEqual(meta['keyword_hits'], 1)
        self.assertFalse(meta['prefetch_reused'])


async def _await(value):
    return value


def _async(value):
    async def runner():
        return value
    return runner()


class ToolContractTest(unittest.TestCase):
    """The local tool must expose the same boundary JSON as the cloud tool."""

    def setUp(self):
        self.knowledge = LocalDualKnowledge(audit=lambda *_: None)

    def test_invalid_and_limited_queries_match_cloud_statuses(self):
        async def run():
            outcomes = [await self.knowledge.search('  ')]
            self.knowledge.calls = 21
            outcomes.append(await self.knowledge.search('Phoenix 2100'))
            return outcomes

        first, second = asyncio.run(run())
        self.assertEqual(first['status'], 'invalid_query')
        self.assertEqual(first['results'], [])
        self.assertEqual(second['status'], 'session_limit')

    def test_search_maps_chunks_to_cloud_shape(self):
        hits = [chunk('viking://resources/procurement_local/procurement-demo/phoenix-2100/c00',
                      0.9, {}, content='筛筒长度 6.45 m，直径 1.94 m。' * 10)]

        async def fake_retrieve(query):
            return hits, {'path': 'dual', 'vector_hits': 1, 'keyword_hits': 1, 'prefetch_reused': False}

        async def run():
            knowledge = LocalDualKnowledge(audit=lambda *_: None)
            with patch('procurement_knowledge_local.LocalDualKnowledge.connect',
                       new=lambda self: _await(None)):
                knowledge.retriever = type('R', (), {'retrieve': staticmethod(fake_retrieve)})
                return await knowledge.search('Phoenix 2100 筛筒长度')

        outcome = asyncio.run(run())
        self.assertEqual(outcome['status'], 'ok')
        self.assertEqual(len(outcome['results']), 1)
        result = outcome['results'][0]
        self.assertIn('content_sha256', result)
        self.assertEqual(result['source_type'], 'public_reference_demo')
        self.assertIn('公开演示参考', outcome['notice'])
        self.assertLessEqual(len(result['content']), 1600)

    def test_db_failure_is_unavailable_not_fabricated(self):
        async def boom():
            raise ConnectionError('refused')

        async def run():
            knowledge = LocalDualKnowledge(audit=lambda *_: None)
            with patch('procurement_knowledge_local.LocalDualKnowledge.connect', new=lambda self: boom()):
                return await knowledge.search('Phoenix 2100')

        outcome = asyncio.run(run())
        self.assertEqual(outcome['status'], 'unavailable')
        self.assertEqual(outcome['results'], [])

    def test_invoke_tool_output_matches_cloud_json_shape(self):
        async def run():
            knowledge = LocalDualKnowledge(audit=lambda *_: None)

            async def fake_cached(query):
                return {'status': 'ok', 'results': [
                    {'uri': 'viking://resources/x/c00', 'content': '筛筒长度 6.45 m。',
                     'content_sha256': 'a' * 64, 'source_type': 'public_reference_demo'}],
                    'notice': 'n', 'request_id': 'r1'}

            with patch.object(knowledge, 'cached_search', fake_cached):
                output = await knowledge.invoke_tool('筛筒长度')
            return output

        payload = json.loads(asyncio.run(run()))
        self.assertEqual(payload['status'], 'ok')
        self.assertEqual(payload['results'][0]['uri'], 'viking://resources/x/c00')
        self.assertIn('6.45', payload['results'][0]['content'])


class RouterTest(unittest.TestCase):
    def test_auto_falls_back_to_cloud_on_weak_local(self):
        local = type('L', (), {})()
        local.cached_search = AsyncMock(return_value={'status': 'no_evidence', 'results': []})
        local.invoke_tool = AsyncMock(return_value=json.dumps({'status': 'no_evidence', 'results': []}))
        cloud = type('C', (), {})()
        cloud.cached_search = AsyncMock(return_value={'status': 'ok', 'results': [{'uri': 'u'}]})
        cloud.invoke_tool = AsyncMock(return_value=json.dumps({'status': 'ok', 'results': [{'uri': 'u'}]}))
        router = AutoKnowledge(local, cloud, audit=lambda *_: None)

        async def run():
            search = await router.cached_search('冷门问题')
            tool = await router.invoke_tool('冷门问题')
            strong = await router.cached_search('Phoenix 2100 筛筒长度')
            return search, tool, strong

        search, tool, strong = asyncio.run(run())
        self.assertEqual(search['status'], 'ok')          # 云端兜底生效
        self.assertEqual(json.loads(tool)['status'], 'ok')
        self.assertEqual(strong['status'], 'ok')          # local 无证据 -> 再次回落云端
        local.cached_search.assert_awaited()
        cloud.cached_search.assert_awaited()

    def test_select_knowledge_default_is_cloud(self):
        async def run():
            with patch.dict(os.environ, {'KB_BACKEND': ''}):
                from knowledge_router import select_knowledge
                return await select_knowledge(audit=lambda *_: None)

        from procurement_knowledge import ProcurementKnowledge
        self.assertIsInstance(asyncio.run(run()), ProcurementKnowledge)


if __name__ == '__main__':
    unittest.main()
