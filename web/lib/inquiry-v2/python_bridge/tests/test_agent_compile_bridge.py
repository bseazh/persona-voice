"""0-token deterministic bridge tests for the W1 Day 3 ``agent-compile-spec`` command.

锁定边界（网页试麦令牌路由的桥接层）：
- driver 暴露 1 个新命令 ``agent-compile-spec``，输入 ``{agent_id, supplier?, db_path?}``，
  输出 ``{ok: True, call_task: dict, hotwords: list[str]}``；
- 编译委托 ``AgentStore.compile_agent_record_to_call_spec``（CallTaskSpec.model_dump），
  未知 agent_id 透传 store 的 ``ValueError: Unknown agent: ...`` → 桥统一 ``ok:false``；
- agent 的 ``opening_template`` 空白 → ``ValueError: opening_template_required``
  （与 agents_publish 同款守卫，路由映射 400）；
- hotwords（W1 Day 4 Stage 3 起）来自 ``extract_agent_hotwords``：档案 subjects
  的标签/参考型号 + 显式 ``advanced_voice.hotwords``，strip、casefold 去重、
  丢空白/脏项、保持首现顺序、封顶 100；
- supplier 可选透传（SupplierRef 形状的 dict），不传用 preview 默认供应商。

Run: .venv-agent/bin/python -m unittest web/lib/inquiry-v2/python_bridge/tests/test_agent_compile_bridge.py -v
"""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

DRIVER_PATH = Path(__file__).resolve().parents[1] / "driver.py"


