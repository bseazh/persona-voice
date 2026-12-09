"""通话归档：超大内容落文件、挂断时写一条归档事件（FR-008 / FR-009）。

约定（与 `web/lib/inquiry-v2/call-archive.ts` 一一对应）：

- 单条事件 payload 超过 ``SPILL_LIMIT`` 字节时，整份 payload 写进
  ``data/event-spill/<event_id>.json``，事件里只留 ``{"spilled": true, "ref": ...}``。
  表里只存引用，事件不再被整条拒收。
- 单条逐字稿文本超过 ``TEXT_LIMIT`` 字时，正文写进 ``<event_id>-text.txt``，
  事件里留 ``text_ref``。
- 挂断时 ``finalize`` 写一条 ``call_archive`` 事件，带录音位置；录音文件名约定为
  ``<通话编号>.wav``，由 Asterisk 拨号计划（`scripts/render-asterisk-allowlist.py`）写盘。
- 所有引用都只用文件名，不含路径；读取方固定在一个目录里解析，避免任意路径读取。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

# 与 consult-agent 的 20KB 上限留出余量：留够 JSON 包装与并发字段。
SPILL_LIMIT = 18_000
# 与 consult-agent 的单条逐字稿上限一致。
TEXT_LIMIT = 8_000
NOT_IMPLEMENTED = "尚未实现"

ROOT = Path(__file__).resolve().parents[2]


def spill_dir() -> Path:
    """溢出内容目录；与 TS 侧同名环境变量，默认都在项目的 data/ 下。"""
    configured = os.getenv("INQUIRY_EVENT_SPILL_DIR")
    return Path(configured) if configured else ROOT / "data" / "event-spill"


def monitor_dir() -> Path:
    """Asterisk 录音目录；本机没有这个目录也不影响生成归档事件。"""
    return Path(os.getenv("ASTERISK_MONITOR_DIR", "/var/spool/asterisk/monitor"))


def recording_name(consultation_id: str | None) -> str | None:
    """录音文件名：`<通话编号>.wav`。没有通话编号时为空（自由对话不归档录音）。"""
    if not consultation_id:
        return None
    return f"{consultation_id}.wav"


def recording_of(consultation_id: str | None) -> dict[str, str] | None:
    name = recording_name(consultation_id)
    if name is None:
        return None
    return {"file": name, "path": str(monitor_dir() / name)}


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".pending")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def oversized(payload: Any) -> bool:
    """按字符数判断，与 consult-agent 的 `JSON.stringify(payload).length` 同口径。"""
    return len(json.dumps(payload, ensure_ascii=False)) > SPILL_LIMIT


def spill_payload(event_id: str, payload: Any) -> dict[str, Any]:
    """把整份 payload 写进文件，返回事件里要留的引用。"""
    path = spill_dir() / f"{event_id}.json"
    text = json.dumps(payload, ensure_ascii=False)
    _write_atomic(path, text)
    return {"spilled": True, "ref": path.name, "bytes": len(text.encode("utf-8"))}


def spill_text(event_id: str, text: str) -> str:
    """把超长正文写进文件，返回正文引用文件名。"""
    path = spill_dir() / f"{event_id}-text.txt"
    _write_atomic(path, text)
    return path.name


def finalize(
    journal: Any,
    *,
    reason: str,
    duration_seconds: float | None = None,
) -> dict[str, Any] | None:
    """挂断时写一条归档事件（带录音位置）。journal 为空时什么都不做。"""
    if journal is None:
        return None
    # 挂断可能经多条路径触发（正常结束 / 对方断开 / 进程退出）：归档只写一次。
    if getattr(journal, "archived", False):
        return None
    journal.archived = True
    consultation_id = getattr(journal, "consultation_id", None)
    payload: dict[str, Any] = {
        "consultation_id": consultation_id,
        "reason": reason,
        "recording": recording_of(consultation_id),
        "at": time.time(),
    }
    if duration_seconds is not None:
        payload["duration_seconds"] = round(max(0.0, duration_seconds), 1)
    journal.emit("call_archive", payload)
    return payload
