-- Dual-path upgrade: keyword (tsvector GIN + pg_trgm) and vector (HNSW ANN) indexes.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS tsv tsvector
  GENERATED ALWAYS AS (to_tsvector('simple', keywords)) STORED;

CREATE INDEX IF NOT EXISTS idx_kb_chunks_tsv ON kb_chunks USING GIN (tsv);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_content_trgm ON kb_chunks USING GIN (content gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_hnsw ON kb_chunks
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
