"""Local dual-path retrieval primitives: pgsql keyword + pgvector vector + RRF rerank.

Async-first, stdlib-plus-asyncpg/jieba only (no numpy). The embedding default is a
deterministic offline hashing embedder so ingest and query never need a network;
KB_EMBED_BACKEND=openai switches to an OpenAI-compatible /embeddings endpoint.
"""
import asyncio
import hashlib
import math
import re
import struct
import time

import jieba

TSQUERY_UNSAFE = re.compile(r'[^\w\u4e00-\u9fff]+')
STOPWORDS = set('的了吗呢吧啊呀请问一下你们我们是不是有没有如何什么怎么样是和与及对关于哪些'.split())
MAX_QUERY_TOKENS = 12
RRF_K = 60
FAMILIES = {'phoenix': ('1600', '2100', '3300'), 'tss': ('390',), 'tds': ('820', '825')}


def tokenize(text):
    tokens = []
    for raw in jieba.cut_for_search(text):
        token = TSQUERY_UNSAFE.sub('', raw.strip())
        if not token or token in STOPWORDS or (len(token) == 1 and token.isdigit()):
            continue
        tokens.append(token)
    seen = set()
    return [t for t in tokens if not (t in seen or seen.add(t))][:MAX_QUERY_TOKENS]


def build_tsquery(tokens):
    # OR semantics for recall; ts_rank orders by hits, rerank restores precision.
    return ' | '.join(tokens)


def tokenize_for_index(text):
    return ' '.join(jieba.cut_for_search(text))


class HashingEmbedder:
    """Deterministic offline embedder: char bigram hashing + L2 norm."""

    dim = 256

    def __init__(self, dim=256, ngram=2):
        self.dim = dim
        self.ngram = ngram

    async def embed(self, text):
        vec = [0.0] * self.dim
        text = text.strip().lower()
        grams = [text[i:i + self.ngram] for i in range(max(0, len(text) - self.ngram + 1))] or [text]
        for gram in grams:
            digest = hashlib.blake2b(gram.encode('utf-8'), digest_size=8).digest()
            index = struct.unpack('<Q', digest)[0] % self.dim
            vec[index] += 1.0 if digest[7] & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]


class OpenAIEmbedder:
    def __init__(self, api_base, api_key, model, dim=1024):
        self.api_base = api_base.rstrip('/')
        self.api_key = api_key
        self.model = model
        self.dim = dim

    async def embed(self, text):
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as client:
            async with client.post(self.api_base + '/embeddings',
                                   json={'model': self.model, 'input': text},
                                   headers={'Authorization': 'Bearer ' + self.api_key}) as response:
                response.raise_for_status()
                data = await response.json()
        return data['data'][0]['embedding']


def build_embedder():
    import os
    if os.getenv('KB_EMBED_BACKEND') == 'openai':
        return OpenAIEmbedder(os.getenv('KB_EMBED_API_BASE', ''), os.getenv('KB_EMBED_API_KEY', ''),
                              os.getenv('KB_EMBED_MODEL', 'text-embedding-v3'))
    return HashingEmbedder(dim=int(os.getenv('KB_EMBED_DIM', '256')))


class CachedEmbedder:
    """LRU query-embedding cache; repeated/similar turns skip the embedder."""

    def __init__(self, inner, maxsize=256):
        self.inner = inner
        self.dim = inner.dim
        self._cache = {}
        self._order = []
        self._maxsize = maxsize
        self.hits = 0

    async def embed(self, text):
        cached = self._cache.get(text)
        if cached is not None:
            self.hits += 1
            return cached
        vector = await self.inner.embed(text)
        self._cache[text] = vector
        self._order.append(text)
        if len(self._order) > self._maxsize:
            self._cache.pop(self._order.pop(0), None)
        return vector


class Chunk:
    __slots__ = ('uri', 'title', 'content', 'score', 'meta')

    def __init__(self, uri, title, content, score=0.0, meta=None):
        self.uri, self.title, self.content = uri, title, content
        self.score, self.meta = score, meta or {}


def fuse_rrf(*result_lists):
    fused = {}
    for results in result_lists:
        for rank, chunk in enumerate(results):
            gain = 1.0 / (RRF_K + rank + 1)
            if chunk.uri in fused:
                fused[chunk.uri].score += gain
            else:
                fused[chunk.uri] = Chunk(chunk.uri, chunk.title, chunk.content, gain, dict(chunk.meta))
    return sorted(fused.values(), key=lambda c: c.score, reverse=True)


