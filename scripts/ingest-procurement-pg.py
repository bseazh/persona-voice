"""Ingest knowledge/*.md corpora into Postgres for local dual-path retrieval.

Usage:
  python scripts/ingest-procurement-pg.py --init --recreate
  python scripts/ingest-procurement-pg.py --corpus knowledge/procurement-demo

Requires services/agent/requirements-pg.txt (asyncpg, jieba).
"""
import argparse
import asyncio
import hashlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/agent'))

from local_retrieval import PgStore, build_embedder, split_chunks, tokenize_for_index  # noqa: E402

MODEL = re.compile(r'(phoenix|tss|tds)[\s_-]*([0-9]{3,4})(?![0-9])', re.IGNORECASE)


def doc_identity(path):
    """Extract (group, model slug, title) from a corpus path + first heading."""
    group = path.parent.name
    slug = re.sub(r'[^a-z0-9]+', '-', path.stem.lower()).strip('-')
    match = MODEL.search(path.stem)
    if match:
        slug = f"{match.group(1).lower()}-{match.group(2)}"
    text = path.read_text(encoding='utf-8')
    heading = next((line.lstrip('# ') for line in text.splitlines() if line.startswith('# ')), slug)
    return group, slug, heading.strip(), text


def chunk_uris(scope, group, slug, chunks):
    return [f'{scope}/{group}/{slug}/c{index:02d}' for index in range(len(chunks))]


async def apply_sql_file(pool, path):
    """asyncpg refuses multi-statement strings; run each split statement."""
    statements = [s.strip() for s in path.read_text().split(';') if s.strip()]
    async with pool.acquire() as conn:
        for statement in statements:
            await conn.execute(statement)


async def main_async(args):
    scope = (os.getenv('OPENVIKING_PROCUREMENT_URI') or 'viking://resources/procurement_local').rstrip('/')
    store = PgStore(args.dsn)
    await store.connect()
    pool = store.pool()
    if args.init:
        for migration in sorted((ROOT / 'ops/pg').glob('*.sql')):
            await apply_sql_file(pool, migration)
            print('applied', migration.name)
    if args.recreate:
        await pool.execute('DELETE FROM kb_chunks')
    corpus = Path(args.corpus) if args.corpus else ROOT / 'knowledge'
    embedder = build_embedder()
    total = 0
    for path in sorted(corpus.glob('*/*.md')):
        group, slug, title, text = doc_identity(path)
        chunks = split_chunks(text)
        uris = chunk_uris(scope, group, slug, chunks)
        # Refresh in place: stale chunks from a longer previous revision must not linger.
        await pool.execute('DELETE FROM kb_chunks WHERE uri LIKE $1', f'{scope}/{group}/{slug}/%')
        for uri, chunk in zip(uris, chunks):
            embedding = await embedder.embed(f'{title}\n{chunk}')
            await store.add_chunk(uri, title, chunk, embedding,
                                  tokenize_for_index(f'{title} {chunk}'))
        total += len(chunks)
        print(f'{path.name}: {len(chunks)} chunks')
    count = await pool.fetchval('SELECT count(*) FROM kb_chunks')
    print(f'ingest done: {total} new, {count} total chunks; scope={scope}')
    await store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='知识语料入库（本地双路检索）')
    parser.add_argument('--dsn', default=os.getenv('KB_PG_DSN', 'postgresql://postgres:postgres@localhost:15432/persona_voice'))
    parser.add_argument('--corpus', help='语料目录（默认仓库 knowledge/）')
    parser.add_argument('--init', action='store_true', help='先应用 ops/pg 迁移')
    parser.add_argument('--recreate', action='store_true', help='清空后重灌')
    asyncio.run(main_async(parser.parse_args()))
