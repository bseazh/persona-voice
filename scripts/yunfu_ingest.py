#!/usr/bin/env python3
"""云蝠对话基准 —— 素材目录加载、去重过滤、分层抽样、防泄漏切分与转写/抽取流水线。

云蝠对话基准 Task 2 + Task 3（docs/superpowers/plans/2026-12-30-yunfu-dialogue-benchmark.md）。
Task 2 部分是确定性离线纯函数（无网络）；Task 3 追加 DashScope ASR 缓存转写
（ffmpeg 转码 + 流式 Recognition，见模块末尾）与 LLM 现象/双轨案例抽取、CLI 入口。

分组映射策略（真实「下载清单.csv」的分组取值 → 6 大目标分组）：
  营销获客→营销获客、销售跟进→营销获客（云蝠「销售跟进」即营销获客话术）、
  满意度回访→满意度回访、产品演示→产品演示、客户服务→客户服务、
  预约邀约→预约邀约、招聘面试→招聘面试；
  其余取值（如「未分组」）映射为 None，由 dedup_and_filter_catalog 过滤。
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.context import BrainRequest, TurnParams  # noqa: E402

CATALOG_CSV_NAME = "下载清单.csv"
MANIFEST_JSON_NAME = "audio_manifest.json"

#: 6 大目标分组（分层抽样的层）
TARGET_GROUPS: tuple[str, ...] = (
    "营销获客",
    "满意度回访",
    "产品演示",
    "客户服务",
    "预约邀约",
    "招聘面试",
)

#: 云蝠原始分组 → 目标分组；不在表内的（未分组等）映射为 None
GROUP_MAP: dict[str, str] = {
    "营销获客": "营销获客",
    "销售跟进": "营销获客",  # 云蝠「销售跟进」即营销获客
    "满意度回访": "满意度回访",
    "产品演示": "产品演示",
    "客户服务": "客户服务",
    "预约邀约": "预约邀约",
    "招聘面试": "招聘面试",
}

DEFAULT_MIN_BYTES = 100_000

_HASH_CHUNK = 1 << 20  # 分块读文件算哈希，单条最大 ~20MB 也不整块吃内存


def _int_or(value: Any, fallback: int | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return fallback


def _sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def load_yunfu_catalog(source_dir: Path) -> list[dict[str, Any]]:
    """读 下载清单.csv + audio_manifest.json，产出目录记录列表。

    每条记录含 asset_id、group（映射到 6 大组；不在 6 组内为 None）、group_raw
    （原始分组）、文件路径、大小、时长（清单不带时长，固定 None，待 ASR 阶段回填）
    等字段。清单里声称有但盘上不存在的文件直接跳过；顺序保持 CSV 序号顺序。
    """
    source_dir = Path(source_dir)
    manifest_by_id: dict[str, dict[str, Any]] = {}
    manifest_path = source_dir / MANIFEST_JSON_NAME
    if manifest_path.is_file():
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("items") or raw.get("audios") or []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("id"):
                manifest_by_id[str(entry["id"])] = entry

    records: list[dict[str, Any]] = []
    csv_path = source_dir / CATALOG_CSV_NAME
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:  # 真实 CSV 带 UTF-8 BOM
        for row in csv.DictReader(fh):
            asset_id = (row.get("音频ID") or "").strip()
            if not asset_id:
                continue
            entry = manifest_by_id.get(asset_id, {})
            file_name = (row.get("文件名") or "").strip()
            path = source_dir / file_name if file_name else None
            if path is None or not path.is_file():
                continue
            group_raw = (row.get("分组") or entry.get("group") or "").strip()
            size_bytes = _int_or(
                row.get("大小(字节)"), _int_or(entry.get("size"), path.stat().st_size)
            )
            records.append(
                {
                    "asset_id": asset_id,
                    "seq": _int_or(row.get("序号"), len(records) + 1),
                    "group": GROUP_MAP.get(group_raw),
                    "group_raw": group_raw,
                    "title": (row.get("标题") or entry.get("name") or "").strip(),
                    "path": path,
                    "size_bytes": size_bytes,
                    "duration_seconds": None,
                    "status": (row.get("状态") or "").strip(),
                    "format": (entry.get("format") or "").strip(),
                    "model_tier": (entry.get("modelTier") or "").strip(),
                    "description": (entry.get("description") or "").strip(),
                }
            )
    return records


def dedup_and_filter_catalog(
    items: list[dict[str, Any]], *, min_bytes: int = DEFAULT_MIN_BYTES
) -> list[dict[str, Any]]:
    """去重 + 过滤：丢非目标分组、丢 < min_bytes 的损坏/极短音频、按内容 SHA-256 去重。

    同一内容只保留输入顺序里的第一条（CSV 序号序，确定性）；拿不到文件内容时
    （path 为空或文件缺失）退回「大小+时长」兜底键去重。保留的记录带上
    content_sha256（能算出哈希时）。输入不被修改。
    """
    kept: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    seen_fallback: set[tuple[int | None, float | None]] = set()
    for item in items:
        if item.get("group") not in TARGET_GROUPS:
            continue  # 「未分组」等不在 6 大目标分组里
        size_bytes = item.get("size_bytes")
        if isinstance(size_bytes, int) and size_bytes < min_bytes:
            continue  # 损坏 / 极短音频
        path = item.get("path")
        digest: str | None = None
        if path is not None:
            candidate = Path(path)
            if candidate.is_file():
                digest = _sha256_of_file(candidate)
        if digest is not None:
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
        else:
            key = (
                size_bytes if isinstance(size_bytes, int) else None,
                item.get("duration_seconds"),
            )
            if key in seen_fallback:
                continue
            seen_fallback.add(key)
        out = dict(item)
        if digest is not None:
            out["content_sha256"] = digest
        kept.append(out)
    return kept


def stratified_sample(
    items: list[dict[str, Any]],
    *,
    target_count: int = 28,
    seed: int = 42,
    existing_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """按 6 大分组分层抽样，固定 seed 确定性可复现。

    保证：总量 == min(target_count, len(items))（已有样本超过该数时保全量不丢弃）；
    每个非空分组至少 1 条（existing_ids 已覆盖的组视作已覆盖）；非目标分组忽略。
    existing_ids 里的样本全部保留并计入其分组的配额，增量扩量绝不改动已有样本。
    返回按 asset_id 排序的新列表。
    """
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        asset_id = item.get("asset_id")
        if asset_id and item.get("group") in TARGET_GROUPS and asset_id not in by_id:
            by_id[str(asset_id)] = item
    pinned_ids = {str(a) for a in (existing_ids or ()) if str(a) in by_id}

    groups: dict[str, list[dict[str, Any]]] = {}
    for asset_id, item in by_id.items():
        groups.setdefault(str(item["group"]), []).append(item)
    for members in groups.values():
        members.sort(key=lambda it: str(it["asset_id"]))

    rng = random.Random(seed)
    total = min(target_count, len(by_id))
    selected: set[str] = set(pinned_ids)

    # 第一步：每个还没有样本的非空分组先保底 1 条
    for group in sorted(groups):
        if len(selected) >= total:
            break
        if not any(str(it["asset_id"]) in selected for it in groups[group]):
            selected.add(str(rng.choice(groups[group])["asset_id"]))

    # 第二步：按各组剩余名额加权补足总量（大组大概率多抽，保持分层比例）
    while len(selected) < total:
        candidate_groups: list[str] = []
        weights: list[int] = []
        for group in sorted(groups):
            remaining = sum(1 for it in groups[group] if str(it["asset_id"]) not in selected)
            if remaining > 0:
                candidate_groups.append(group)
                weights.append(remaining)
        if not candidate_groups:
            break
        group = rng.choices(candidate_groups, weights=weights, k=1)[0]
        pool = [it for it in groups[group] if str(it["asset_id"]) not in selected]
        selected.add(str(rng.choice(pool)["asset_id"]))

    return [dict(by_id[asset_id]) for asset_id in sorted(selected)]


def assign_splits_by_asset(
    cases: list[dict[str, Any]],
    *,
    dev_ratio: float = 0.7,
    seed: int = 42,
    existing_splits: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """按 asset_id 分组做 dev/holdout 切分，同一 asset 的所有案例必同 split。

    existing_splits（asset_id → split）里的旧分配原样保留；新 asset 的目标 dev
    数按「全部 asset 数 × dev_ratio」补齐（旧分配占掉的名额不减），剩余给
    holdout，顺序由固定 seed 洗牌决定，确定性可复现。返回带 split 的新案例
    列表，输入不被修改。
    """
    pinned = {str(k): str(v) for k, v in (existing_splits or {}).items()}

    units: dict[str, list[dict[str, Any]]] = {}
    for case in cases:
        asset_id = str(case.get("asset_id") or f"__case__:{case.get('case_id')}")
        units.setdefault(asset_id, []).append(case)

    old_assets = [a for a in sorted(units) if a in pinned]
    new_assets = [a for a in sorted(units) if a not in pinned]
    target_dev_count = int(round(len(units) * dev_ratio))
    new_dev_needed = max(0, min(len(new_assets), target_dev_count - sum(
        1 for a in old_assets if pinned[a] == "dev"
    )))
    rng = random.Random(seed)
    shuffled = list(new_assets)
    rng.shuffle(shuffled)
    assignment = {a: pinned[a] for a in old_assets}
    for i, asset_id in enumerate(shuffled):
        assignment[asset_id] = "dev" if i < new_dev_needed else "holdout"

    out: list[dict[str, Any]] = []
    for case in cases:
        asset_id = str(case.get("asset_id") or f"__case__:{case.get('case_id')}")
        out.append(dict(case, split=assignment[asset_id]))
    return out


# =========================================================================
# 云蝠对话基准 Task 3：DashScope ASR 缓存转写 + LLM 现象/双轨案例抽取。
#
# 技术结论（主会话实测）：此账号无 workspace，DashScope 文件转写 Transcription
# API + OSS 上传路全被堵死，diarization 拿不到。唯一可行配方 = ffmpeg 转码 +
# 流式 Recognition（paraformer-realtime-v2），但流式任务单连接约 60 秒上限，
# 长音频必须按 ≤ 50 秒分片逐片识别再按片起始偏移拼接（见 ASR_MAX_CHUNK_SECONDS）。
# 因此转写缓存保持纯 ASR 输出（带时间戳的成句列表）；说话人轮次切分（S1/S2）
# 与角色归属（agent/callee）交给 LLM 抽取器在抽取阶段一并完成。
# =========================================================================

#: ASR 模型与流式识别参数（主会话已用真实音频验证通过）
ASR_MODEL = "paraformer-realtime-v2"
ASR_SAMPLE_RATE = 16000
ASR_FRAME_BYTES = 12800

#: 流式 Recognition 单连接时长上限（主会话实测：约 60 秒——116 秒音频在 ~60s 处
#: 被服务端掐断，send_audio_frame 抛 InvalidParameter "Speech recognition has
#: stopped."）。超过该时长的音频切成 ≤ 50 秒的分片逐片识别（留安全余量）；
#: 整段 ≤ 50 秒时保持单任务旧路径，行为不变。
ASR_MAX_CHUNK_SECONDS = 50.0

DEFAULT_SAMPLE_COUNT = 28
DEFAULT_OUT_DIR = ROOT / "scripts" / "yunfu-benchmark"
DEFAULT_CACHE_DIR = ROOT / "data" / "yunfu-benchmark" / "transcripts"

#: 轨道 A 只能挂真实存在的 profile（services/task/profiles/workstation_rental_dual.json）
DEFAULT_TRACK_A_PROFILE_ID = "workstation_rental_dual"
TRACK_A_SCENARIO_BRIEF = "深圳企业塔式工作站租赁询价（低配/高配两档一起询价，问现货和月租）"

#: 跨行业「真实对话现象标签表」（规格 5.1）——唯一白名单
PHENOMENON_TAGS: tuple[str, ...] = (
    "interruption",        # 打断抢话
    "mishear_noise",       # 听不清/连喂
    "ai_suspicion",        # 怀疑是机器人
    "multi_question",      # 一口气抛多个问题
    "evasion_tangential",  # 敷衍/扯远
    "rushed_wechat",       # 忙/催加微信
    "partial_reject",      # 部分拒绝/泼冷水
    "impatient_hangup",    # 嫌烦要挂断
    "fact_challenge",      # 质疑资质/身份
)

_PHENOMENON_GLOSS = {
    "interruption": "打断抢话",
    "mishear_noise": "听不清/连喂",
    "ai_suspicion": "怀疑是机器人",
    "multi_question": "一口气抛多个问题",
    "evasion_tangential": "敷衍/扯远",
    "rushed_wechat": "忙/催加微信",
    "partial_reject": "部分拒绝/泼冷水",
    "impatient_hangup": "嫌烦要挂断",
    "fact_challenge": "质疑资质/身份",
}

MULTITURN_TRACK_A_PER_ASSET = 3  # 轨道 A 约 60%
MULTITURN_TRACK_B_PER_ASSET = 2  # 轨道 B 约 40%
SNAPSHOTS_PER_ASSET = 2          # 轨道 A、B 各 1 条
EXTRACTION_MAX_TOKENS = 4096
EXTRACTION_TIMEOUT_SECONDS = 120.0
EXTRACTION_ATTEMPTS = 2          # 严格 JSON 解析失败重试 1 次

MULTITURN_FILES_NAME = "cases_multiturn.json"
SNAPSHOTS_FILES_NAME = "cases_snapshots.json"
ANCHORS_FILES_NAME = "judge_anchors_candidate.json"
MANIFEST_FILES_NAME = "manifest.json"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _positive_int_or(raw: Any, fallback: int) -> int:
    value = _int_or(raw, fallback)
    return value if value is not None and value > 0 else fallback


def _dedupe_keep_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def plan_chunks(
    duration_s: float, max_chunk_s: float = ASR_MAX_CHUNK_SECONDS
) -> list[tuple[float, float]]:
    """把音频时长切成每片 ≤ max_chunk_s 的连续转写区间（纯函数，不做静音检测）。

    ≤ max_chunk_s 直接 [(0, duration)] 单片；> max_chunk_s 简单均匀切，最后一片
    可短（每片 ≤ max_chunk_s，区间连续无缝）。0、负数、NaN/inf、无法转数字的
    输入一律容错返回 []（调用方按未知/无效时长处理）。
    """
    try:
        duration = float(duration_s)
        limit = float(max_chunk_s)
    except (TypeError, ValueError):
        return []
    if not (math.isfinite(duration) and math.isfinite(limit)) or duration <= 0 or limit <= 0:
        return []
    if duration <= limit:
        return [(0.0, duration)]
    chunks: list[tuple[float, float]] = []
    start = 0.0
    while start < duration - 1e-9:  # 1e-9 容差吃掉浮点尾数，避免切出空尾片
        end = min(start + limit, duration)
        chunks.append((start, end))
        start = end
    return chunks


def _wav_duration_seconds(path: Path) -> float | None:
    """探测 wav 时长（秒）：先 wave 头解析（快、无子进程），失败回落 ffprobe。

    自己的转码产物是标准 PCM wav，wave 头必能读；ffprobe 兜底覆盖非 PCM /
    非标准头。两者都失败返回 None——调用方按未知时长处理（走单任务旧路径）。
    """
    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.getnframes()
            frame_rate = wf.getframerate()
        if frames > 0 and frame_rate > 0:
            return frames / float(frame_rate)
    except Exception:  # noqa: BLE001 — 非 RIFF / 非 PCM / 损坏头 → 回落 ffprobe
        pass
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            check=True, capture_output=True, text=True, timeout=30,
        )
        return float(proc.stdout.strip())
    except Exception:  # noqa: BLE001 — ffprobe 缺失/失败 → 未知时长
        return None


def _recognition_error_text(result: Any) -> str:
    """安全取错文本：SDK 的 RecognitionResult.__str__ 会自崩（from_api_response
    读 headers 抛 AttributeError），绝不能对 result 调 str()/f-string。

    取错顺序：message 属性 → get_sentence() 返回 dict 里的 message/text/code
    → 兜底带类型名的占位文本，保证 on_error 永不抛异常、错误可见。
    """
    message = getattr(result, "message", None)
    if isinstance(message, str) and message.strip():
        return message.strip()
    try:
        sentence = result.get_sentence()
    except Exception:  # noqa: BLE001 — 怪对象 get_sentence 也可能崩
        sentence = None
    if isinstance(sentence, dict):
        for key in ("message", "text", "code"):
            value = sentence.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return f"<recognition error: {type(result).__name__}>"


def _ffmpeg_transcode_16k_mono(source: Path) -> Path:
    """ffmpeg 统一转 16kHz 单声道 WAV；临时文件放系统 tempfile 目录。

    ffmpeg 失败（含素材本身损坏/非音频）直接抛异常，由调用方按损坏素材处理，
    不再浪费一次 ASR 调用。
    """
    fd, tmp_name = tempfile.mkstemp(prefix="yunfu-asr-", suffix=".wav")
    os.close(fd)
    tmp_path = Path(tmp_name)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(source), "-ar", str(ASR_SAMPLE_RATE), "-ac", "1", str(tmp_path),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _recognize_wav_sentences(wav_path: Path) -> list[dict[str, Any]]:
    """DashScope 流式 Recognition（paraformer-realtime-v2）：成句列表带毫秒时间戳。

    说话人分离在当前账号上不可用，这里只做纯 ASR；API Key 从环境变量
    DASHSCOPE_API_KEY 读取（CLI 入口用 load_dotenv 装载），绝不打印。
    """
    api_key = os.getenv("DASHSCOPE_API_KEY", "")
    if not api_key:
        raise RuntimeError("dashscope_api_key_missing")
    import dashscope  # 局部导入：离线环境/单测不强制安装 dashscope
    from dashscope.audio.asr import Recognition, RecognitionCallback

    dashscope.api_key = api_key
    sentences: list[dict[str, Any]] = []
    errors: list[str] = []

    class _SentenceCollector(RecognitionCallback):
        def on_event(self, result) -> None:  # noqa: ANN001
            sentence = result.get_sentence()
            if sentence and sentence.get("sentence_end") and sentence.get("text"):
                sentences.append(
                    {
                        "text": str(sentence["text"]).strip(),
                        "begin_ms": int(sentence.get("begin_time") or 0),
                        "end_ms": int(sentence.get("end_time") or 0),
                    }
                )

        def on_error(self, result) -> None:  # noqa: ANN001
            # 绝不能 str(result)：SDK RecognitionResult.__str__ 会自崩（读 headers
            # 抛 AttributeError），错误会被吞并可能干扰主线程。走安全取错。
            errors.append(_recognition_error_text(result))

        def on_complete(self) -> None:
            return None

    recognition = Recognition(
        model=ASR_MODEL,
        format="wav",
        sample_rate=ASR_SAMPLE_RATE,
        callback=_SentenceCollector(),
        semantic_punctuation_enabled=True,
    )
    recognition.start()
    with Path(wav_path).open("rb") as fh:
        while chunk := fh.read(ASR_FRAME_BYTES):
            recognition.send_audio_frame(chunk)
    recognition.stop()
    if errors:
        raise RuntimeError(f"dashscope_asr_error: {errors[0][:200]}")
    return sentences


def _shift_sentence_ms(sentence: dict[str, Any], offset_ms: int) -> dict[str, Any]:
    """把一片的句子时间戳加上该片的全局起始偏移（兼容 begin_ms/begin_time 两种键）。"""
    shifted = dict(sentence)
    for key_ms, key_time in (("begin_ms", "begin_time"), ("end_ms", "end_time")):
        raw = shifted.get(key_ms, shifted.get(key_time))
        if raw is not None:
            shifted[key_ms] = (_int_or(raw, 0) or 0) + offset_ms
    return shifted


def _segment_wav_with_ffmpeg(wav_path: Path, work_dir: Path) -> list[Path]:
    """ffmpeg segment 切片：每片 ≤ ASR_MAX_CHUNK_SECONDS，片内时间戳归零。

    产物 chunk_000.wav 起按序号递增，与 plan_chunks 的片序一一对应。
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(wav_path),
        "-f", "segment", "-segment_time", str(int(ASR_MAX_CHUNK_SECONDS)),
        "-reset_timestamps", "1",
        str(work_dir / "chunk_%03d.wav"),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return sorted(work_dir.glob("chunk_*.wav"))


