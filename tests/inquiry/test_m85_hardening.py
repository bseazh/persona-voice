"""M8.5 hardening tests: close-ordering, VAD profile, anti-leading prompt, docx dual-write.

Zero-token / zero-network: controller stubs and injectable HTTP transports only.
"""
from __future__ import annotations

import ast
import asyncio
import logging
import tempfile
import types as Types
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from services.inquiry.channels import LiveKitGoalAdapter
from services.inquiry.compare.feishu_writer import (
    DryRunFeishuClient,
    HttpDocxClient,
    build_memo_markdown,
    markdown_to_docx_blocks,
    make_default_docx_client,
    save_memo_local,
)
from services.inquiry.main_agent.auto_report import publish_call_results_to_feishu
from services.inquiry.main_agent import compile_call_tasks, parse_requirement
from services.inquiry.phone_agent import HeuristicRuleExtractor
from services.inquiry.phone_agent.prompt_builder import build_agent_b_system_prompt
from services.inquiry.schemas import CallResult, GoalStatus, HangupReason, OfferQuote
from services.agent.turn_profile import turn_profile

ROOT = Path(__file__).resolve().parents[2]
CONSULTATION_VOICE_PY = ROOT / "services/agent/consultation_voice.py"


def _load_controller_methods():
    """Extract real VoiceController close_room + run_before_close bodies (no livekit import)."""
    tree = ast.parse(CONSULTATION_VOICE_PY.read_text(encoding="utf-8"))
    found: dict[str, Any] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "VoiceController":
            for item in node.body:
                if (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name in ("close_room", "run_before_close")
                ):
                    found[item.name] = item
    missing = {"close_room", "run_before_close"} - set(found)
    if missing:
        raise AssertionError(f"missing methods in consultation_voice.py: {missing}")
    namespace = {
        "asyncio": asyncio,
        "logger": logging.getLogger("stub-close-room"),
        "api": SimpleNamespace(DeleteRoomRequest=lambda **kw: SimpleNamespace(**kw)),
    }
    module_ast = ast.Module(body=list(found.values()), type_ignores=[])
    exec(compile(module_ast, str(CONSULTATION_VOICE_PY), "exec"), namespace)
    return namespace["close_room"], namespace["run_before_close"]


def _make_result(transcript_turns: int = 2) -> CallResult:
    return CallResult(
        call_task_id="c1",
        parent_task_id="t1",
        supplier_id="s_a",
        supplier_name="示例甲",
        channel="l3_sip_phone",
        business_match="matched",
        hangup_reason=HangupReason.NORMAL_COMPLETION,
        offers=[
            OfferQuote(
                offer_id="low_4070",
                subject_label="低配 · RTX 4070",
                term_months=6,
                monthly_rent=1000,
                total_tax_included=6000,
                refundable_deposit=1000,
                evidence_quotes=["半年1000一个月含税"],
            )
        ],
        transcript=[
            {"turn_id": i + 1, "speaker": "supplier" if i % 2 else "agent",
             "text": "半年1000一个月含税，另外要另收200管理费" if i == 1 else "您好想了解租赁"}
            for i in range(transcript_turns)
        ],
    )


class M85CloseOrderingTests(unittest.TestCase):
    """v2_call_result 必须先于 voice.closed 落库（首通真机丢结单复盘）。"""

    def _make_controller(self, journal: Any, before_close):
        """Minimal stub exposing the attrs close_room touches, bound with real methods."""
        close_room, run_before_close = _load_controller_methods()
        ctrl = SimpleNamespace(
            closed=False,
            before_close=before_close,
            journal=journal,
            session=SimpleNamespace(shutdown=lambda **kw: None),
            ctx=SimpleNamespace(
                api=SimpleNamespace(room=SimpleNamespace(delete_room=lambda req: None))
            ),
        )
        ctrl.run_before_close = Types.MethodType(run_before_close, ctrl)
        return ctrl, close_room

    def test_close_room_runs_before_close_hook_ahead_of_closed_event(self) -> None:
        order: list[str] = []

        class StubJournal:
            def emit(self, action, payload=None):
                order.append(f"emit:{action}")

            async def flush(self):
                order.append("flush")

        async def hook():
            order.append("before_close")  # adapter.aclose 会 emit v2_call_result

        ctrl, close_room = self._make_controller(StubJournal(), hook)
        asyncio.run(close_room(ctrl, "normal_completion"))

        self.assertIn("before_close", order)
        self.assertIn("emit:closed", order)
        self.assertLess(
            order.index("before_close"),
            order.index("emit:closed"),
            "before_close（写 v2_call_result）必须发生在 emit('closed') 之前",
        )
        # closed 之后的 flush 保证两个事件都被投递后才关房
        self.assertIn("flush", order)
        self.assertLess(order.index("emit:closed"), order.index("flush"))

    def test_close_room_survives_before_close_failure(self) -> None:
        class StubJournal:
            def __init__(self):
                self.actions: list[str] = []

            def emit(self, action, payload=None):
                self.actions.append(f"emit:{action}")

            async def flush(self):
                self.actions.append("flush")

        async def broken_hook():
            raise RuntimeError("boom")

        journal = StubJournal()
        ctrl, close_room = self._make_controller(journal, broken_hook)
        asyncio.run(close_room(ctrl, "normal_completion"))
        self.assertIn("emit:closed", journal.actions)

    def test_adapter_aclose_emits_result_exactly_once(self) -> None:
        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年")
            call_task = compile_call_tasks(intake.spec)[0]
            adapter = LiveKitGoalAdapter(
                call_task,
                extractor=HeuristicRuleExtractor(),
                audit=lambda name, payload: audits.append((name, payload)),
                channel="l3_sip_phone",
                debounce_seconds=0.01,
            )
            await adapter.aclose()
            await adapter.aclose()  # shutdown callback backstop — must be a no-op

        asyncio.run(_run())
        results = [name for name, _ in audits if name == "v2_call_result"]
        self.assertEqual(results, ["v2_call_result"], "aclose 幂等：v2_call_result 只发一次")