def _load_driver():
    spec = importlib.util.spec_from_file_location("inquiry_v2_driver", DRIVER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


driver = _load_driver()

from services.task.agent_store import AgentStore  # noqa: E402

COMMAND = "agent-compile-spec"


def _make_agent(db_path: str, **kwargs):
    """同一 SQLite 里造一个克隆智能体（对齐既有桥接测试的建档方式）。"""
    with AgentStore(db_path=db_path) as store:
        agent = store.clone_from_profile("workstation_rental_dual", name="试麦编译测试智能体")
        if kwargs.get("advanced_voice") is not None:
            agent = agent.model_copy(
                update={
                    "advanced_voice": {
                        **agent.advanced_voice,
                        **kwargs["advanced_voice"],
                    }
                }
            )
            store.save_agent(agent)
        if kwargs.get("opening_template") is not None:
            agent = agent.model_copy(update={"opening_template": kwargs["opening_template"]})
            store.save_agent(agent)
        return agent


class AgentCompileSpecCommandTests(unittest.TestCase):
    """命令注册 + 编译输出 + hotwords 最小提取 + 两条 ValueError 映射。"""

    def _run_main(self, payload: dict) -> tuple[int, dict]:
        """走 driver.main 的真实线协议（stdin JSON → stdout JSON），与 runDriver 同形。"""
        import io
        import json as jsonlib
        from unittest.mock import patch

        with patch("sys.stdin", io.StringIO(jsonlib.dumps(payload))), \
                patch("sys.stdout", new_callable=io.StringIO) as fake_out:
            code = driver.main(["driver.py", COMMAND])
        return code, jsonlib.loads(fake_out.getvalue())

    def test_command_registered(self) -> None:
        self.assertIn(COMMAND, driver.COMMANDS)

    def test_compile_returns_call_task_and_default_supplier(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-bridge.db")
            agent = _make_agent(db_path)
            out = driver.COMMANDS[COMMAND]({"agent_id": agent.agent_id, "db_path": db_path})
            self.assertTrue(out.get("ok"), out)
            call_task = out["call_task"]
            self.assertIsInstance(call_task, dict)
            self.assertEqual(call_task["call_task_id"], f"call_{agent.agent_id}")
            # 编译规格带 prompt_config（开场白从 agent 记录带入）。
            self.assertEqual(
                call_task["prompt_config"]["opening_template"], agent.opening_template
            )
            # 不传 supplier → preview 默认供应商（19221659824 白名单测试号）。
            self.assertEqual(call_task["supplier"]["supplier_id"], "sup_preview")
            self.assertEqual(call_task["supplier"]["phone"], "19221659824")
            # W1 Day 4 (Stage 3)：hotwords 升级为 extract_agent_hotwords（subjects
            # 标签/型号 + 显式 advanced_voice.hotwords，封顶 100）。克隆智能体未配
            # 显式词也得 subject 派生词——原「未配置 → 空清单」断言随规格升级改钉
            # 新契约（绝不编造 subjects/显式词之外的内容），细节见下方 subjects 用例。
            self.assertEqual(out["hotwords"], [
                "低配版 · RTX 4070 塔式工作站",
                "联想 ThinkStation P3",
                "戴尔 Precision 3680",
                "惠普 Z 系列",
                "高配版 · RTX 4090 塔式工作站",
                "联想 ThinkStation P5/P7",
                "戴尔 Precision 5860",
                "浪潮/华为塔式工作站",
            ])

    def test_supplier_passthrough(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-bridge-supplier.db")
            agent = _make_agent(db_path)
            out = driver.COMMANDS[COMMAND](
                {
                    "agent_id": agent.agent_id,
                    "db_path": db_path,
                    "supplier": {
                        "supplier_id": "sup_web_test",
                        "name": "网页试麦供应商",
                        "phone": "19221659824",
                    },
                }
            )
            self.assertTrue(out.get("ok"), out)
            self.assertEqual(out["call_task"]["supplier"]["name"], "网页试麦供应商")

    def test_hotwords_minimal_extraction_dedupe_and_strip(self) -> None:
        """显式 advanced_voice.hotwords：strip、casefold 去重、丢空白/脏项/单字、首现顺序。

        W1 Day 4 (Stage 3) 起 hotwords = subjects 标签/型号在前、显式词在后
        （extract_agent_hotwords），本例沿用原显式词清单，钉住显式词段的清洗语义
        不变（原「仅显式词」断言随规格升级改钉新契约）。
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-bridge-hotwords.db")
            agent = _make_agent(
                db_path,
                advanced_voice={"hotwords": [" 4090 ", "4090", "显卡租赁", "  ", 42, "RTX"]},
            )
            out = driver.COMMANDS[COMMAND]({"agent_id": agent.agent_id, "db_path": db_path})
            self.assertTrue(out.get("ok"), out)
            self.assertEqual(out["hotwords"], [
                "低配版 · RTX 4070 塔式工作站",
                "联想 ThinkStation P3",
                "戴尔 Precision 3680",
                "惠普 Z 系列",
                "高配版 · RTX 4090 塔式工作站",
                "联想 ThinkStation P5/P7",
                "戴尔 Precision 5860",
                "浪潮/华为塔式工作站",
                "4090",
                "显卡租赁",
                "RTX",
            ])

    def test_hotwords_include_subject_tokens_and_explicit(self) -> None:
        """W1 Day 4 (Stage 3)：subjects 标签/型号进 hotwords，显式词排在 subjects 之后。

        档案 subjects 的 label 与 reference_models 全部按首现顺序入列；显式
        advanced_voice.hotwords 去重后追加在后；与 subject 词 casefold 撞车的显式词
        只保留首现；单字与脏项丢弃。封顶 100 由 extract_agent_hotwords 单元测试钉住。
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-bridge-hotwords-subjects.db")
            agent = _make_agent(
                db_path,
                advanced_voice={
                    "hotwords": ["租赁专线", "联想 ThinkStation P3", " x ", 42, None]
                },
            )
            out = driver.COMMANDS[COMMAND]({"agent_id": agent.agent_id, "db_path": db_path})
            self.assertTrue(out.get("ok"), out)
            self.assertEqual(out["hotwords"], [
                "低配版 · RTX 4070 塔式工作站",
                "联想 ThinkStation P3",
                "戴尔 Precision 3680",
                "惠普 Z 系列",
                "高配版 · RTX 4090 塔式工作站",
                "联想 ThinkStation P5/P7",
                "戴尔 Precision 5860",
                "浪潮/华为塔式工作站",
                "租赁专线",
            ])

    def test_unknown_agent_maps_to_store_value_error(self) -> None:
        """未知 agent → 命令层抛 store 同文案 ValueError；线协议层变 {ok:false, error}。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-bridge-unknown.db")
            with self.assertRaises(ValueError) as ctx:
                driver.COMMANDS[COMMAND](
                    {"agent_id": "agt-does-not-exist", "db_path": db_path}
                )
            self.assertEqual(str(ctx.exception), "Unknown agent: agt-does-not-exist")
            code, wire = self._run_main({"agent_id": "agt-does-not-exist", "db_path": db_path})
            self.assertEqual(code, 1)
            self.assertFalse(wire.get("ok"))
            self.assertIn("ValueError: Unknown agent: agt-does-not-exist", wire.get("error", ""))

    def test_blank_opening_template_is_rejected(self) -> None:
        """opening_template 空白 → ValueError: opening_template_required（路由映射 400）。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-bridge-blank-opening.db")
            agent = _make_agent(db_path, opening_template="   ")
            with self.assertRaises(ValueError) as ctx:
                driver.COMMANDS[COMMAND]({"agent_id": agent.agent_id, "db_path": db_path})
            self.assertEqual(str(ctx.exception), "opening_template_required")
            code, wire = self._run_main({"agent_id": agent.agent_id, "db_path": db_path})
            self.assertEqual(code, 1)
            self.assertFalse(wire.get("ok"))
            self.assertIn("opening_template_required", wire.get("error", ""))


if __name__ == "__main__":
    unittest.main()
