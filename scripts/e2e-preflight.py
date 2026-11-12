"""One-shot environment preflight for the manual E2E test (docs/MANUAL_E2E_TEST.md).

Usage: python scripts/e2e-preflight.py [--skip-aliyun]
Exit 0 = ready; lists every check with PASS/FAIL/WARN and fix hints.
"""
import argparse
import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/agent'))
sys.path.insert(0, str(ROOT / 'services/phone-console'))

RESULTS = []


def check(name, ok, detail='', hint=''):
    RESULTS.append((name, 'PASS' if ok else 'FAIL', detail, hint))
    return ok


def warn(name, detail):
    RESULTS.append((name, 'WARN', detail, ''))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--skip-aliyun', action='store_true', help='跳过 aliyun CLI dry-run 检查')
    args = parser.parse_args()

    # 1. Python dependencies for local retrieval
    try:
        import asyncpg  # noqa: F401
        import jieba  # noqa: F401
        check('python deps (asyncpg, jieba)', True, 'requirements-pg.txt 已安装')
    except ImportError as error:
        check('python deps (asyncpg, jieba)', False, str(error),
              'pip install -r services/agent/requirements-pg.txt')

    # 2+3. Database, schema, data and retrieval smoke — one loop, one pool.
    dsn = os.getenv('KB_PG_DSN', 'postgresql://postgres:postgres@localhost:15432/persona_voice')

    async def db_checks():
        from local_retrieval import DualRetriever, PgStore, build_embedder
        import time
        store = PgStore(dsn)
        await store.connect()
        pool = store.pool()
        indexes = {r['indexname'] for r in await pool.fetch(
            "SELECT indexname FROM pg_indexes WHERE tablename='kb_chunks'")}
        need = {'idx_kb_chunks_hnsw', 'idx_kb_chunks_tsv', 'idx_kb_chunks_content_trgm'}
        count = await pool.fetchval('SELECT count(*) FROM kb_chunks')
        retriever = DualRetriever(store, build_embedder())
        started = time.monotonic()
        chunks, meta = await retriever.retrieve('Phoenix 2100 的筛筒长度是多少')
        elapsed = round((time.monotonic() - started) * 1000)
        await store.close()
        return need <= indexes, count, chunks, meta, elapsed

    try:
        indexes_ok, count, chunks, meta, elapsed = asyncio.run(db_checks())
        check('pgvector 连接', True, dsn.split('@')[-1])
        check('双路索引 (hnsw/tsv/trgm)', indexes_ok, '齐备' if indexes_ok else '缺失',
              'python scripts/ingest-procurement-pg.py --init')
        check('知识分块数据', count >= 20, f'{count} chunks',
              'python scripts/ingest-procurement-pg.py --init --recreate')
        dual_ok = bool(meta['vector_hits']) and bool(meta['keyword_hits'])
        model_ok = any('2100' in c.uri for c in chunks)
        check('双路召回 (vector+keyword)', dual_ok, str(meta))
        check('型号正确 (问2100得2100)', model_ok, chunks[0].uri if chunks else '无结果')
        check('检索延迟 <300ms', elapsed < 300, f'{elapsed}ms')
    except Exception as error:
        check('pgvector 连接', False, str(error)[:120],
              'docker run -d --name persona-pg -p 15432:5432 -e POSTGRES_PASSWORD=postgres '
              '-e POSTGRES_DB=persona_voice pgvector/pgvector:pg16 && python scripts/ingest-procurement-pg.py --init --recreate')

    # 4. Aliyun CLI + dry-run (no credentials needed)
    binary = os.getenv('PV_ALIYUN_CLI', 'aliyun')
    if args.skip_aliyun:
        warn('aliyun CLI dry-run', '已按参数跳过')
    elif not shutil.which(binary):
        check('aliyun CLI 安装', False, f'{binary} 不在 PATH', 'brew install aliyun-cli && aliyun configure')
    else:
        version = subprocess.run([binary, 'version'], capture_output=True, text=True, timeout=10).stdout.strip()
        check('aliyun CLI 安装', True, version)
        try:
            from aliyun_cli import run_cli
            response = run_cli('dyvmsapi', 'clink-list-extens',
                               {'enterprise_id': 1, 'limit': 10}, binary=binary, dry_run=True)
            check('aliyun CLI dry-run', True, 'smart-call/clink 命令可构造（无需凭证）')
        except Exception as error:
            check('aliyun CLI dry-run', False, str(error)[:120])

    # 5. Environment knobs
    backend = os.getenv('PHONE_DIAL_BACKEND', 'asterisk')
    kb = os.getenv('KB_BACKEND') or 'openviking'
    warn(f'当前后端: PHONE_DIAL_BACKEND={backend}, KB_BACKEND={kb}',
         '真实外呼切换见 docs/MANUAL_E2E_TEST.md 阶段 C')

    failures = [r for r in RESULTS if r[1] == 'FAIL']
    for name, status, detail, hint in RESULTS:
        line = f'[{status}] {name}' + (f' — {detail}' if detail else '')
        print(line)
        if hint:
            print(f'      fix: {hint}')
    print(f'\n{len(RESULTS) - len(failures)}/{len(RESULTS)} checks passed')
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
