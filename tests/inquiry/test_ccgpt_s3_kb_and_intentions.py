"""CCGPT S3 Task 1 tests: knowledge bases, sentence-boundary chunking, KB search, intention groups, prompt templates."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from services.delivery.crm_store import CrmStore
from services.task.knowledge_store import KnowledgeStore, chunk_document


class TestKnowledgeStore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "test-s3-kb.db")
        self.store = KnowledgeStore(db_path=self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_chunk_document_prefers_sentence_boundaries_and_caps_500_chars(self) -> None:
        # Build a ~1,250-char Chinese document made of clean sentences ending with "。"
        sentence = "我们支持全国顺丰寄送工作站设备，提供原厂三年质保与四小时上门响应服务，合同含13%增值税专用发票。"
        doc = "".join(f"第{i}条：{sentence}\n" for i in range(1, 26))
        self.assertGreater(len(doc), 1000)

        chunks = chunk_document(doc, max_chars=500, overlap=50)
        self.assertGreaterEqual(len(chunks), 3)
        for chunk in chunks:
            self.assertGreater(len(chunk), 0)
            self.assertLessEqual(len(chunk), 500)
            # Every chunk must end at a sentence/paragraph boundary or EOF, never mid-sentence.
            self.assertTrue(
                chunk.rstrip().endswith(("。", "！", "？", "!", "?", "条：", "发票。"))
                or chunk == chunks[-1],
                f"chunk did not end cleanly: {chunk[-20:]!r}",
            )

        # Adjacent chunks should overlap roughly up to 50 chars when content permits.
        self.assertTrue(
            any(ch in chunks[1][:80] for ch in ("。", "\n")),
            "expected sentence-aligned overlap context at start of second chunk",
        )

    def test_chunk_document_empty_raises_empty_document(self) -> None:
        for bad in ("", "   ", "\n\t\n"):
            with self.assertRaises(ValueError) as ctx:
                chunk_document(bad)
            self.assertEqual(str(ctx.exception), "empty_document")

        kb = self.store.save_knowledge_base(name="租赁知识库")
        with self.assertRaises(ValueError) as ctx:
            self.store.add_document(kb["kb_id"], title="空文档", content="   \n  ")
        self.assertEqual(str(ctx.exception), "empty_document")
        self.assertEqual(self.store.list_kb_items(kb_id=kb["kb_id"]), [])

    def test_kb_search_matches_approved_candidates_and_manual_qa(self) -> None:
        kb = self.store.save_knowledge_base(name="设备售后库", description="QA与审核知识")
        self.store.add_qa_item(
            kb["kb_id"],
            question="工作站停机怎么算租金？",
            answer="因设备故障导致停机期间不计收租金，两个工作日内更换同档备用机。",
        )

        # Seed one pending and one approved P4 kb_candidate
        with CrmStore(db_path=self.db_path) as crm:
            crm.add_kb_candidate("支持异地退租吗？", session_id="s1", answer_draft="支持，提前7天通知即可。")
            approved = crm.add_kb_candidate(
                "专票什么时候开具？",
                session_id="s2",
                answer_draft="付款确认后三个工作日内开具13%增值税专票。",
            )
            crm.review_kb_candidate(approved["candidate_id"], "approve")

        qa_hits = self.store.search_kb("停机怎么算租金")
        self.assertTrue(any("不计收租金" in h["content"] for h in qa_hits))
        self.assertTrue(any(h["source"] == "manual_qa" for h in qa_hits))

        approved_hits = self.store.search_kb("专票什么时候开")
        self.assertTrue(any("三个工作日内" in h["content"] for h in approved_hits))
        self.assertTrue(any(h["source"] == "kb_candidate_approved" for h in approved_hits))

        # Pending candidate must NOT appear in search results
        pending_hits = self.store.search_kb("异地退租")
        self.assertEqual(pending_hits, [])

    def test_intention_group_protects_default_group_from_deletion(self) -> None:
        groups = self.store.list_intention_groups()
        self.assertGreaterEqual(len(groups), 1)
        default_group = next(g for g in groups if g["is_default"])
        self.assertEqual(default_group["group_id"], "default")

        with self.assertRaises(ValueError) as ctx:
            self.store.delete_intention_group(default_group["group_id"])
        self.assertEqual(str(ctx.exception), "cannot_delete_default_group")

        custom = self.store.save_intention_group(
            name="租赁专用意向组",
            scope="personal",
            fallback_grade="D",
            tags=[
                {"grade": "A", "label": "高意向", "color": "#33b028", "keywords": ["有现货", "加微信"]},
                {"grade": "E", "label": "拒绝", "color": "#ff5050", "keywords": ["不需要"]},
            ],
        )
        self.assertEqual(custom["scope"], "personal")
        self.assertEqual(custom["fallback_grade"], "D")
        self.assertTrue(self.store.delete_intention_group(custom["group_id"]))

    def test_prompt_template_crud_roundtrip(self) -> None:
        saved = self.store.save_prompt_template(
            name="工作站询价简洁版",
            category="outbound",
            content="你是一名采购专员，先确认是否有现货，再核对含税价与13%专票。",
            description="适合初次摸排",
        )
        self.assertTrue(saved["template_id"].startswith("pt_"))

        listed = self.store.list_prompt_templates()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["name"], "工作站询价简洁版")

        updated = self.store.save_prompt_template(
            template_id=saved["template_id"],
            name="工作站询价简洁版 v2",
            category="outbound",
            content="简短开场后直接问4090一年租含税价、押金与交期。",
        )
        self.assertEqual(updated["template_id"], saved["template_id"])
        self.assertEqual(updated["name"], "工作站询价简洁版 v2")

        self.assertTrue(self.store.delete_prompt_template(saved["template_id"]))
        self.assertEqual(self.store.list_prompt_templates(), [])


if __name__ == "__main__":
    unittest.main()
