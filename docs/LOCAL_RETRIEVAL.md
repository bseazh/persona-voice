# 本地双路检索知识库（pgsql 关键词 + PGVector 向量 + 重排）

## 定位

`search_procurement_knowledge` 工具新增本地检索后端，与 OpenViking 云端检索（`procurement_knowledge.py`）
保持完全相同的工具契约（同名、同入参、同输出 JSON、同审计事件），通过 `KB_BACKEND` 切换：

| KB_BACKEND | 行为 |
|---|---|
| `openviking`（默认） | 现状不变：OpenViking 云端检索 |
| `local_dual` | 仅本地：pgsql 关键词路 + pgvector 向量路 |
| `auto` | 本地优先（毫秒级），`no_evidence`/`unavailable` 时回落云端 |

## 架构

```
问句 → retrieval_query 别名扩展（phone 1600 → Phoenix 1600 候选）
  ├─ 关键词路: jieba 分词 → to_tsquery('simple', a|b|c) → ts_rank（GIN tsv）
  │            无命中时 pg_trgm similarity 兜底（错别字/未分词）
  ├─ 向量路:   查询 embedding（LRU 缓存）→ pgvector HNSW 余弦
  └─ asyncio.gather 并行 → RRF(k=60) 融合 → 重排 → 型号优先（prefer_models）→ Top-3
```

重排公式：`0.15·向量 + 0.25·关键词 + 0.05·RRF + 0.10·标题命中 + 0.45·查询词覆盖率`，
向量/关键词分数在同批候选内 min-max 归一化（消除短文档余弦偏置）。查询中出现明确型号
（Phoenix 2100 等）时，其它型号文档不得进入结果（与云端 `normalize()` 口径一致）。

## 延迟收益

云端 OpenViking：HTTP 往返 + 5s 超时预算（正常数百毫秒，出口抖动时不可控）。
本地双路：asyncpg 热连接池 + 并行 gather + HNSW ANN，**约 5-40ms**（E2E 预算 <300ms）；
同会话重复问句走 120s TTL 缓存（<50ms）；ASR 部分结果可经 `DualRetriever.prefetch`
推测预取，final 相似 ≥0.85 直接复用（省一整趟检索）。

## 部署

```bash
pip install -r services/agent/requirements-pg.txt        # asyncpg + jieba
docker run -d --name persona-pg -p 15432:5432 -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=persona_voice pgvector/pgvector:pg16
python scripts/ingest-procurement-pg.py --init --recreate
# .env: KB_BACKEND=auto
```

注意：换 embedding 后端（如 openai 1024 维）须同步调整 `ops/pg/001_init.sql` 的 `vector(256)` 维度并 `--recreate` 重灌；常规重灌脚本会按文档清理旧分块（uri 前缀 DELETE），无需 --recreate。

Schema 见 `ops/pg/`（001 建表 + 002 双路索引：tsv GIN / trgm GIN / HNSW）。
embedding 默认 `hashing`（离线确定性，零网络依赖）；生产可设 `KB_EMBED_BACKEND=openai`
接入 OpenAI 兼容 /embeddings（换模型后需重新入库）。

## E2E

`tests/test_kb_pg_e2e.py`：真实 Postgres+pgvector 上建表 → 全量语料入库 → 双路命中断言
（vector_hits/keyword_hits ≥1）、型号正确性（问 2100 不返回 1600/3300）、工具契约 JSON、
缓存命中 <50ms、检索 <300ms、迁移索引存在性。无数据库/依赖时自动 skip。
