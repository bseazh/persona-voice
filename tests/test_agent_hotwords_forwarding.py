"""W1 Day 4：智能体领域热词提取与 STT 透传（tests/ 根目录，services/agent 归位规则）。

锁定边界：
- ``extract_agent_hotwords(agent, call_spec)``（services/task/agent_store.py）：
  subject 标签/参考型号 + 显式 ``advanced_voice.hotwords``，strip、丢非 str/单字、
  casefold 去重、首现顺序、封顶 100；
- ``extract_hotwords_from_call_task_spec(raw_spec)``（纯助手，agent.py 导入的就是它）：
  worker 接房配置里的编译规格 → STT 热词；None/空 dict/脏形状一律不抛，
  显式 ``hotwords`` 键优先，缺了/空了回落 subjects；
- ``QwenStreamingSTT(hotwords=...)``：适配器收领域热词，经 ``_normalize_hotwords``
  （max_words=100）钳制，脏/超长清单绝不打断 STT 启动；无规格会话为空元组，
  行为与今天一致；
- agent.py 把助手结果传进 STT 构造参数的那一行接线没有 LiveKit 会话不可能
  单测（任务裁定）：只在纯助手层面钉住，接线保持一行、不写切源码断言。

Run: .venv-agent/bin/python -m unittest tests/test_agent_hotwords_forwarding.py -v
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = str(Path(__file__).resolve().parents[1])
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
AGENT_DIR = str(Path(__file__).resolve().parents[1] / "services" / "agent")
if AGENT_DIR not in sys.path:
    sys.path.insert(0, AGENT_DIR)

from services.task.agent_store import (  # noqa: E402
    AgentStore,
    AgentRecord,
    extract_agent_hotwords,
    extract_hotwords_from_call_task_spec,
)
from services.task.schemas import CallTaskSpec  # noqa: E402
from qwen_streaming_stt import QwenStreamingSTT  # noqa: E402


def _task_spec(subjects: list[dict]) -> dict:
    """InquiryTaskSpec 形状的 dict（compile 校验所需的最小合法集）。"""
    return {
        "task_id": "task_hotword_test",
        "profile_id": "custom_hotword_test",
        "objective": "工作站租赁询价",
        "transaction_type": "rental",
        "subjects": subjects,
        "target_fields": [
            {"id": "f_quote", "label": "核心报价", "scope": "supplier"},
        ],
    }


def _make_agent(**kwargs) -> AgentRecord:
    """内存 AgentRecord（不落库；compile 是静态方法，无需 store 实例）。"""
    return AgentRecord(agent_id="agent_hotword_test", name="热词测试智能体", **kwargs)


class ExtractAgentHotwordsTests(unittest.TestCase):
    """extract_agent_hotwords：subjects 标签/型号 + 显式热词，去重首现、封顶 100。"""

    def test_subject_labels_and_reference_models_then_explicit_hotwords(self) -> None:
        """subjects 标签/型号先出、显式 advanced_voice.hotwords 后补；casefold 去重、丢脏项。

        task_spec 里的 subjects 走 pydantic 校验（reference_models 必须是 str 列表），
        所以空白/单字脏项用合法 str 造；非 str 脏项的容错在纯助手的 subjects 用例钉。
        """
        agent = _make_agent(
            task_spec=_task_spec([
                {
                    "id": "item_1",
                    "label": "RTX 4090",
                    "reference_models": ["42U 机柜", "联想 ThinkStation P3"],
                },
                {
                    "id": "item_2",
                    "label": "rtx 4090",  # 与首条 casefold 撞 → 丢
                    "reference_models": ["  ", "X"],  # 空白与单字 → 丢
                },
            ]),
            advanced_voice={"hotwords": ["RTX 4090", "显卡租赁", "   ", 7, None, "X"]},
        )
        call_spec = AgentStore.compile_agent_record_to_call_spec(agent)
        hotwords = extract_agent_hotwords(agent, call_spec)
        self.assertEqual(
            hotwords,
            ["RTX 4090", "42U 机柜", "联想 ThinkStation P3", "显卡租赁"],
        )

    def test_cap_at_100_first_seen_order_with_oversized_input(self) -> None:
        """subjects 10 词 + 显式 120 词 = 130 候选：截前 100，先 subjects 后显式、首现顺序。"""
        subjects = [
            {"id": f"s{i}", "label": f"型号标签{i:02d}", "reference_models": []}
            for i in range(10)
        ]
        explicit = [f"热词{i:03d}" for i in range(120)]
        agent = _make_agent(
            task_spec=_task_spec(subjects),
            advanced_voice={"hotwords": explicit},
        )
        call_spec = AgentStore.compile_agent_record_to_call_spec(agent)
        hotwords = extract_agent_hotwords(agent, call_spec)
        self.assertIsInstance(hotwords, list)
        self.assertEqual(len(hotwords), 100)
        self.assertEqual(hotwords[:10], [f"型号标签{i:02d}" for i in range(10)])
        self.assertEqual(hotwords[10], "热词000")
        self.assertEqual(hotwords[-1], "热词089")

    def test_malformed_advanced_voice_hotwords_never_raise(self) -> None:
        """advanced_voice.hotwords 非 list（42/裸字符串）→ 只取 subjects；list 内脏项丢弃，不抛。"""
        subjects = [{"id": "item_1", "label": "RTX 4090", "reference_models": []}]

        for bad_explicit in (42, "RTX 4090", None):
            agent = _make_agent(
                task_spec=_task_spec(subjects),
                advanced_voice={"hotwords": bad_explicit},
            )
            call_spec = AgentStore.compile_agent_record_to_call_spec(agent)
            self.assertEqual(extract_agent_hotwords(agent, call_spec), ["RTX 4090"])

        agent = _make_agent(
            task_spec=_task_spec(subjects),
            advanced_voice={"hotwords": ["  ", 5, None, "ok热词"]},
        )
        call_spec = AgentStore.compile_agent_record_to_call_spec(agent)
        self.assertEqual(extract_agent_hotwords(agent, call_spec), ["RTX 4090", "ok热词"])


class ExtractFromCallTaskSpecTests(unittest.TestCase):
    """extract_hotwords_from_call_task_spec：纯助手，任何脏形状不抛；显式键优先。"""

    def test_none_and_non_dict_return_empty_tuple(self) -> None:
        self.assertEqual(extract_hotwords_from_call_task_spec(None), ())
        self.assertEqual(extract_hotwords_from_call_task_spec("nope"), ())
        self.assertEqual(extract_hotwords_from_call_task_spec([]), ())
        self.assertEqual(extract_hotwords_from_call_task_spec(42), ())

    def test_empty_dict_and_missing_subjects_return_empty_tuple(self) -> None:
        self.assertEqual(extract_hotwords_from_call_task_spec({}), ())
        self.assertEqual(extract_hotwords_from_call_task_spec({"call_task_id": "c1"}), ())
        self.assertEqual(extract_hotwords_from_call_task_spec({"subjects": []}), ())
        self.assertEqual(extract_hotwords_from_call_task_spec({"subjects": None}), ())

    def test_explicit_hotwords_key_wins_over_subjects(self) -> None:
        """显式非空 hotwords 清单优先，subjects 不再回填；strip/casefold 去重、丢脏项。"""
        raw_spec = {
            "call_task_id": "c1",
            "hotwords": ["RTX 5090", " rtx 5090 ", "AI", "  ", 5, None],
            "subjects": [
                {"id": "i1", "label": "RTX 4090", "reference_models": ["42U 机柜"]},
            ],
        }
        self.assertEqual(
            extract_hotwords_from_call_task_spec(raw_spec),
            ("RTX 5090", "AI"),
        )

    def test_explicit_hotwords_empty_list_falls_back_to_subjects(self) -> None:
        """显式清单为空/清完只剩脏项 → 回落 subjects，不交空手。"""
        raw_spec = {
            "hotwords": [],
            "subjects": [
                {"id": "i1", "label": "RTX 4090", "reference_models": ["42U 机柜"]},
            ],
        }
        self.assertEqual(
            extract_hotwords_from_call_task_spec(raw_spec),
            ("RTX 4090", "42U 机柜"),
        )
        raw_spec_dirty = {
            "hotwords": ["  ", 5, None],
            "subjects": [
                {"id": "i1", "label": "RTX 4090", "reference_models": []},
            ],
        }
        self.assertEqual(
            extract_hotwords_from_call_task_spec(raw_spec_dirty),
            ("RTX 4090",),
        )

    def test_subjects_fallback_tolerates_junk_rows(self) -> None:
        """subjects 行脏数据逐字段打捞：label 非串/型号非 list 的字段跳过，行不炸整体。"""
        raw_spec = {
            "subjects": [
                {"id": "i1", "label": "RTX 4090", "reference_models": ["42U 机柜"]},
                "junk-str",
                None,
                {"label": 42, "reference_models": ["回收型号"]},
                {"reference_models": "not-a-list"},
            ],
        }
        self.assertEqual(
            extract_hotwords_from_call_task_spec(raw_spec),
            ("RTX 4090", "42U 机柜", "回收型号"),
        )

    def test_malformed_shapes_return_empty_tuple_without_raising(self) -> None:
        self.assertEqual(
            extract_hotwords_from_call_task_spec({"hotwords": 42, "subjects": 7}), ()
        )
        self.assertEqual(
            extract_hotwords_from_call_task_spec(
                {"hotwords": {"a": 1}, "subjects": {"b": 2}}
            ),
            (),
        )


class SttAdapterHotwordsTests(unittest.TestCase):
    """QwenStreamingSTT 收领域热词：_normalize_hotwords 钳制，脏/超长不打断启动。"""

    def test_accepts_hotwords_normalized_capped_and_defaults_empty(self) -> None:
        # 既有行为：QwenSTT 的 URL 分支看的是 key 形参，裸构造需要 QWEN_ASR_URL 兜底。
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "test-key", "QWEN_ASR_URL": "http://asr.test"}):
            # 无 hotwords → 空元组（无规格会话的自然默认，行为不变）。
            self.assertEqual(QwenStreamingSTT().hotwords, ())
            # 与 audit 等既有参数共存；脏项/单字/大小写撞车按 _normalize_hotwords 清洗。
            stt = QwenStreamingSTT(
                audit=None,
                hotwords=["", " ", "x", 5, None, "RTX 4090", "rtx 4090", "显卡租赁"],
            )
            self.assertEqual(stt.hotwords, ("RTX 4090", "显卡租赁"))
            # 超长清单封顶 100，绝不抛。
            oversized = QwenStreamingSTT(hotwords=[f"词{i:03d}" for i in range(150)])
            self.assertEqual(len(oversized.hotwords), 100)


class CompileFallbackTests(unittest.TestCase):
    """空 task_spec 智能体走 compile 回退分支：必须产出合法 CallTaskSpec，不炸。

    锁定一处 main 上既有的潜伏缺陷修复（热词透传测试期间发现）：回退分支原先用
    不存在的 ``TransactionType.OTHER`` 与 ``FieldSpec(key=...)`` 旧字段名，任何空
    task_spec 智能体编译即 AttributeError / ValidationError——Task 2 的 agent_id
    直拨编译会把它放大成路由 500，这里钉住回退分支的最小合法形状与热词行为。
    """

    def test_compile_agent_with_empty_task_spec_returns_valid_call_spec(self) -> None:
        """compile_agent_to_call_spec（经 get_agent 的 id 级入口）对空 task_spec 不炸。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "compile-fallback.db")
            with AgentStore(db_path=db_path) as store:
                agent = store.create_agent(name="无规格智能体")  # task_spec 默认 {}
                compiled = store.compile_agent_to_call_spec(agent.agent_id)
        self.assertIsInstance(compiled, CallTaskSpec)
        # 回退语义：单 subject、label 锚定智能体名，一个 quote_summary 目标字段。
        self.assertEqual([s.label for s in compiled.subjects], ["无规格智能体"])
        self.assertEqual([f.id for f in compiled.target_fields], ["quote_summary"])

    def test_extract_agent_hotwords_on_empty_task_spec_agent(self) -> None:
        """回退 spec 的 subject label（=智能体名）就是热词；显式词照常追加在后。"""
        agent = _make_agent(advanced_voice={"hotwords": ["租赁专线"]})
        call_spec = AgentStore.compile_agent_record_to_call_spec(agent)
        self.assertEqual(
            extract_agent_hotwords(agent, call_spec),
            ["热词测试智能体", "租赁专线"],
        )