def wanted_models(query):
    """Models explicitly named in the query (mirrors procurement_knowledge.normalize)."""
    compact = re.sub(r'\s+', '', query).lower()
    wanted = []
    for family, numbers in FAMILIES.items():
        if family not in compact:
            continue
        for number in numbers:
            if re.search(r'(?<!\d)' + number + r'(?!\d)', query):
                wanted.append(family + number)
    return wanted


def prefer_models(query, ranked):
    """Named-model preference: other models' documents must not outrank the asked one."""
    wanted = wanted_models(query)
    if not wanted:
        return ranked
    matching = [chunk for chunk in ranked
                if any(model in re.sub(r'[^a-z0-9]', '', (chunk.uri + chunk.title).lower())
                       for model in wanted)]
    return matching if matching else ranked


def _normalize_scores(candidates):
    """Min-max normalize raw path scores within one query: kills short-doc cosine bias."""
    for key in ('vector_score', 'keyword_score'):
        values = [c.meta[key] for c in candidates.values() if key in c.meta]
        if len(values) < 2:
            continue
        low, high = min(values), max(values)
        span = (high - low) or 1.0
        for c in candidates.values():
            if key in c.meta:
                c.meta[key] = (c.meta[key] - low) / span


class HeuristicReranker:
    """Coverage-dominant rerank: 0.15*vector + 0.25*keyword + 0.05*rrf + 0.10*title + 0.45*coverage."""

    WEIGHTS = (0.15, 0.25, 0.05, 0.10, 0.45)

    def rank(self, query, candidates, top_k=3):
        if not candidates:
            return []
        max_rrf = max(c.score for c in candidates) or 1.0
        terms = [t.lower() for t in (tokenize(query) or [query.strip()[:4]])]
        scored = []
        for chunk in candidates:
            vector = min(max(float(chunk.meta.get('vector_score', 0.0)), 0.0), 1.0)
            keyword = min(float(chunk.meta.get('keyword_score', 0.0)), 1.0)
            rrf = chunk.score / max_rrf
            haystack = (chunk.title + '\n' + chunk.content).lower()
            coverage = sum(1 for term in terms if term in haystack) / max(len(terms), 1)
            title_hit = self.WEIGHTS[3] if any(term in chunk.title.lower() or term in chunk.uri.lower()
                                               for term in terms) else 0.0
            final = (self.WEIGHTS[0] * vector + self.WEIGHTS[1] * keyword
                     + self.WEIGHTS[2] * rrf + title_hit + self.WEIGHTS[4] * coverage)
            scored.append((final, chunk))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [chunk for _, chunk in scored[:top_k]]


def split_chunks(text, max_chars=600):
    """Section-aware chunking: keep '##' sections whole, split long ones by sentence."""
    sections = [part.strip() for part in text.split('\n## ') if part.strip()]
    chunks = []
    for section in sections:
        if len(section) <= max_chars:
            chunks.append(section)
            continue
        buffer = ''
        for line in section.splitlines(keepends=True):
            if len(buffer) + len(line) > max_chars and buffer:
                chunks.append(buffer.strip())
                buffer = ''
            buffer += line
        if buffer.strip():
            chunks.append(buffer.strip())
    return [chunk for chunk in chunks if len(chunk) >= 24]


class PgStore:
    """asyncpg pool with pgvector + tsvector/trgm accessors. connect() is idempotent."""

    def __init__(self, dsn):
        self.dsn = dsn
        self._pool = None

    async def connect(self):
        if self._pool is None:
            import asyncpg
            self._pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=4,
                                                   command_timeout=5)

    async def close(self):
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def pool(self):
        if self._pool is None:
            raise RuntimeError('PgStore.connect() first')
        return self._pool

    async def add_chunk(self, uri, title, content, embedding, keywords):
        await self.pool().execute(
            'INSERT INTO kb_chunks(uri, title, content, embedding, keywords) VALUES($1,$2,$3,$4,$5) '
            'ON CONFLICT (uri) DO UPDATE SET title=$2, content=$3, embedding=$4, keywords=$5',
            uri, title, content, '[' + ','.join(f'{x:.6f}' for x in embedding) + ']', keywords)

    async def search_vector(self, embedding, k):
        literal = '[' + ','.join(f'{x:.6f}' for x in embedding) + ']'
        rows = await self.pool().fetch(
            'SELECT uri, title, content, 1 - (embedding <=> $1::vector) AS score '
            'FROM kb_chunks ORDER BY embedding <=> $1::vector LIMIT $2', literal, k)
        return [Chunk(r['uri'], r['title'], r['content'], float(r['score']),
                      {'vector_score': float(r['score'])}) for r in rows]

    async def search_tsquery(self, query, k):
        tokens = tokenize(query)
        if not tokens:
            return []
        rows = await self.pool().fetch(
            "SELECT c.uri, c.title, c.content, ts_rank(c.tsv, q)::float AS score "
            'FROM kb_chunks c, to_tsquery(\'simple\', $2) q '
            'WHERE c.tsv @@ q ORDER BY score DESC LIMIT $1', k, build_tsquery(tokens))
        return [Chunk(r['uri'], r['title'], r['content'], float(r['score']),
                      {'keyword_score': float(r['score'])}) for r in rows]

    async def search_trgm(self, query, k):
        rows = await self.pool().fetch(
            'SELECT uri, title, content, similarity(content, $2)::float AS score '
            'FROM kb_chunks WHERE content % $2 ORDER BY score DESC LIMIT $1', k, query.strip())
        return [Chunk(r['uri'], r['title'], r['content'], float(r['score']),
                      {'keyword_score': float(r['score'])}) for r in rows]


