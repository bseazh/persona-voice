"""TDD tests for the spider_robot_bracket inquiry profile and sim script."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from services.conversation.eval_script_store import EvalExpectations
from services.conversation.prompt_builder import (
    build_chat_brain_prompt,
    render_opening_template,
)
from services.conversation.simulated_call import load_script_config
from services.task.agent_store import AgentStore
from services.task.main_agent.compiler import compile_call_tasks
from services.task.main_agent.intake import load_profile
from services.task.schemas import (
    CallTaskSpec,
    InquiryTaskSpec,
    SupplierRef,
    TransactionType,
)
from services.task.schemas.prompt_config import _VERBATIM_LINE_RE


REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_GUIDELINES_PATH = (
    REPO_ROOT / "services" / "task" / "profiles" / "_base_phone_guidelines.json"
)
SIM_SCRIPT_PATH = (
    REPO_ROOT / "scripts" / "sim-scripts" / "spider-bracket-flexible-wechat.json"
)


class SpiderRobotBracketProfileTests(unittest.TestCase):
    def _build_call_task(
        self,
        spec: InquiryTaskSpec,
        *,
        supplier_name: str = "郑州欧士玛科技有限公司",
        phone: str = "13800000000",
    ) -> CallTaskSpec:
        supplier = SupplierRef(
            supplier_id="sup_test_01",
            name=supplier_name,
            phone=phone,
        )
        return compile_call_tasks(spec, [supplier])[0]

    def test_load_profile_returns_valid_spider_robot_bracket_spec(self) -> None:
        spec = load_profile("spider_robot_bracket")
        self.assertIsInstance(spec, InquiryTaskSpec)
        self.assertEqual(spec.profile_id, "spider_robot_bracket")
        self.assertEqual(spec.transaction_type, TransactionType.CUSTOM_MANUFACTURING)
        self.assertIsNotNone(spec.prompt_config)
        assert spec.prompt_config is not None
        self.assertEqual(spec.prompt_config.decision_mode, "llm_driven")
        self.assertTrue(spec.prompt_config.inherit_base_guidelines)
        self.assertEqual(
            spec.prompt_config.opening_template,
            "你好，请问是{supplier_short}吗？",
        )

        field_ids = [f.id for f in spec.target_fields]
        for expected_field in ("can_make", "price_quote", "lead_time", "drawing_contact"):
            self.assertIn(expected_field, field_ids)

        subject_blob = json.dumps(
            [s.model_dump() for s in spec.subjects], ensure_ascii=False
        )
        self.assertIn("勃肯特", subject_blob)
        self.assertIn("D-1200", subject_blob)
        self.assertIn("蜘蛛手支架", subject_blob)

    def test_inherit_base_guidelines_merges_all_16_base_ids_without_verbatim_scripts(
        self,
    ) -> None:
        base_raw = json.loads(BASE_GUIDELINES_PATH.read_text(encoding="utf-8"))
        base_ids = [g["id"] for g in base_raw["guidelines"]]
        self.assertEqual(len(base_ids), 16)

        spec = load_profile("spider_robot_bracket")
        assert spec.prompt_config is not None
        loaded_by_id = {g.id: g for g in spec.prompt_config.guidelines}

        for base_id in base_ids:
            self.assertIn(base_id, loaded_by_id, f"missing base guideline: {base_id}")

        self.assertIn("spoken_wording", loaded_by_id)
        self.assertIn("wechat_pitch", loaded_by_id)
        # wechat_pitch should be overridden by spider_robot_bracket (not base)
        self.assertNotEqual(loaded_by_id["wechat_pitch"].from_, "base")

        for g in spec.prompt_config.guidelines:
            self.assertIsNone(
                _VERBATIM_LINE_RE.search(g.when or ""),
                f"verbatim script in {g.id}.when",
            )
            self.assertIsNone(
                _VERBATIM_LINE_RE.search(g.do or ""),
                f"verbatim script in {g.id}.do",
            )

    def test_compiled_chat_brain_prompt_within_1200_char_limit(self) -> None:
        spec = load_profile("spider_robot_bracket")
        call_task = self._build_call_task(spec)
        prompt = build_chat_brain_prompt(call_task)
        self.assertGreater(len(prompt), 100)
        self.assertLessEqual(
            len(prompt),
            1200,
            f"compiled prompt too long: {len(prompt)} chars > 1200",
        )
        self.assertIn("蜘蛛手支架", prompt)
        self.assertIn("D-1200", prompt)

    def test_render_opening_template_for_supplier_and_preview(self) -> None:
        spec = load_profile("spider_robot_bracket")
        osmi_task = self._build_call_task(spec, supplier_name="郑州欧士玛科技有限公司")
        self.assertEqual(
            render_opening_template(osmi_task),
            "你好，请问是郑州欧士玛吗？",
        )

        preview_task = self._build_call_task(spec, supplier_name="智回")
        self.assertEqual(
            render_opening_template(preview_task),
            "你好，请问是智回吗？",
        )

    def test_agent_store_create_from_request_and_compile_to_call_spec(self) -> None:
        store = AgentStore(":memory:")

        # 1) Clone from spider_robot_bracket profile and compile
        cloned = store.clone_from_profile(
            "spider_robot_bracket", name="蜘蛛手支架询价测试"
        )
        self.assertEqual(cloned.source_profile_id, "spider_robot_bracket")
        self.assertLessEqual(len(cloned.system_prompt), 1200)
        supplier = SupplierRef(
            supplier_id="sup_osmi",
            name="郑州欧士玛科技有限公司",
            phone="13800000000",
        )
        cloned_call = store.compile_agent_record_to_call_spec(cloned, supplier=supplier)
        self.assertIsInstance(cloned_call, CallTaskSpec)
        self.assertEqual(cloned_call.supplier.supplier_id, "sup_osmi")
        self.assertEqual(
            render_opening_template(cloned_call),
            "你好，请问是郑州欧士玛吗？",
        )

        # 2) create_from_request (offline intake) auto-matches spider_robot_bracket
        created = store.create_from_request(
            "找蜘蛛手支架厂家，适配勃肯特 D-1200（BKT-D-1200[4-05]）三加一轴并联机器人，我方有图纸，问能不能做、价格多少、能否一周内供货",
            direction="outbound",
            mode="offline",
        )
        self.assertEqual(created.source_profile_id, "spider_robot_bracket")
        self.assertEqual(created.intake_source, "profile")
        self.assertTrue(created.name.strip())
        self.assertLessEqual(len(created.system_prompt), 1200)
        created_call = store.compile_agent_record_to_call_spec(created, supplier=supplier)
        self.assertIsInstance(created_call, CallTaskSpec)
        self.assertEqual(created_call.supplier.supplier_id, "sup_osmi")
        self.assertEqual(
            render_opening_template(created_call),
            "你好，请问是郑州欧士玛吗？",
        )

    def test_sim_script_is_valid_json_with_turns_and_expectations(self) -> None:
        self.assertTrue(SIM_SCRIPT_PATH.exists(), f"missing {SIM_SCRIPT_PATH}")
        data = json.loads(SIM_SCRIPT_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)

        # Compatible with sim_call.py (load_script_config -> lines)
        cfg = load_script_config(SIM_SCRIPT_PATH)
        self.assertGreaterEqual(len(cfg["lines"]), 4)

        # Compatible with eval_scripts (turns + expectations)
        self.assertIn("turns", data)
        self.assertIsInstance(data["turns"], list)
        self.assertGreaterEqual(len(data["turns"]), 4)
        for turn in data["turns"]:
            self.assertIn("speaker", turn)
            self.assertIn("text", turn)
            self.assertTrue(str(turn["text"]).strip())

        self.assertIn("expectations", data)
        exp = EvalExpectations.model_validate(data["expectations"])
        self.assertIsNotNone(exp.must_not_hangup_before_turn)
        self.assertGreaterEqual(exp.must_not_hangup_before_turn or 0, 4)


if __name__ == "__main__":
    unittest.main()
