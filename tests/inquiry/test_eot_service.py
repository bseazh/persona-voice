"""语义判停远程推理服务（ops/eot-service/server.py）的行为测试。

不加载模型、不 import 插件：用假 runner 验证 HTTP 契约与 LiveKit turn-detector
插件远程分支一致——

- POST /eot/multi + {"language"}          -> {"threshold"}（找不到则空对象）
- POST /eot/multi + {"items": [...]}      -> {"probability": 浮点}（插件只认 float）
- 模型未加载 -> 503；路径不对 -> 404；请求体不是 JSON -> 400
- 只保留 user/assistant 的文字消息，取最近 6 条
- 启动顺序：runner 在主线程构造（插件 import 时注册，拒绝其他线程），加载放后台
"""
from __future__ import annotations

import importlib.util
import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_server_module():
    spec = importlib.util.spec_from_file_location(
        "persona_eot_server", ROOT / "ops" / "eot-service" / "server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


eot = _load_server_module()


class _FakeRunner:
    def __init__(self, probability: float) -> None:
        self.probability = probability
        self.requests: list[list[dict]] = []

    def run(self, data: bytes) -> bytes:
        self.requests.append(json.loads(data)["chat_ctx"])
        return json.dumps({"eou_probability": self.probability, "duration": 0.01, "input": ""}).encode()


def _post(port: int, path: str, body) -> tuple[int, dict]:
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _get(port: int, path: str) -> tuple[int, dict]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return response.status, json.loads(response.read())


class EotServiceHttpContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_engine = eot.ENGINE
        eot.LOAD_WAIT_S = 0.05
        self.server = eot.ThreadingHTTPServer(("127.0.0.1", 0), eot.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        eot.ENGINE = self.original_engine

    def _engine_with_fake_runner(self, probability: float, languages: dict | None = None) -> _FakeRunner:
        engine = eot.Engine()
        runner = _FakeRunner(probability)
        engine._runner = runner
        engine._languages = languages or {}
        engine.ready.set()
        eot.ENGINE = engine
        return runner

    def test_items_request_returns_float_probability_for_last_six_text_turns(self) -> None:
        runner = self._engine_with_fake_runner(0.0123)
        items = [
            {"type": "message", "role": "system", "content": ["系统提示"]},
            *[{"type": "message", "role": role, "content": [f"第{i}轮"]} for i, role in enumerate(["user", "assistant"] * 4)],
            {"type": "function_call", "name": "finish_consultation"},
        ]
        status, body = _post(self.port, "/eot/multi", {"items": items, "jobId": "AJ_x", "workerId": "w"})

        self.assertEqual(status, 200)
        self.assertIsInstance(body["probability"], float, "插件只接受 float，int 会被当成无预测")
        self.assertEqual(body["probability"], 0.0123)
        self.assertEqual(len(runner.requests[0]), eot.MAX_HISTORY_TURNS, "只送最近 6 条")
        self.assertEqual(runner.requests[0][0], {"role": "user", "content": "第2轮"}, "8 条文字取最后 6 条")
        self.assertEqual(runner.requests[0][-1], {"role": "assistant", "content": "第7轮"})
        self.assertTrue(all(item["role"] in ("user", "assistant") for item in runner.requests[0]))

    def test_language_request_returns_threshold_with_base_language_fallback(self) -> None:
        self._engine_with_fake_runner(0.5, languages={"zh": {"threshold": 0.0066, "tpr": 0.99, "tnr": 0.86}})

        self.assertEqual(_post(self.port, "/eot/multi", {"language": "zh"})[1], {"threshold": 0.0066})
        self.assertEqual(_post(self.port, "/eot/multi", {"language": "zh-CN"})[1], {"threshold": 0.0066})
        self.assertEqual(_post(self.port, "/eot/multi", {"language": "fr-FR"})[1], {}, "未知语言返回空对象")
        self.assertIsInstance(_post(self.port, "/eot/multi", {"language": "zh"})[1]["threshold"], float)

    def test_model_not_loaded_is_503_and_bad_requests_are_rejected(self) -> None:
        eot.ENGINE = eot.Engine()  # 未加载
        self.assertEqual(_post(self.port, "/eot/multi", {"items": [{"role": "user", "content": "喂"}]})[0], 503)
        self.assertEqual(_post(self.port, "/eot/other", {})[0], 404)
        self.assertEqual(_post(self.port, "/eot/multi", b"not json")[0], 400)
        status, health = _get(self.port, "/health")
        self.assertEqual(status, 200)
        self.assertFalse(health["loaded"])

    def test_no_text_turns_means_no_prediction(self) -> None:
        self._engine_with_fake_runner(0.5)
        status, body = _post(self.port, "/eot/multi", {"items": [{"role": "assistant", "content": []}]})
        self.assertEqual((status, body), (200, {"probability": 1.0}), "插件约定：拿不到预测返回 1")


class EngineStartupTests(unittest.TestCase):
    """插件在 import 时注册 runner，只允许主线程——启动顺序不能反。"""

    def test_runner_is_built_on_main_thread_before_background_load(self) -> None:
        seen: list[tuple[str, threading.Thread]] = []
        loaded = threading.Event()

        class _RecordingEngine(eot.Engine):
            def load(self) -> None:
                seen.append(("load", threading.current_thread()))
                self.ready.set()
                loaded.set()

        engine = _RecordingEngine(
            runner_factory=lambda: seen.append(("prepare", threading.current_thread())) or _FakeRunner(0.5)
        )

        eot.start_background_load(engine)

        self.assertTrue(loaded.wait(timeout=5))
        self.assertEqual([step for step, _ in seen], ["prepare", "load"])
        self.assertEqual(seen[0][1], threading.main_thread(), "runner 必须在主线程构造")
        self.assertNotEqual(seen[1][1], threading.main_thread(), "加载放后台，不卡住 HTTP 监听")


class ToChatCtxTests(unittest.TestCase):
    def test_flattens_string_and_part_content_and_skips_empty(self) -> None:
        payload = {"items": [
            {"role": "user", "content": "喂，你哪位"},
            {"role": "assistant", "content": [{"type": "text", "text": "喂您好，"}, "是优易这边吧"]},
            {"role": "user", "content": "   "},
            {"role": "tool", "content": "工具输出"},
        ]}
        self.assertEqual(eot.to_chat_ctx(payload), [
            {"role": "user", "content": "喂，你哪位"},
            {"role": "assistant", "content": "喂您好，是优易这边吧"},
        ])

    def test_tolerates_missing_or_malformed_payload(self) -> None:
        for payload in ({}, {"items": "oops"}, {"items": [None, 3, {"role": "user"}]}, {"messages": [{"role": "user", "content": "在"}]}):
            with self.subTest(payload=payload):
                result = eot.to_chat_ctx(payload)
                self.assertIsInstance(result, list)
                self.assertTrue(all(item["role"] in ("user", "assistant") and item["content"] for item in result))


if __name__ == "__main__":
    unittest.main()