class EmbeddedHotwordsFieldTests(unittest.TestCase):
    """CallTaskSpec 容忍拨号路由嵌入的顶层 hotwords；worker 侧助手原样消费。

    Task 2 的 dial 路由把编译好的热词嵌进 call_task 顶层；schema 的
    ``extra="forbid"`` 会让 model_validate 在 worker 接房时炸 ValidationError。
    这里钉住三件事：带嵌入键可校验（字段落模型）、worker 助手先读嵌入键
    （路由编译的词 == STT 收到的词）、不带键的旧形状照常校验且助手回落
    subjects（向后兼容）。
    """

    def _valid_spec_dump(self) -> dict:
        agent = _make_agent(
            task_spec=_task_spec([
                {"id": "i1", "label": "RTX 4090", "reference_models": []},
            ])
        )
        return AgentStore.compile_agent_record_to_call_spec(agent).model_dump(mode="json")

    def test_model_validate_accepts_embedded_hotwords(self) -> None:
        dump = self._valid_spec_dump()
        spec = CallTaskSpec.model_validate({**dump, "hotwords": ["4090", "42U"]})
        self.assertEqual(spec.hotwords, ["4090", "42U"])
        # 嵌入键经 model_dump 回到顶层（路由嵌入 → 落库/metadata → worker 读回）。
        self.assertEqual(spec.model_dump(mode="json")["hotwords"], ["4090", "42U"])

    def test_worker_helper_prefers_embedded_hotwords_over_subjects(self) -> None:
        """全链路：路由嵌入的词就是 STT 收到的词（不再现算 subjects）。"""
        raw = {**self._valid_spec_dump(), "hotwords": ["4090", "42U 机柜"]}
        self.assertEqual(extract_hotwords_from_call_task_spec(raw), ("4090", "42U 机柜"))

    def test_spec_without_key_validates_and_helper_falls_back(self) -> None:
        """不带键的旧形状（Task 2 之前落库的规格）照常校验；助手回落 subjects。"""
        dump = self._valid_spec_dump()
        dump.pop("hotwords", None)
        spec = CallTaskSpec.model_validate(dump)
        self.assertIsNone(spec.hotwords)  # None = 不透传
        self.assertEqual(extract_hotwords_from_call_task_spec(dump), ("RTX 4090",))


if __name__ == "__main__":
    unittest.main()
