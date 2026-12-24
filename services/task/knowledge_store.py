"""CCGPT S3 Knowledge Base, Sentence-Boundary Document Chunker, Intention Tag Groups, and Prompt Templates.

Reuses the existing SQLite database managed by ``services.task.runtime.checkpointer.SQLiteCheckpointer``:
- ``knowledge_bases``
- ``kb_items``
- ``intention_groups``
- ``prompt_templates``
And searches both manual ``kb_items`` and P4 approved ``kb_candidates`` (``status='approved'``).
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from services.task.runtime.checkpointer import SQLiteCheckpointer

DEFAULT_INTENTION_TAGS: list[dict[str, Any]] = [
    {"grade": "A", "label": "高意向", "color": "#33b028", "keywords": ["有现货", "含税", "加微信", "发报价"]},
    {"grade": "B", "label": "较明确", "color": "#4f7afd", "keywords": ["可以做", "大概", "问一下"]},
    {"grade": "C", "label": "一般接触", "color": "#7f838f", "keywords": ["发资料", "先看看"]},
    {"grade": "D", "label": "待重呼", "color": "#ffb025", "keywords": ["开会", "在忙", "晚点打"]},
    {"grade": "E", "label": "无意向", "color": "#ff5050", "keywords": ["不做", "不需要", "别打了"]},
    {"grade": "F", "label": "无效/小助理", "color": "#6e6efb", "keywords": ["错号", "语音信箱", "小助理"]},
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _split_sentences(text: str) -> list[str]:
    """Split text into sentence/paragraph segments preserving trailing punctuation."""
    parts = re.split(r"(?<=[。\n！？!?])", text)
    return [p for p in parts if p and p.strip()]


def chunk_document(
    content: str,
    *,
    max_chars: int = 500,
    overlap: int = 50,
) -> list[str]:
    """Chunk a document along Chinese sentence/paragraph boundaries (max 500 chars, ~50 overlap).

    Raises ``ValueError("empty_document")`` if content is empty or whitespace-only.
    """
    raw = (content or "").strip()
    if not raw:
        raise ValueError("empty_document")
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap < 0:
        overlap = 0

    segments = _split_sentences(raw)
    if not segments:
        raise ValueError("empty_document")

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    def _flush() -> None:
        nonlocal current, current_len
        if current:
            chunk = "".join(current).strip()
            if chunk:
                chunks.append(chunk)
        # Seed next chunk with trailing sentence(s) up to overlap chars
        if overlap > 0 and current:
            tail: list[str] = []
            tail_len = 0
            for seg in reversed(current):
                if tail_len + len(seg) <= overlap or not tail:
                    # Only include overlap segment if it is reasonably small
                    if len(seg) <= max(overlap * 2, 120):
                        tail.insert(0, seg)
                        tail_len += len(seg)
                    else:
                        break
                else:
                    break
            current = tail
            current_len = sum(len(s) for s in current)
        else:
            current = []
            current_len = 0

    for seg in segments:
        # Handle a single sentence longer than max_chars gracefully by hard-slicing only as last resort.
        if len(seg) > max_chars:
            if current:
                _flush()
                current = []
                current_len = 0
            start = 0
            while start < len(seg):
                piece = seg[start : start + max_chars].strip()
                if piece:
                    chunks.append(piece)
                start += max(1, max_chars - overlap)
            continue

        if current and current_len + len(seg) > max_chars:
            _flush()
            # If overlap plus new seg still exceeds max_chars, drop overlap for this boundary.
            if current_len + len(seg) > max_chars:
                current = []
                current_len = 0

        current.append(seg)
        current_len += len(seg)

    if current:
        final = "".join(current).strip()
        if final and (not chunks or final != chunks[-1]):
            chunks.append(final)

    return chunks


class KnowledgeStore:
    """SQLite-backed store for knowledge bases, QA/chunk items, intention groups, and prompt templates."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._cp = SQLiteCheckpointer(db_path=db_path)
        self.db_path = self._cp.db_path
        self._ensure_default_intention_group()

    @property
    def conn(self):
        return self._cp.connection

    def close(self) -> None:
        self._cp.close()

    def __enter__(self) -> "KnowledgeStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _ensure_default_intention_group(self) -> None:
        row = self.conn.execute(
            "SELECT 1 FROM intention_groups WHERE group_id = 'default' LIMIT 1"
        ).fetchone()
        if row is not None:
            return
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO intention_groups (
                    group_id, name, scope, is_default, fallback_grade, tags_json, created_at, updated_at
                )
                VALUES ('default', '默认公共意向组', 'public', 1, 'C', ?, ?, ?)
                """,
                (json.dumps(DEFAULT_INTENTION_TAGS, ensure_ascii=False), now, now),
            )

    # ------------------------------------------------------------------
    # Knowledge Bases & Items
    # ------------------------------------------------------------------

    def save_knowledge_base(
        self,
        *,
        name: str,
        description: str = "",
        kb_id: str | None = None,
        sort_order: int = 0,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("knowledge base name is required")
        kid = str(kb_id or "").strip() or f"kb_{uuid.uuid4().hex[:10]}"
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO knowledge_bases (kb_id, name, description, sort_order, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(kb_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    sort_order = excluded.sort_order,
                    updated_at = excluded.updated_at
                """,
                (kid, clean_name, str(description or ""), int(sort_order), now, now),
            )
        row = self.conn.execute("SELECT * FROM knowledge_bases WHERE kb_id = ?", (kid,)).fetchone()
        return {
            "kb_id": row["kb_id"],
            "name": row["name"],
            "description": row["description"],
            "sort_order": int(row["sort_order"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_knowledge_bases(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT kb.*, COUNT(i.item_id) AS item_count
            FROM knowledge_bases kb
            LEFT JOIN kb_items i ON i.kb_id = kb.kb_id
            GROUP BY kb.kb_id
            ORDER BY kb.sort_order ASC, kb.updated_at DESC, kb.kb_id ASC
            """
        ).fetchall()
        return [
            {
                "kb_id": r["kb_id"],
                "name": r["name"],
                "description": r["description"],
                "sort_order": int(r["sort_order"]),
                "item_count": int(r["item_count"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def delete_knowledge_base(self, kb_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM knowledge_bases WHERE kb_id = ?", (kb_id,))
        return cur.rowcount > 0

    def add_qa_item(
        self,
        kb_id: str,
        *,
        question: str,
        answer: str,
    ) -> dict[str, Any]:
        q = str(question or "").strip()
        a = str(answer or "").strip()
        if not q or not a:
            raise ValueError("question and answer are required")
        item_id = f"kbi_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO kb_items (
                    item_id, kb_id, kind, title, question, content, chunk_index, source, created_at, updated_at
                )
                VALUES (?, ?, 'qa', ?, ?, ?, 0, 'manual_qa', ?, ?)
                """,
                (item_id, kb_id, q[:80], q, a, now, now),
            )
        return {
            "item_id": item_id,
            "kb_id": kb_id,
            "kind": "qa",
            "title": q[:80],
            "question": q,
            "content": a,
            "chunk_index": 0,
            "source": "manual_qa",
            "created_at": now,
            "updated_at": now,
        }

    def add_document(
        self,
        kb_id: str,
        *,
        title: str,
        content: str,
        max_chars: int = 500,
        overlap: int = 50,
    ) -> list[dict[str, Any]]:
        chunks = chunk_document(content, max_chars=max_chars, overlap=overlap)
        clean_title = str(title or "").strip() or "未命名文档"
        now = _utc_now_iso()
        created: list[dict[str, Any]] = []
        with self.conn:
            for idx, chunk in enumerate(chunks):
                item_id = f"kbi_{uuid.uuid4().hex[:12]}"
                self.conn.execute(
                    """
                    INSERT INTO kb_items (
                        item_id, kb_id, kind, title, question, content, chunk_index, source, created_at, updated_at
                    )
                    VALUES (?, ?, 'doc_chunk', ?, '', ?, ?, 'document_chunk', ?, ?)
                    """,
                    (item_id, kb_id, clean_title, chunk, idx, now, now),
                )
                created.append(
                    {
                        "item_id": item_id,
                        "kb_id": kb_id,
                        "kind": "doc_chunk",
                        "title": clean_title,
                        "question": "",
                        "content": chunk,
                        "chunk_index": idx,
                        "source": "document_chunk",
                        "created_at": now,
                        "updated_at": now,
                    }
                )
        return created

    def list_kb_items(self, *, kb_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if kb_id:
            rows = self.conn.execute(
                """
                SELECT * FROM kb_items
                WHERE kb_id = ?
                ORDER BY updated_at DESC, chunk_index ASC, item_id ASC
                LIMIT ?
                """,
                (kb_id, int(limit)),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT * FROM kb_items
                ORDER BY updated_at DESC, chunk_index ASC, item_id ASC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [
            {
                "item_id": r["item_id"],
                "kb_id": r["kb_id"],
                "kind": r["kind"],
                "title": r["title"],
                "question": r["question"],
                "content": r["content"],
                "chunk_index": int(r["chunk_index"]),
                "source": r["source"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def delete_kb_item(self, item_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM kb_items WHERE item_id = ?", (item_id,))
        return cur.rowcount > 0

    def search_kb(
        self,
        query: str,
        *,
        kb_id: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Offline substring + token overlap search across manual kb_items and P4 approved kb_candidates."""
        q = (query or "").strip().lower()
        if not q:
            return []

        tokens = [t for t in re.split(r"[\s，。？！、,?!]+", q) if t]

        def _score_text(text: str) -> int:
            low = (text or "").lower()
            if not low:
                return 0
            if q in low:
                return 100
            score = 0
            # Bigram overlap for Chinese queries without spaces
            bigrams = {q[i : i + 2] for i in range(max(0, len(q) - 1))}
            if bigrams:
                hits = sum(1 for bg in bigrams if bg in low)
                if hits >= 2:
                    score += hits * 5
            for tok in tokens:
                if tok in low:
                    score += 10
            return score

        results: list[dict[str, Any]] = []

        # 1. Manual QA & document chunks
        for item in self.list_kb_items(kb_id=kb_id, limit=500):
            combined = f"{item['title']} {item['question']} {item['content']}"
            score = _score_text(combined)
            if score > 0:
                results.append(
                    {
                        "id": item["item_id"],
                        "kb_id": item["kb_id"],
                        "source": item["source"],
                        "title": item["title"],
                        "question": item["question"],
                        "content": item["content"],
                        "score": score,
                    }
                )

        # 2. P4 approved kb_candidates ONLY (pending/rejected are never exposed)
        cand_rows = self.conn.execute(
            "SELECT * FROM kb_candidates WHERE status = 'approved' ORDER BY reviewed_at DESC"
        ).fetchall()
        for r in cand_rows:
            combined = f"{r['question']} {r['answer_draft']}"
            score = _score_text(combined)
            if score > 0:
                results.append(
                    {
                        "id": r["candidate_id"],
                        "kb_id": "approved_candidates",
                        "source": "kb_candidate_approved",
                        "title": r["question"][:80],
                        "question": r["question"],
                        "content": r["answer_draft"],
                        "score": score,
                    }
                )

        results.sort(key=lambda x: (-x["score"], x["id"]))
        return results[: int(limit)]

    # ------------------------------------------------------------------
    # Intention Tag Groups
    # ------------------------------------------------------------------

    def list_intention_groups(self, *, scope: str | None = None) -> list[dict[str, Any]]:
        if scope in ("personal", "public"):
            rows = self.conn.execute(
                "SELECT * FROM intention_groups WHERE scope = ? ORDER BY is_default DESC, updated_at DESC",
                (scope,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM intention_groups ORDER BY is_default DESC, updated_at DESC"
            ).fetchall()
        return [
            {
                "group_id": r["group_id"],
                "name": r["name"],
                "scope": r["scope"],
                "is_default": bool(r["is_default"]),
                "fallback_grade": r["fallback_grade"],
                "tags": json.loads(r["tags_json"] or "[]"),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def save_intention_group(
        self,
        *,
        name: str,
        scope: Literal["personal", "public"] = "public",
        fallback_grade: str = "C",
        tags: list[dict[str, Any]] | None = None,
        group_id: str | None = None,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("intention group name is required")
        gid = str(group_id or "").strip() or f"ig_{uuid.uuid4().hex[:10]}"
        clean_scope = "personal" if scope == "personal" else "public"
        clean_fallback = str(fallback_grade or "C").strip().upper()
        if clean_fallback not in ("A", "B", "C", "D", "E", "F"):
            clean_fallback = "C"
        tags_list = list(tags) if tags is not None else list(DEFAULT_INTENTION_TAGS)
        is_default = 1 if gid == "default" else 0
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO intention_groups (
                    group_id, name, scope, is_default, fallback_grade, tags_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(group_id) DO UPDATE SET
                    name = excluded.name,
                    scope = excluded.scope,
                    fallback_grade = excluded.fallback_grade,
                    tags_json = excluded.tags_json,
                    updated_at = excluded.updated_at
                """,
                (
                    gid,
                    clean_name,
                    clean_scope,
                    is_default,
                    clean_fallback,
                    json.dumps(tags_list, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        row = self.conn.execute("SELECT * FROM intention_groups WHERE group_id = ?", (gid,)).fetchone()
        return {
            "group_id": row["group_id"],
            "name": row["name"],
            "scope": row["scope"],
            "is_default": bool(row["is_default"]),
            "fallback_grade": row["fallback_grade"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def delete_intention_group(self, group_id: str) -> bool:
        row = self.conn.execute(
            "SELECT is_default FROM intention_groups WHERE group_id = ?",
            (group_id,),
        ).fetchone()
        if row is None:
            return False
        if bool(row["is_default"]):
            raise ValueError("cannot_delete_default_group")
        with self.conn:
            cur = self.conn.execute("DELETE FROM intention_groups WHERE group_id = ?", (group_id,))
        return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Prompt Templates
    # ------------------------------------------------------------------

    def list_prompt_templates(self, *, category: str | None = None) -> list[dict[str, Any]]:
        if category:
            rows = self.conn.execute(
                "SELECT * FROM prompt_templates WHERE category = ? ORDER BY updated_at DESC, template_id ASC",
                (category.strip(),),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM prompt_templates ORDER BY updated_at DESC, template_id ASC"
            ).fetchall()
        return [
            {
                "template_id": r["template_id"],
                "name": r["name"],
                "category": r["category"],
                "description": r["description"],
                "content": r["content"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def save_prompt_template(
        self,
        *,
        name: str,
        content: str,
        category: str = "outbound",
        description: str = "",
        template_id: str | None = None,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        clean_content = str(content or "").strip()
        if not clean_name or not clean_content:
            raise ValueError("prompt template name and content are required")
        tid = str(template_id or "").strip() or f"pt_{uuid.uuid4().hex[:10]}"
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO prompt_templates (
                    template_id, name, category, description, content, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(template_id) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    description = excluded.description,
                    content = excluded.content,
                    updated_at = excluded.updated_at
                """,
                (
                    tid,
                    clean_name,
                    str(category or "outbound").strip(),
                    str(description or ""),
                    clean_content,
                    now,
                    now,
                ),
            )
        row = self.conn.execute("SELECT * FROM prompt_templates WHERE template_id = ?", (tid,)).fetchone()
        return {
            "template_id": row["template_id"],
            "name": row["name"],
            "category": row["category"],
            "description": row["description"],
            "content": row["content"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def delete_prompt_template(self, template_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM prompt_templates WHERE template_id = ?", (template_id,))
        return cur.rowcount > 0