def _recognize_wav_in_chunks(
    wav_path: Path,
    chunks_plan: list[tuple[float, float]],
    recognizer: Callable[[Path], list[dict[str, Any]]],
    segmenter: Callable[[Path, Path], list[Path]],
) -> list[dict[str, Any]]:
    """长音频分片识别：切片后逐片起独立 Recognition，句子时间戳加回全局偏移。

    任一片失败（切片数与规划不符、单片识别抛错）直接向上抛异常，由调用方按
    整条失败处理（不写缓存）；失败即停，不再为剩余分片白付 ASR 调用费。
    """
    work_dir = Path(tempfile.mkdtemp(prefix="yunfu-chunks-"))
    try:
        chunk_files = segmenter(wav_path, work_dir)
        if len(chunk_files) != len(chunks_plan):
            raise RuntimeError(
                f"chunk_count_mismatch: got {len(chunk_files)}, planned {len(chunks_plan)}"
            )
        sentences: list[dict[str, Any]] = []
        for (start_s, _end_s), chunk_file in zip(chunks_plan, chunk_files):
            offset_ms = int(round(start_s * 1000))
            for sentence in recognizer(chunk_file):
                sentences.append(_shift_sentence_ms(sentence, offset_ms))
        return sentences
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def transcribe_audio_cached(
    wav_path: Path,
    cache_dir: Path,
    asset_id: str,
    *,
    recognizer: Callable[[Path], list[dict[str, Any]]] | None = None,
    transcoder: Callable[[Path], Path] | None = None,
    segmenter: Callable[[Path, Path], list[Path]] | None = None,
    model: str = ASR_MODEL,
) -> dict[str, Any] | None:
    """带缓存的单条音频转写：缓存命中直接复用（不重复花钱调 ASR）。

    流程：查 `cache_dir/<asset_id>.json` → ffmpeg 转临时 16kHz 单声道 wav →
    探测时长 → 流式识别收集成句 → 规范化为 [{text, begin_ms, end_ms}] → 写缓存。
    长音频（> ASR_MAX_CHUNK_SECONDS，流式单连接实测约 60 秒被服务端掐断）按
    ffmpeg 分片逐片起独立 Recognition 任务，各片句子时间戳加上片起始偏移后拼接；
    任一片失败整条按失败处理（不写缓存）。时长探测失败时按未知时长走单任务
    旧路径（行为与分片改造前完全一致）。
    返回 None（且不写缓存）的情形：ASR 返回空文本、ffmpeg/ASR 抛异常、缓存损坏
    以外的任何失败——调用方记入 failed_assets 继续处理其余素材，不崩溃。
    缓存 JSON 结构：{asset_id, model, sentences, transcribed_at}（分片转写的
    model 带 `+chunked` 标记，字段保持兼容）。
    """
    wav_path = Path(wav_path)
    cache_dir = Path(cache_dir)
    cache_path = cache_dir / f"{asset_id}.json"
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = None  # 缓存损坏当作没有，重新转写
        if isinstance(cached, dict) and isinstance(cached.get("sentences"), list):
            return cached

    recognizer = recognizer or _recognize_wav_sentences
    transcoder = transcoder or _ffmpeg_transcode_16k_mono
    segmenter = segmenter or _segment_wav_with_ffmpeg
    tmp_path: Path | None = None
    used_chunking = False
    try:
        tmp_path = transcoder(wav_path)
        duration_s = _wav_duration_seconds(tmp_path)
        chunks_plan = (
            plan_chunks(duration_s, ASR_MAX_CHUNK_SECONDS) if duration_s is not None else []
        )
        if len(chunks_plan) <= 1:
            sentences = recognizer(tmp_path)
        else:
            sentences = _recognize_wav_in_chunks(tmp_path, chunks_plan, recognizer, segmenter)
            used_chunking = True
    except Exception:  # noqa: BLE001 — 转码/切片/ASR 失败按损坏素材处理，不崩溃
        return None
    finally:
        if tmp_path is not None and tmp_path != wav_path:
            tmp_path.unlink(missing_ok=True)

    normalized: list[dict[str, Any]] = []
    for sentence in sentences:
        if not isinstance(sentence, dict):
            continue
        text = str(sentence.get("text") or "").strip()
        if not text:
            continue
        normalized.append(
            {
                "text": text,
                "begin_ms": _int_or(sentence.get("begin_ms", sentence.get("begin_time")), 0) or 0,
                "end_ms": _int_or(sentence.get("end_ms", sentence.get("end_time")), 0) or 0,
            }
        )
    if not normalized:
        return None

    payload = {
        "asset_id": str(asset_id),
        "model": f"{model}+chunked" if used_chunking else model,
        "sentences": normalized,
        "transcribed_at": _utc_now_iso(),
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def _format_transcript_for_prompt(sentences: list[dict[str, Any]], *, max_sentences: int = 200) -> str:
    lines: list[str] = []
    for i, sentence in enumerate(sentences[:max_sentences], 1):
        begin = _int_or(sentence.get("begin_ms"), 0) or 0
        end = _int_or(sentence.get("end_ms"), 0) or 0
        text = str(sentence.get("text") or "").strip()
        lines.append(f"[{i}] {begin}-{end}ms {text}")
    return "\n".join(lines)


def _build_extraction_messages(transcript_text: str) -> list[dict[str, str]]:
    tag_gloss = "、".join(f"{tag}({_PHENOMENON_GLOSS[tag]})" for tag in PHENOMENON_TAGS)
    system = (
        "你是电话对话语料标注与评测集构造专家。你只输出一个 JSON 对象，"
        "不输出任何解释、markdown 围栏或注释。"
    )
    user = (
        "下面是一通云蝠真实电话录音的 ASR 转写（纯 ASR 输出，带毫秒时间戳，"
        "没有说话人标注；电话对话是轮流说话的）。\n"
        "请一次性完成 5 项任务，只输出一个 JSON 对象，字段如下：\n"
        '1) "phenomena"：本通录音出现的现象清单，每条 {"tag": "...", "quote": "对应原句"}，'
        f"tag 只能取白名单：{tag_gloss}。\n"
        '2) "turns"：说话人轮次切分与角色归属，按对话顺序输出 '
        '{"speaker": "S1"/"S2", "role": "agent"/"callee", "text": "合并后的完整轮次"}；'
        "agent=外呼方/坐席，callee=接听方；把相邻同一说话人的 ASR 碎句合并成完整轮次；"
        "S1/S2 与角色完全以说话内容判断（通常坐席先开口，但不要只靠位置猜）。\n"
        '3) "judge_anchors"：{"natural": [...], "robotic": [...]}，从原转写分别挑 1 段'
        "「接话极自然」和「明显机器味/翻车」的 2~4 轮片段，每段 "
        '{"turns": ["原句1", "原句2", ...], "note": "为什么"}；'
        "turns 必须是一个含 2~4 个字符串的数组，每个元素照抄原转写文本"
        "（不要给索引，不要改写，不要合并成一整段）。\n"
        '4) "multiturn_cases"：双轨多轮案例共 5 条 = 轨道 A 恰好 3 条 + 轨道 B 恰好 2 条：\n'
        f"   - 轨道 A（采购询价迁移）：把本通录音的现象组合与情绪弧线迁移改写成"
        f"「{TRACK_A_SCENARIO_BRIEF}」场景的现象事件卡；必须剥离云蝠原行业词"
        "（原录音是什么行业，行业词都不得出现），不得逐字复制原句（防背台词），"
        "但现象触发时机与情绪起伏要保留。\n"
        "     【轨道 A 角色方向铁律（严禁反写）】打电话来的 AI = 采购方（买家，深圳觅拓，想租 4070/4090 塔式工作站）；"
        "对手（opponent）= 接电话的塔式工作站租赁供应商（优易电脑租赁的老板/销售/档口/前台，卖方/出租方，手里有现货和报价）。"
        "严禁把 opponent_persona 写成采购负责人、行政兼采购、租用方或买家！"
        "opening_line 必须是供应商接起电话的应答（例如「喂，你好，优易这边」「喂，哪位？」），"
        "严禁写成外呼推销开场（如「打扰一下，问下贵司有没有租赁需求」）。"
        "events 必须从供应商接电话的视角设计（如反问买家台数/租期/预算、怀疑买家是 AI 或同行套价、部分拒绝只做 4090、嫌烦催加微信发配置单、听不清/打断等）。\n"
        "     每条字段："
        '{"track": "A", "phenomenon_tags": [...], "opening_line": "供应商接起电话的第一句", '
        '"opponent_persona": "供应商销售/老板/前台人设一两句", '
        '"events": [{"tag": "...", "trigger_hint": "什么时机抛出", '
        '"example_tone": "示例语气（是语气示例，不是让演员照念的台词）"}]}，'
        "events 2~3 条且 tag 全在白名单内。\n"
        "   - 轨道 B（原场景通用）：保留原录音场景的轻量任务人设，"
        "禁止出现采购、工作站、租赁、4090/4070 等采购场景词。每条在轨道 A 字段基础上，"
        '把 profile_id 换成 "generic_role": {"identity": "身份", "objective": "沟通目的", '
        '"facts": ["3~5 条已知事实"], "boundaries": ["1~3 条禁止瞎编的边界"], '
        '"opening_template": "开场模板一句"}，generic_role 五个字段都必须非空。\n'
        '5) "snapshots"：单轮棘手瞬间快照恰好 2 条（轨道 A、B 各 1 条）：'
        '{"track": "A"/"B", "phenomenon_tag": "...", '
        '"history": [{"role": "agent"/"callee", "text": "..."}]（1~3 轮）, '
        '"hello_streak": 非负整数, "interruption_streak": 非负整数, '
        '"user_input": "最棘手的那句用户输入", '
        '"assertions": {"max_chars": 期望回复最大字数(整数), "forbidden_phrases": ["禁词"], '
        '"must_not_hangup": true/false, "expected_action": "期望策略一句话"}}。\n'
        "轨道 A 的 phenomenon_tags/events 要从本通录音真实出现过的现象里取材；"
        "全部 tag 只能取白名单。只输出 JSON。\n\n"
        "转写稿（[序号] 开始-结束 毫秒 文本）：\n"
        f"{transcript_text}"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _parse_strict_json_object(raw: str) -> dict[str, Any]:
    """严格 JSON 解析：剥掉 markdown 围栏后必须是 JSON 对象，否则抛 ValueError。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("not a json object")


async def _brain_generate(
    brain: Any,
    messages: list[dict[str, str]],
    *,
    max_tokens: int = EXTRACTION_MAX_TOKENS,
    temperature: float = 0.2,
) -> str:
    request = BrainRequest(
        messages=messages,
        params=TurnParams(
            temperature=temperature,
            max_tokens=max_tokens,
            history_turns=0,
            presence_penalty=0.0,
        ),
    )
    return await brain.generate(request)


_TRACK_A_BUYER_PERSONA_RE = re.compile(
    r"(?:采购负责人|采购主管|行政兼采购|行政负责人|IT采购|工厂采购|租用方|承租方|买方|需要租|想租|预算敏感|设计公司|创业公司|创业团队|影视后期|工作室的行政|技术负责人)"
)
_TRACK_A_OUTBOUND_OPENING_RE = re.compile(
    r"(?:打扰一下.*(?:租赁|工作站|询价|需求)|想跟您确认.*(?:租赁|询价|需求)|想问下贵司.*(?:询价|租赁|需求)|方便问下贵司.*(?:算力|租赁|需求)|想简单了解一下您的需求|听说你们这边有.*工作站|月租可以给您报一下)"
)


def _is_track_a_role_reversed(opening: str, persona: str) -> bool:
    """拦截轨道 A 角色反转：对手被写成买方/采购方，或开场白写成外呼推销。"""
    if _TRACK_A_BUYER_PERSONA_RE.search(persona):
        return True
    if _TRACK_A_OUTBOUND_OPENING_RE.search(opening):
        return True
    return False


def _normalize_extraction(payload: dict[str, Any], asset_id: str, profile_id: str) -> dict[str, Any]:
    """把 LLM 输出清洗为强约束结构：白名单过滤、字段校验、双轨配额与 id 分配。"""
    phenomena: list[dict[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for entry in payload.get("phenomena") or []:
        if not isinstance(entry, dict):
            continue
        tag = str(entry.get("tag") or "").strip()
        quote = str(entry.get("quote") or "").strip()
        if tag in PHENOMENON_TAGS and quote and (tag, quote) not in seen_pairs:
            seen_pairs.add((tag, quote))
            phenomena.append({"tag": tag, "quote": quote})

    turns: list[dict[str, str]] = []
    for entry in payload.get("turns") or []:
        if not isinstance(entry, dict):
            continue
        speaker = str(entry.get("speaker") or "").strip().upper()
        role = str(entry.get("role") or "").strip().lower()
        text = str(entry.get("text") or "").strip()
        if speaker in {"S1", "S2"} and role in {"agent", "callee"} and text:
            turns.append({"speaker": speaker, "role": role, "text": text})

    anchors: dict[str, list[dict[str, Any]]] = {"natural": [], "robotic": []}
    raw_anchors = payload.get("judge_anchors")
    if isinstance(raw_anchors, dict):
        for kind in ("natural", "robotic"):
            for entry in raw_anchors.get(kind) or []:
                if not isinstance(entry, dict):
                    continue
                anchor_turns = [str(t).strip() for t in (entry.get("turns") or []) if str(t or "").strip()]
                if not (2 <= len(anchor_turns) <= 4):
                    continue
                anchors[kind].append(
                    {
                        "asset_id": asset_id,
                        "kind": kind,
                        "turns": anchor_turns,
                        "note": str(entry.get("note") or "").strip(),
                    }
                )

    multiturn: list[dict[str, Any]] = []
    collision_count = 0
    for entry in payload.get("multiturn_cases") or []:
        if not isinstance(entry, dict):
            continue
        track = str(entry.get("track") or "").strip().upper()
        if track not in {"A", "B"}:
            continue
        tags = _dedupe_keep_order(
            [str(t).strip() for t in (entry.get("phenomenon_tags") or []) if str(t or "").strip() in PHENOMENON_TAGS]
        )
        if not tags:
            continue
        events: list[dict[str, str]] = []
        for raw_event in entry.get("events") or []:
            if not isinstance(raw_event, dict):
                continue
            event_tag = str(raw_event.get("tag") or "").strip()
            if event_tag not in PHENOMENON_TAGS:
                continue
            events.append(
                {
                    "tag": event_tag,
                    "trigger_hint": str(raw_event.get("trigger_hint") or "").strip(),
                    "example_tone": str(raw_event.get("example_tone") or "").strip(),
                }
            )
        opening = str(entry.get("opening_line") or "").strip()
        persona = str(entry.get("opponent_persona") or "").strip()
        if not (opening and persona) or not (2 <= len(events) <= 3):
            continue
        base: dict[str, Any] = {
            "asset_id": asset_id,
            "track": track,
            "phenomenon_tags": tags,
            "opening_line": opening,
            "opponent_persona": persona,
            "events": events,
        }
        if track == "A":
            if _is_track_a_role_reversed(opening, persona):
                continue
            # profile_id 只信本进程传入的真实值，LLM 给的值一律替换（防幻觉 profile）
            multiturn.append({**base, "profile_id": profile_id})
            continue
        role_raw = entry.get("generic_role")
        if not isinstance(role_raw, dict):
            continue
        identity = str(role_raw.get("identity") or "").strip()
        objective = str(role_raw.get("objective") or "").strip()
        facts = [str(f).strip() for f in (role_raw.get("facts") or []) if str(f or "").strip()]
        boundaries = [str(b).strip() for b in (role_raw.get("boundaries") or []) if str(b or "").strip()]
        opening_template = str(role_raw.get("opening_template") or "").strip()
        if not (identity and objective and facts and boundaries and opening_template):
            continue  # 轨道 B 五字段必须齐全
        if opening == opening_template:
            # 开场撞车：对手开场模板与开场白 strip 后完全同句 → 双方必然鸡同鸭讲
            # （双方连念同一句开场白），整条过滤并计数（随抽取产物上报，不静默丢弃）。
            collision_count += 1
            continue
        multiturn.append(
            {
                **base,
                "generic_role": {
                    "identity": identity,
                    "objective": objective,
                    "facts": facts,
                    "boundaries": boundaries,
                    "opening_template": opening_template,
                },
            }
        )
    track_a = [c for c in multiturn if c["track"] == "A"][:MULTITURN_TRACK_A_PER_ASSET]
    track_b = [c for c in multiturn if c["track"] == "B"][:MULTITURN_TRACK_B_PER_ASSET]
    for i, case in enumerate(track_a, 1):
        case["case_id"] = f"{asset_id}-MTA{i}"
    for i, case in enumerate(track_b, 1):
        case["case_id"] = f"{asset_id}-MTB{i}"

    snapshots: list[dict[str, Any]] = []
    for entry in payload.get("snapshots") or []:
        if not isinstance(entry, dict):
            continue
        track = str(entry.get("track") or "").strip().upper()
        tag = str(entry.get("phenomenon_tag") or "").strip()
        if track not in {"A", "B"} or tag not in PHENOMENON_TAGS:
            continue
        history: list[dict[str, str]] = []
        for raw_turn in entry.get("history") or []:
            if not isinstance(raw_turn, dict):
                continue
            turn_role = str(raw_turn.get("role") or "").strip().lower()
            turn_text = str(raw_turn.get("text") or "").strip()
            if turn_role in {"agent", "callee"} and turn_text:
                history.append({"role": turn_role, "text": turn_text})
        user_input = str(entry.get("user_input") or "").strip()
        if not history or not user_input:
            continue
        raw_assertions = entry.get("assertions") if isinstance(entry.get("assertions"), dict) else {}
        snapshots.append(
            {
                "asset_id": asset_id,
                "track": track,
                "phenomenon_tag": tag,
                "history": history[:3],
                "hello_streak": max(0, _int_or(entry.get("hello_streak"), 0) or 0),
                "interruption_streak": max(0, _int_or(entry.get("interruption_streak"), 0) or 0),
                "user_input": user_input,
                "assertions": {
                    "max_chars": _positive_int_or(raw_assertions.get("max_chars"), 120),
                    "forbidden_phrases": [
                        str(p).strip()
                        for p in (raw_assertions.get("forbidden_phrases") or [])
                        if str(p or "").strip()
                    ],
                    "must_not_hangup": bool(raw_assertions.get("must_not_hangup", True)),
                    "expected_action": str(raw_assertions.get("expected_action") or "").strip(),
                },
            }
        )
    snap_a = next((s for s in snapshots if s["track"] == "A"), None)
    snap_b = next((s for s in snapshots if s["track"] == "B"), None)
    picked_snapshots = [s for s in (snap_a, snap_b) if s is not None][:SNAPSHOTS_PER_ASSET]
    for i, snapshot in enumerate(picked_snapshots, 1):
        snapshot["snapshot_id"] = f"{asset_id}-SNAP-{snapshot['track']}{i}"

    return {
        "asset_id": asset_id,
        "phenomena": phenomena,
        "turns": turns,
        "judge_anchors": anchors,
        "multiturn_cases": track_a + track_b,
        "snapshots": picked_snapshots,
        "filtered_track_b_opening_collisions": collision_count,
    }


def _extraction_completeness(normalized: dict[str, Any]) -> tuple[int, int]:
    """抽取产物完整度评分：主分 0~4（轨道 A、轨道 B、评委锚点、单轮快照各 1 分），
    次分为产物条目总数——同为 3/4 时，条目更全的一份胜出（防止「有锚点但少快照」
    输给「有快照但缺锚点」的并列尝试）。"""
    score = 0
    if any(case["track"] == "A" for case in normalized["multiturn_cases"]):
        score += 1
    if any(case["track"] == "B" for case in normalized["multiturn_cases"]):
        score += 1
    if normalized["judge_anchors"]["natural"] or normalized["judge_anchors"]["robotic"]:
        score += 1
    if normalized["snapshots"]:
        score += 1
    total_items = (
        len(normalized["multiturn_cases"])
        + len(normalized["judge_anchors"]["natural"])
        + len(normalized["judge_anchors"]["robotic"])
        + len(normalized["snapshots"])
    )
    return score, total_items


def extract_phenomena_and_cases(
    transcript: dict[str, Any],
    asset_id: str,
    brain: Any,
    *,
    profile_id: str = DEFAULT_TRACK_A_PROFILE_ID,
    attempts: int = EXTRACTION_ATTEMPTS,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any] | None:
    """LLM 一次性抽取：现象清单 + 说话人轮次/角色 + 评委锚点 + 双轨案例 + 单轮快照。

    brain 是任何带 ``async generate(request) -> str`` 的主脑（线上用
    OpenAICompatibleChatBrain）。严格 JSON 解析，失败重试 1 次；重试后仍不完整时
    返回多次尝试里最完整的一份（至少要有双轨案例，否则返回 None，调用方记日志
    跳过，不崩溃）。
    """
    sentences = list((transcript or {}).get("sentences") or [])
    if not sentences:
        return None
    transcript_text = _format_transcript_for_prompt(sentences)
    reason = "unknown"
    best: tuple[dict[str, Any], tuple[int, int]] | None = None
    for attempt in range(1, max(1, int(attempts)) + 1):
        messages = _build_extraction_messages(transcript_text)
        if attempt > 1:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"上一次输出无法使用（原因：{reason}）。"
                        "请重新只输出一个完整、合法的 JSON 对象，不要任何解释或 markdown 围栏。"
                    ),
                }
            )
        try:
            raw = asyncio.run(_brain_generate(brain, messages))
            payload = _parse_strict_json_object(raw)
        except Exception as err:  # noqa: BLE001 — LLM/JSON 失败重试一次，再失败跳过
            reason = f"LLM/JSON 失败: {type(err).__name__}"
            if log:
                log(f"[{asset_id}] 第 {attempt} 次抽取失败: {reason}")
            continue
        normalized = _normalize_extraction(payload, str(asset_id), profile_id)
        filtered_collisions = int(normalized.get("filtered_track_b_opening_collisions") or 0)
        if filtered_collisions and log:
            log(
                f"[{asset_id}] 第 {attempt} 次抽取过滤轨道 B 开场撞车案例 {filtered_collisions} 条"
                "（opening_line 与 opening_template 同句）"
            )
        if not normalized["multiturn_cases"]:
            reason = "无有效双轨案例"
            if log:
                log(f"[{asset_id}] 第 {attempt} 次抽取校验失败: {reason}")
            continue
        score = _extraction_completeness(normalized)
        if best is None or score > best[1]:
            best = (normalized, score)
        if score[0] == 4:
            return normalized
        reason = f"产物不完整（{score[0]}/4：缺轨道 A/B、评委锚点或快照）"
        if log:
            log(f"[{asset_id}] 第 {attempt} 次抽取不完整: {reason}")
    if best is not None:
        if log:
            log(f"[{asset_id}] 多次尝试后采用最完整的一份（{best[1][0]}/4）")
        return best[0]
    return None


def _drop_reused_track_b_opening_collisions(
    cases: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """旧产物复用前的轨道 B 开场撞车过滤（与新抽取 ``_normalize_extraction`` 同一条闸）。

    Task 2 的撞车过滤只写在新抽取归一化里；缓存续跑复用的旧产物（buckets 重组
    路径）没过这道闸，旧 28 条里的撞车案例继续流通——dev 集 asset_05f38ce90541-MTB1
    实测对手第 1 轮逐字复读 AI 开场白、双方死锁拖满 max_turns（wave1 评测
    8.0 → 1.6）。口径与新抽取一致：strip 后 ``opening_line == opening_template``
    的轨道 B 案例整条剔除；返回（保留案例, 剔除数），剔除数由调用方写进 payload
    的 ``filtered_track_b_opening_collisions`` 键随既有汇总打印上报，不静默丢弃。
    """
    kept: list[dict[str, Any]] = []
    dropped = 0
    for case in cases:
        role = case.get("generic_role")
        if (
            str(case.get("track") or "").strip().upper() == "B"
            and isinstance(role, dict)
        ):
            opening = str(case.get("opening_line") or "").strip()
            template = str(role.get("opening_template") or "").strip()
            if opening and template and opening == template:
                dropped += 1
                continue
        kept.append(case)
    return kept, dropped


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        parsed = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _read_json_list(path: Path, key: str) -> list[dict[str, Any]]:
    values = _read_json_object(path).get(key)
    if not isinstance(values, list):
        return []
    return [v for v in values if isinstance(v, dict)]


def run_ingest(
    source_dir: Path,
    *,
    count: int = DEFAULT_SAMPLE_COUNT,
    include_all: bool = False,
    out_dir: Path | str = DEFAULT_OUT_DIR,
    cache_dir: Path | str = DEFAULT_CACHE_DIR,
    recognizer: Callable[[Path], list[dict[str, Any]]] | None = None,
    transcoder: Callable[[Path], Path] | None = None,
    brain: Any = None,
    profile_id: str = DEFAULT_TRACK_A_PROFILE_ID,
    dev_ratio: float = 0.7,
    seed: int = 42,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """端到端流水线：目录加载 → 去重过滤 → 分层抽样 → 转写（缓存续跑）→ LLM 抽取
    → 按 asset 防泄漏切分 → 落盘 4 个产物文件。

    同一 asset_id 的全部产物必同 split（assign_splits_by_asset 保证，自检复核）。
    out-dir 已有旧产物时：旧抽取产物按 asset 复用（不再调 LLM），转写走缓存
    （不再调 ASR），并全量合并（--count 变小也不会丢已有样本）。
    """
    source_dir = Path(source_dir)
    out_dir = Path(out_dir)
    cache_dir = Path(cache_dir)
    catalog = dedup_and_filter_catalog(load_yunfu_catalog(source_dir))

    old_multiturn = _read_json_list(out_dir / MULTITURN_FILES_NAME, "cases")
    old_snapshots = _read_json_list(out_dir / SNAPSHOTS_FILES_NAME, "snapshots")
    old_anchors = _read_json_list(out_dir / ANCHORS_FILES_NAME, "anchors")
    old_rows = {
        str(row.get("asset_id")): row
        for row in _read_json_object(out_dir / MANIFEST_FILES_NAME).get("assets") or []
        if isinstance(row, dict) and row.get("asset_id")
    }

    # 断点续跑：旧抽取产物按 asset 归组，直接复用（不重复调 LLM）
    old_payloads: dict[str, dict[str, Any]] = {}

    def _bucket(aid: str) -> dict[str, Any]:
        return old_payloads.setdefault(
            aid, {"multiturn_cases": [], "snapshots": [], "judge_anchors": {"natural": [], "robotic": []}}
        )

    for case in old_multiturn:
        aid = str(case.get("asset_id") or "")
        if aid:
            _bucket(aid)["multiturn_cases"].append(dict(case))
    for snap in old_snapshots:
        aid = str(snap.get("asset_id") or "")
        if aid:
            _bucket(aid)["snapshots"].append(dict(snap))
    for anchor in old_anchors:
        aid = str(anchor.get("asset_id") or "")
        if aid and anchor.get("kind") in ("natural", "robotic"):
            _bucket(aid)["judge_anchors"][str(anchor["kind"])].append(dict(anchor))
    processed_ids = {aid for aid, payload in old_payloads.items() if payload["multiturn_cases"]}

    existing_ids = set(processed_ids)
    for row in old_rows.values():
        if row.get("status") == "ok":
            existing_ids.add(str(row["asset_id"]))

    target = len(catalog) if include_all else max(0, int(count))
    selected = stratified_sample(catalog, target_count=target, seed=seed, existing_ids=existing_ids)

    if brain is None:
        from services.conversation.brain import OpenAICompatibleChatBrain

        brain = OpenAICompatibleChatBrain(timeout_seconds=EXTRACTION_TIMEOUT_SECONDS)

    extractions: dict[str, dict[str, Any]] = {}
    for aid, payload in old_payloads.items():
        if not payload["multiturn_cases"]:
            continue
        # 旧产物复用同样过轨道 B 开场撞车闸（Wave 2）：Task 2 的过滤只写在新抽取
        # 归一化里，缓存续跑复用的旧产物没过这道闸（asset_05f38ce90541-MTB1 死锁
        # 案例即由此漏进 v1 集合）。剔除数写进 payload 的
        # filtered_track_b_opening_collisions 键，随下方既有汇总一并统计打印。
        kept_cases, dropped = _drop_reused_track_b_opening_collisions(
            payload["multiturn_cases"]
        )
        if dropped:
            payload["multiturn_cases"] = kept_cases
            payload["filtered_track_b_opening_collisions"] = (
                int(payload.get("filtered_track_b_opening_collisions") or 0) + dropped
            )
            if log:
                log(
                    f"[{aid}] 旧产物复用过滤轨道 B 开场撞车案例 {dropped} 条"
                    "（opening_line 与 opening_template 同句）"
                )
        extractions[aid] = payload
    failed_assets: list[dict[str, str]] = []
    transcribed_ok = 0
    extracted_ok = 0
    for item in selected:
        aid = str(item["asset_id"])
        transcript = transcribe_audio_cached(
            item["path"], cache_dir, aid, recognizer=recognizer, transcoder=transcoder, model=ASR_MODEL
        )
        if transcript is None:
            failed_assets.append({"asset_id": aid, "reason": "asr_failed"})
            continue
        transcribed_ok += 1
        if aid in extractions:
            extracted_ok += 1  # 旧产物复用（缓存续跑），不再调 LLM
            continue
        extraction = extract_phenomena_and_cases(
            transcript, aid, brain, profile_id=profile_id, log=log
        )
        if extraction is None:
            failed_assets.append({"asset_id": aid, "reason": "extraction_failed"})
            continue
        extractions[aid] = extraction
        extracted_ok += 1

    multiturn_cases = [c for payload in extractions.values() for c in payload["multiturn_cases"]]
    snapshot_cases = [s for payload in extractions.values() for s in payload["snapshots"]]
    # 轨道 B 开场撞车过滤的总计数（新抽取 + 旧产物复用两条路径都写该键；旧产物
    # 原本不带此键，复用路径剔除过才补写，未剔除按 0 计）
    collision_filtered = sum(
        int(payload.get("filtered_track_b_opening_collisions") or 0)
        for payload in extractions.values()
    )
    old_splits = {
        str(case.get("asset_id")): str(case["split"])
        for case in [*old_multiturn, *old_snapshots]
        if case.get("asset_id") and case.get("split") in ("dev", "holdout")
    }
    assigned = assign_splits_by_asset(
        multiturn_cases + snapshot_cases, dev_ratio=dev_ratio, seed=seed, existing_splits=old_splits
    )
    assigned_multiturn = [c for c in assigned if "case_id" in c]
    assigned_snapshots = [s for s in assigned if "snapshot_id" in s]
    split_by_asset = {str(c["asset_id"]): str(c["split"]) for c in assigned}

    anchors: list[dict[str, Any]] = []
    for payload in extractions.values():
        for kind in ("natural", "robotic"):
            for anchor in payload["judge_anchors"][kind]:
                aid = str(anchor.get("asset_id") or "")
                if aid in split_by_asset:
                    anchors.append(dict(anchor, kind=kind, split=split_by_asset[aid]))

    per_asset_splits: dict[str, set[str]] = {}
    for entry in [*assigned, *anchors]:
        per_asset_splits.setdefault(str(entry["asset_id"]), set()).add(str(entry["split"]))
    leakage_ok = all(len(splits) == 1 for splits in per_asset_splits.values())

    # manifest 行：当前选样的每条 + 旧产物里未被本次选样的 asset（防 --count 缩量丢样本）
    asset_rows: list[dict[str, Any]] = []
    seen_row_ids: set[str] = set()
    for item in selected:
        aid = str(item["asset_id"])
        row: dict[str, Any] = {
            "asset_id": aid,
            "group": item.get("group"),
            "group_raw": item.get("group_raw"),
            "title": item.get("title"),
            "path": str(item.get("path") or ""),
            "size_bytes": item.get("size_bytes"),
            "status": "ok" if aid in extractions else "failed",
        }
        if row["status"] == "ok":
            row["split"] = split_by_asset.get(aid)
            row["phenomena"] = extractions[aid].get("phenomena") or []
        asset_rows.append(row)
        seen_row_ids.add(aid)
    for aid in sorted(extractions):
        if aid in seen_row_ids:
            continue
        old_row = old_rows.get(aid) or {}
        asset_rows.append(
            {
                "asset_id": aid,
                "group": old_row.get("group"),
                "group_raw": old_row.get("group_raw"),
                "title": old_row.get("title"),
                "path": str(old_row.get("path") or ""),
                "size_bytes": old_row.get("size_bytes"),
                "status": "ok",
                "split": split_by_asset.get(aid),
                "phenomena": extractions[aid].get("phenomena") or [],
            }
        )
        seen_row_ids.add(aid)
    for failure in failed_assets:
        aid = failure["asset_id"]
        if aid in seen_row_ids:
            continue
        item = next((it for it in selected if str(it["asset_id"]) == aid), {})
        asset_rows.append(
            {
                "asset_id": aid,
                "group": item.get("group"),
                "group_raw": item.get("group_raw"),
                "title": item.get("title"),
                "path": str(item.get("path") or ""),
                "size_bytes": item.get("size_bytes"),
                "status": "failed",
                "reason": failure["reason"],
            }
        )
        seen_row_ids.add(aid)

    group_stats: dict[str, dict[str, int]] = {}
    for row in asset_rows:
        stats = group_stats.setdefault(
            str(row.get("group") or "未分组"), {"assets": 0, "ok": 0, "failed": 0}
        )
        stats["assets"] += 1
        stats["ok" if row["status"] == "ok" else "failed"] += 1

    dev_assets = sum(1 for splits in per_asset_splits.values() if "dev" in splits)
    holdout_assets = sum(1 for splits in per_asset_splits.values() if "holdout" in splits)
    dev_cases = sum(1 for c in assigned if c["split"] == "dev") + sum(
        1 for a in anchors if a["split"] == "dev"
    )
    holdout_cases = sum(1 for c in assigned if c["split"] == "holdout") + sum(
        1 for a in anchors if a["split"] == "holdout"
    )

    now = _utc_now_iso()
    out_dir.mkdir(parents=True, exist_ok=True)

    def _write_json(name: str, doc: dict[str, Any]) -> Path:
        path = out_dir / name
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    path_multiturn = _write_json(MULTITURN_FILES_NAME, {"generated_at": now, "cases": assigned_multiturn})
    path_snapshots = _write_json(SNAPSHOTS_FILES_NAME, {"generated_at": now, "snapshots": assigned_snapshots})
    path_anchors = _write_json(
        ANCHORS_FILES_NAME,
        {
            "generated_at": now,
            "note": "评委校准锚点候选（从云蝠原转写抽取），待人工审阅后冻结为 judge_anchors.json",
            "anchors": anchors,
        },
    )
    path_manifest = _write_json(
        MANIFEST_FILES_NAME,
        {
            "generated_at": now,
            "source_dir": str(source_dir),
            "requested_count": target,
            "include_all": include_all,
            "seed": seed,
            "assets": asset_rows,
            "failed_assets": failed_assets,
            "group_stats": group_stats,
            "split_stats": {
                "dev_assets": dev_assets,
                "holdout_assets": holdout_assets,
                "dev_cases": dev_cases,
                "holdout_cases": holdout_cases,
            },
        },
    )

    return {
        "counts": {
            "selected": len(selected),
            "transcribed_ok": transcribed_ok,
            "extracted_ok": extracted_ok,
            "failed": len(failed_assets),
            "filtered_track_b_opening_collisions": collision_filtered,
        },
        "failed_assets": failed_assets,
        "group_stats": group_stats,
        "split_stats": {
            "dev_assets": dev_assets,
            "holdout_assets": holdout_assets,
            "dev_cases": dev_cases,
            "holdout_cases": holdout_cases,
        },
        "leakage_ok": leakage_ok,
        "files": {
            "manifest": str(path_manifest),
            "cases_multiturn": str(path_multiturn),
            "cases_snapshots": str(path_snapshots),
            "judge_anchors_candidate": str(path_anchors),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="云蝠对话基准：DashScope ASR 缓存转写 + LLM 现象/双轨案例抽取流水线（Task 3）"
    )
    parser.add_argument("--source-dir", required=True, help="云蝠素材目录（含 下载清单.csv 与音频文件）")
    parser.add_argument("--count", type=int, default=DEFAULT_SAMPLE_COUNT, help="分层抽样目标条数（默认 28）")
    parser.add_argument("--all", dest="include_all", action="store_true", help="全量增量扩量（保护已有样本）")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help=f"产物目录（默认 {DEFAULT_OUT_DIR}）")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR), help=f"转写缓存目录（默认 {DEFAULT_CACHE_DIR}）")
    parser.add_argument("--profile-id", default=DEFAULT_TRACK_A_PROFILE_ID, help="轨道 A 使用的真实 profile_id")
    parser.add_argument("--seed", type=int, default=42, help="抽样/切分随机种子（默认 42，确定性可复现）")
    args = parser.parse_args(argv)

    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")  # 只装载，绝不打印任何 .env 值
    except ImportError:
        pass

    summary = run_ingest(
        args.source_dir,
        count=args.count,
        include_all=args.include_all,
        out_dir=Path(args.out_dir),
        cache_dir=Path(args.cache_dir),
        profile_id=args.profile_id,
        seed=args.seed,
        log=print,
    )
    counts = summary["counts"]
    print(
        f"[yunfu-ingest] 选样 {counts['selected']} 条；转写成功 {counts['transcribed_ok']}；"
        f"抽取成功 {counts['extracted_ok']}；失败 {counts['failed']}；"
        f"过滤轨道 B 开场撞车 {counts['filtered_track_b_opening_collisions']} 条"
    )
    for group, stats in sorted(summary["group_stats"].items()):
        print(f"  分组 {group}: assets={stats['assets']} ok={stats['ok']} failed={stats['failed']}")
    splits = summary["split_stats"]
    print(
        f"[yunfu-ingest] dev assets={splits['dev_assets']} / holdout assets={splits['holdout_assets']}；"
        f"dev cases={splits['dev_cases']} / holdout cases={splits['holdout_cases']}"
    )
    if summary["failed_assets"]:
        print("[yunfu-ingest] failed_assets:")
        for failure in summary["failed_assets"]:
            print(f"  - {failure['asset_id']}: {failure['reason']}")
    print(
        "[yunfu-ingest] 泄漏自检: "
        + ("通过（无 asset_id 跨 split）" if summary["leakage_ok"] else "失败！存在 asset_id 跨 split")
    )
    for name, path in summary["files"].items():
        print(f"[yunfu-ingest] 产物 {name} -> {path}")
    return 0 if summary["leakage_ok"] and counts["extracted_ok"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
