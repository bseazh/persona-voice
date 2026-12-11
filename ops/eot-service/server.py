#!/usr/bin/env python3
"""persona-voice 语义判停远程推理服务（LiveKit turn-detector multilingual）。

为什么存在：multilingual 模型本地加载峰值约 840MB，腾讯云那台 3.7GB 的机器
swap 常年占满，加载它会把整机拖进内存抖动（2026-12-11 实测）。LiveKit 的
turn-detector 插件自带远程模式——agent 侧设置 ``LIVEKIT_REMOTE_EOT_URL`` 后，
不再在本地注册/加载 multilingual runner，改为 ``POST {URL}/eot/multi``。

本服务跑在内存充裕的机器上，用插件自己的 ``_EUORunnerMultilingual`` 做预处理
和 ONNX 推理，概率输出与本地模式完全一致。

接口（对应 livekit/plugins/turn_detector/multilingual.py 的远程分支）：

  POST /eot/multi  {"language": "zh-CN"}                -> {"threshold": 0.0066}
  POST /eot/multi  {"items": [{"role", "content", ...}]} -> {"probability": 0.0123}
  GET  /health                                        -> {"ok", "loaded", "rss_mb", "error"}

模型放进本机 HF 缓存（``models--livekit--turn-detector`` 的 ``v0.4.1-intl``），
运行时不联网。日志只记概率和耗时，不记对话原文。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 模型已随部署放进本机 HF 缓存，禁止运行时联网下载。
os.environ.setdefault("HF_HUB_OFFLINE", "1")

HOST = os.environ.get("EOT_HOST", "127.0.0.1")
PORT = int(os.environ.get("EOT_PORT", "8797"))
PATH = "/eot/multi"
MAX_HISTORY_TURNS = 6  # 与插件 base.MAX_HISTORY_TURNS 一致
LOAD_WAIT_S = 30.0

logger = logging.getLogger("eot-service")


def _rss_mb() -> int:
    try:
        with open("/proc/self/statm") as f:  # Linux
            return int(f.read().split()[1]) * 4096 // 1048576
    except OSError:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1048576  # macOS: bytes


def _plugin_runner_factory():
    """插件的 import 与 runner 构造只能在主线程做。

    插件包在 import 时就把 runner 注册进 ``_InferenceRunner.registered_runners``，
    非主线程注册直接抛 ``InferenceRunner must be registered on the main thread``。
    """
    from huggingface_hub import hf_hub_download  # noqa: F401 - 在主线程一并 import

    from livekit.plugins.turn_detector.base import HG_MODEL  # noqa: F401
    from livekit.plugins.turn_detector.multilingual import _EUORunnerMultilingual

    return _EUORunnerMultilingual()


class Engine:
    """持有唯一的 runner：加载一次，推理串行（单条电话线路，足够）。"""

    def __init__(self, runner_factory=None) -> None:
        self._lock = threading.Lock()
        self.ready = threading.Event()
        self._runner_factory = runner_factory or _plugin_runner_factory
        self._runner = None
        self._loaded = False
        self._languages: dict = {}
        self.error: str | None = None

    def prepare(self) -> None:
        """构造 runner。启动时必须在主线程调用（见 ``_plugin_runner_factory``）。"""
        if self._runner is None:
            self._runner = self._runner_factory()

    def load(self) -> None:
        self.prepare()
        with self._lock:
            if self._loaded:
                return
            from huggingface_hub import hf_hub_download

            from livekit.plugins.turn_detector.base import HG_MODEL

            runner = self._runner
            runner.initialize()
            languages_file = hf_hub_download(
                HG_MODEL, "languages.json",
                revision=runner.model_revision(), local_files_only=True,
            )
            with open(languages_file, encoding="utf-8") as f:
                self._languages = json.load(f)
            self._loaded = True
            self.error = None
        logger.info(
            "model loaded revision=%s languages=%d rss=%dMB",
            runner.model_revision(), len(self._languages), _rss_mb(),
        )

    def threshold(self, language: str | None) -> float | None:
        """与插件基类一致：先按完整语言码找，再退回基础语言（zh-CN -> zh）。"""
        if not language:
            return None
        for key in (language, language.split("-")[0].split("_")[0]):
            data = self._languages.get(key)
            if isinstance(data, dict) and isinstance(data.get("threshold"), (int, float)):
                return float(data["threshold"])
        return None

    def predict(self, chat_ctx: list[dict]) -> float:
        with self._lock:
            assert self._runner is not None
            out = json.loads(self._runner.run(json.dumps({"chat_ctx": chat_ctx}).encode()))
        return float(out["eou_probability"])


ENGINE = Engine()


def to_chat_ctx(payload: dict) -> list[dict]:
    """把 ChatContext.to_dict() 的 items 归一成插件要的 [{role, content}]。

    与插件本地路径一致：只留 user/assistant 的文字消息，取最近 MAX_HISTORY_TURNS 条。
    """
    items = payload.get("items")
    if not isinstance(items, list):
        items = payload.get("messages") if isinstance(payload.get("messages"), list) else []
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict) or item.get("role") not in ("user", "assistant"):
            continue
        content = item.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            text = "".join(parts)
        else:
            text = ""
        if text.strip():
            out.append({"role": item["role"], "content": text})
    return out[-MAX_HISTORY_TURNS:]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive：插件用长连接，省掉每次握手
    timeout = 300

    def log_message(self, fmt, *args):  # 默认实现写 stderr，这里静默，改记结构化日志
        return

    def _json(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 (http.server 命名约定)
        if self.path.split("?")[0].rstrip("/") in ("/health", "/healthz"):
            self._json(200, {
                "ok": ENGINE.ready.is_set(), "loaded": ENGINE.ready.is_set(),
                "rss_mb": _rss_mb(), "error": ENGINE.error,
            })
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?")[0].rstrip("/") != PATH:
            self._json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"error": "invalid json"})
            return
        if not isinstance(payload, dict):
            self._json(400, {"error": "expected a json object"})
            return
        if not ENGINE.ready.wait(timeout=LOAD_WAIT_S):
            self._json(503, {"error": "model not loaded", "detail": ENGINE.error})
            return

        started = time.perf_counter()
        if "language" in payload and "items" not in payload:
            threshold = ENGINE.threshold(str(payload.get("language") or ""))
            self._json(200, {"threshold": threshold} if threshold is not None else {})
            return
        chat_ctx = to_chat_ctx(payload)
        if not chat_ctx:
            # 插件约定：拿不到预测时返回 1（按“说完了”处理）
            self._json(200, {"probability": 1.0})
            return
        try:
            probability = ENGINE.predict(chat_ctx)
        except Exception as exc:  # noqa: BLE001 - 推理失败要让插件按无预测降级
            logger.exception("predict failed")
            self._json(500, {"error": type(exc).__name__})
            return
        logger.info(
            "eot probability=%.4f turns=%d latency_ms=%.0f",
            probability, len(chat_ctx), (time.perf_counter() - started) * 1000,
        )
        self._json(200, {"probability": probability})


def _load_forever(engine: Engine) -> None:
    while True:
        try:
            started = time.perf_counter()
            engine.load()
            engine.ready.set()
            logger.info("ready in %.1fs", time.perf_counter() - started)
            return
        except Exception as exc:  # noqa: BLE001 - 加载失败不能让服务退出，重试
            engine.error = f"{type(exc).__name__}: {exc}"
            logger.exception("model load failed, retry in 10s")
            time.sleep(10)


def start_background_load(engine: Engine) -> None:
    """在主线程调用：先构造 runner，再起后台线程加载模型（不卡住 HTTP 监听）。"""
    try:
        engine.prepare()
    except Exception:  # noqa: BLE001 - 记下后交给加载循环重试，/health 会带出错误
        logger.exception("model prepare failed, will retry in background")
    threading.Thread(target=_load_forever, args=(engine,), daemon=True, name="model-loader").start()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    start_background_load(ENGINE)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    logger.info("listening on http://%s:%d%s", HOST, PORT, PATH)
    server.serve_forever()


if __name__ == "__main__":
    main()