class M85VadProfileTests(unittest.TestCase):
    def test_phone_balanced_profile_silence_tuned_for_sub800ms(self) -> None:
        # R2 复盘改动 4：真机 EOU 底座压缩（0.52→0.40 / 0.40→0.30 / 1.8→1.5 / 0.45→0.40）。
        profile = turn_profile(prefer_phone=True)
        self.assertEqual(profile["vad_silence"], 0.40)
        self.assertGreaterEqual(profile["endpoint_min"], 0.30)
        self.assertLessEqual(profile["endpoint_max"], 2.2, "endpoint_max 必须保持合理区间")
        self.assertGreaterEqual(profile["interruption_min"], 0.40)

    def test_default_stays_baseline_without_phone_preference(self) -> None:
        self.assertEqual(turn_profile()["name"], "baseline")
        self.assertEqual(turn_profile()["vad_silence"], 0.45)

    def test_env_pins_and_override_keep_precedence(self) -> None:
        import os

        old = os.environ.get("VOICE_TURN_PROFILE")
        old_ms = os.environ.get("VOICE_VAD_SILENCE_MS")
        try:
            os.environ["VOICE_TURN_PROFILE"] = "phone-balanced-v1"
            self.assertEqual(turn_profile(prefer_phone=False)["vad_silence"], 0.40)
            os.environ["VOICE_VAD_SILENCE_MS"] = "900"
            profile = turn_profile(prefer_phone=False)
            self.assertEqual(profile["vad_silence"], 0.9)
            self.assertTrue(profile["name"].endswith("vad900"))
        finally:
            if old is None:
                os.environ.pop("VOICE_TURN_PROFILE", None)
            else:
                os.environ["VOICE_TURN_PROFILE"] = old
            if old_ms is None:
                os.environ.pop("VOICE_VAD_SILENCE_MS", None)
            else:
                os.environ["VOICE_VAD_SILENCE_MS"] = old_ms


class M85AntiLeadingPromptTests(unittest.TestCase):
    def test_prompt_forbids_leading_questions_with_internal_reference_values(self) -> None:
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年")
        prompt = build_agent_b_system_prompt(compile_call_tasks(intake.spec)[0])
        self.assertIn("诱导", prompt)
        self.assertIn("开放", prompt)
        self.assertIn("亲口", prompt)
        self.assertIn("内部参考", prompt)