class DualRetriever:
    """Parallel keyword+vector recall, RRF fusion, rerank; optional partial prefetch."""

    PREFETCH_THRESHOLD = 0.85

    def __init__(self, store, embedder, top_k=8, final_k=3):
        self.store = store
        self.embedder = CachedEmbedder(embedder)
        self.top_k = top_k
        self.final_k = final_k
        self._prefetch_task = None
        self._prefetch_text = None

    async def _vector_path(self, query, k):
        return await self.store.search_vector(await self.embedder.embed(query), k)

    async def _keyword_path(self, query, k):
        hits = await self.store.search_tsquery(query, k)
        return hits or await self.store.search_trgm(query, k)

    def _merge(self, vector_hits, keyword_hits, query):
        candidates = {}
        for chunk in vector_hits:
            candidates[chunk.uri] = Chunk(chunk.uri, chunk.title, chunk.content, 0.0, dict(chunk.meta))
        for chunk in keyword_hits:
            if chunk.uri in candidates:
                candidates[chunk.uri].meta['keyword_score'] = chunk.meta.get('keyword_score', 0.0)
            else:
                candidates[chunk.uri] = Chunk(chunk.uri, chunk.title, chunk.content, 0.0, dict(chunk.meta))
        _normalize_scores(candidates)
        fused = fuse_rrf(vector_hits, keyword_hits)
        for chunk in fused:
            if chunk.uri in candidates:
                chunk.meta.update(candidates[chunk.uri].meta)
        ranked = HeuristicReranker().rank(query, fused, top_k=max(self.final_k, 6))
        return prefer_models(query, ranked)[:self.final_k]

    async def retrieve(self, query):
        """Returns (chunks, meta): meta reports both-path coverage for audits."""
        reused = await self._take_prefetch(query)
        if reused is not None:
            return reused, {'path': 'dual', 'prefetch_reused': True,
                            'vector_hits': None, 'keyword_hits': None}
        vector_hits, keyword_hits = await asyncio.gather(
            self._vector_path(query, self.top_k), self._keyword_path(query, self.top_k))
        return self._merge(vector_hits, keyword_hits, query), {
            'path': 'dual', 'vector_hits': len(vector_hits),
            'keyword_hits': len(keyword_hits), 'prefetch_reused': False}

    def prefetch(self, partial_text):
        """ASR-partial speculative recall; reused when the final text is close."""
        if not partial_text.strip():
            return
        self._prefetch_text = partial_text
        self._prefetch_task = asyncio.get_running_loop().create_task(self._prefetch_run(partial_text))

    async def _prefetch_run(self, partial_text):
        try:
            embedding = await self.embedder.embed(partial_text)
            vector_hits, keyword_hits = await asyncio.gather(
                self._vector_path(partial_text, self.top_k), self._keyword_path(partial_text, self.top_k))
            return self._merge(vector_hits, keyword_hits, partial_text), embedding
        except Exception:
            return None

    async def _take_prefetch(self, final_text):
        task, partial = self._prefetch_task, self._prefetch_text
        self._prefetch_task = self._prefetch_text = None
        if task is None:
            return None
        try:
            result = await asyncio.wait_for(task, timeout=1.5)
        except (asyncio.TimeoutError, Exception):
            return None  # A slow/failed prefetch must never add latency to the final retrieval.
        if result is None:
            return None
        chunks, partial_emb = result
        final = await self.embedder.embed(final_text)
        num = sum(x * y for x, y in zip(partial_emb, final))
        den = math.sqrt(sum(x * x for x in partial_emb) * sum(y * y for y in final)) or 1e-9
        if num / den >= self.PREFETCH_THRESHOLD:
            return chunks
        return None
