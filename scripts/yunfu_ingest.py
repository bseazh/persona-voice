#!/usr/bin/env python3
"""云蝠对话基准 —— 素材目录加载、去重过滤、分层抽样与防泄漏切分（离线纯函数）。

云蝠对话基准 Task 2（docs/superpowers/plans/2026-12-30-yunfu-dialogue-benchmark.md）。
本模块只含确定性离线逻辑：无网络、无 ASR、无 LLM（Task 3 再扩）。

分组映射策略（真实「下载清单.csv」的分组取值 → 6 大目标分组）：
  营销获客→营销获客、销售跟进→营销获客（云蝠「销售跟进」即营销获客话术）、
  满意度回访→满意度回访、产品演示→产品演示、客户服务→客户服务、
  预约邀约→预约邀约、招聘面试→招聘面试；
  其余取值（如「未分组」）映射为 None，由 dedup_and_filter_catalog 过滤。
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
from pathlib import Path
from typing import Any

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