class M85DocxMemoTests(unittest.TestCase):
    def _spec(self):
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
        return intake.spec

    def test_memo_markdown_contains_all_four_sections(self) -> None:
        results = [_make_result()]
        md = build_memo_markdown(self._spec(), results)
        for section in ("需求摘要", "60/40 证据比价表", "隐性条款", "逐字稿"):
            self.assertIn(section, md)
        self.assertIn("示例甲", md)
        self.assertIn("半年1000一个月含税", md)  # evidence verbatim
        self.assertIn("另收200管理费", md)  # hidden-clause hook from transcript
        self.assertIn("我方", md)  # transcript speaker rendering

    def test_markdown_to_docx_blocks_maps_headings_bullets_text(self) -> None:
        blocks = markdown_to_docx_blocks("# 标题\n\n## 小节\n- 要点一\n正文行\n### 三级\n- 要点二")
        self.assertEqual([b["block_type"] for b in blocks], [3, 4, 12, 2, 5, 12])
        self.assertEqual(blocks[0]["text"]["elements"][0]["text_run"]["content"], "标题")
        self.assertEqual(blocks[2]["text"]["elements"][0]["text_run"]["content"], "要点一")

    def test_http_docx_client_success_path_posts_token_create_blocks(self) -> None:
        calls: list[tuple[str, str, dict]] = []

        def fake_transport(method, url, payload=None, headers=None):
            calls.append((method, url, payload or {}))
            if url.endswith("/tenant_access_token/internal"):
                return 200, {"tenant_access_token": "tok-1"}
            if url.endswith("/documents"):
                return 200, {"data": {"document": {"document_id": "doc123", "url": "https://feishu/doc/doc123"}}}
            return 200, {"code": 0}

        client = HttpDocxClient(
            app_id="cli_x", app_secret="sec", folder_token="fldX", transport=fake_transport
        )
        out = client.create_memo("标题", "# 一\n- a\n- b")
        self.assertTrue(out["ok"])
        self.assertEqual(out["url"], "https://feishu/doc/doc123")
        self.assertEqual(out["blocks"], 3, "1 个 heading + 2 个 bullet")
        kinds = [u.rsplit("/", 1)[-1] for _, u, _ in calls]
        self.assertIn("tenant_access_token", calls[0][1])
        self.assertEqual(kinds[1], "documents")
        self.assertIn("doc123", calls[2][1], "blocks 必须写进新文档的 children")
        # folder token 透传 + 鉴权头挂在文档 API 上
        self.assertEqual(calls[1][2].get("folder_token"), "fldX")

    def test_http_docx_client_permission_denied_degrades_without_raise(self) -> None:
        def denied_transport(method, url, payload=None, headers=None):
            if url.endswith("/tenant_access_token/internal"):
                return 400, {"code": 99991663, "msg": "app permission denied"}
            return 200, {}

        client = HttpDocxClient(app_id="cli_x", app_secret="bad", transport=denied_transport)
        out = client.create_memo("标题", "# 一")
        self.assertFalse(out["ok"])
        self.assertIn("tenant_access_token", out["message"])

    def test_make_default_docx_client_requires_full_config(self) -> None:
        self.assertIsNone(make_default_docx_client(env={}))
        self.assertIsNone(make_default_docx_client(env={"LARK_APP_ID": "a", "LARK_APP_SECRET": "b"}))
        client = make_default_docx_client(
            env={"LARK_APP_ID": "a", "LARK_APP_SECRET": "b", "LARK_DOC_FOLDER_TOKEN": "f"}
        )
        self.assertIsInstance(client, HttpDocxClient)

    def test_publish_dual_write_success_and_docx_failure_degrades_bitable_remains_ok(self) -> None:
        spec = self._spec()
        results = [_make_result()]

        class FakeDocxOk:
            def create_memo(self, title, markdown):
                self.title, self.markdown = title, markdown
                return {"ok": True, "url": "https://feishu/docx/memo1", "document_id": "m1"}

        with tempfile.TemporaryDirectory() as tmp:
            ok_client = FakeDocxOk()
            out = publish_call_results_to_feishu(
                spec,
                results,
                client=DryRunFeishuClient(),
                docx_client=ok_client,
                env={"INQUIRY_MEMO_DIR": tmp},
            )
            self.assertTrue(out["ok"], "云文档失败也不得阻断多维表格写入（此处应成功）")
            self.assertTrue(out["docx"]["ok"])
            self.assertEqual(out["docx"]["url"], "https://feishu/docx/memo1")
            self.assertIn("v1", ok_client.title)
            self.assertTrue(Path(out["memo_path"]).exists(), "本地 Markdown 纪要必须落盘")
            self.assertIn("60/40", Path(out["memo_path"]).read_text(encoding="utf-8"))

            class BrokenDocx:
                def create_memo(self, title, markdown):
                    raise RuntimeError("network down")

            out2 = publish_call_results_to_feishu(
                spec,
                results,
                client=DryRunFeishuClient(),
                docx_client=BrokenDocx(),
                env={"INQUIRY_MEMO_DIR": tmp},
            )
            self.assertTrue(out2["ok"], "docx 异常必须被吞掉，写表 ok 不受影响")
            self.assertFalse(out2["docx"]["ok"])
            self.assertIn("异常", out2["docx"]["message"])

    def test_publish_without_docx_config_degrades_with_local_memo(self) -> None:
        spec = self._spec()
        with tempfile.TemporaryDirectory() as tmp:
            out = publish_call_results_to_feishu(
                spec,
                [_make_result()],
                client=DryRunFeishuClient(),
                env={"INQUIRY_MEMO_DIR": tmp},  # 无 LARK_APP_ID/SECRET/FOLDER
            )
            self.assertFalse(out["docx"]["ok"])
            self.assertTrue(out["docx"].get("skipped"))
            self.assertIn("降级", out["docx"]["message"])
            self.assertTrue(out["memo_path"] and Path(out["memo_path"]).exists())
            self.assertIn("询价纪要", out["memo_markdown"] or "")

    def test_save_memo_local_sanitises_task_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = save_memo_local("task/../evil id", "# x", env={"INQUIRY_MEMO_DIR": tmp})
            self.assertTrue(Path(path).exists())
            self.assertEqual(Path(path).parent, Path(tmp), "纪要文件必须留在目标目录内")
            self.assertNotIn("..", Path(path).name)


if __name__ == "__main__":
    unittest.main()
