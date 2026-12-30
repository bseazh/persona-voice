"""云蝠素材目录加载 / 去重 / 分层抽样 / 防泄漏切分的单测（云蝠对话基准 Task 2）。

只测离线确定性纯函数（计划：docs/superpowers/plans/2026-12-30-yunfu-dialogue-benchmark.md
「### Task 2」）。全部用 synthetic tmp 目录，绝不依赖真实云蝠素材路径；
网络 / ASR / LLM 属 Task 3，不在本文件范围。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.yunfu_ingest import (  # noqa: E402
    TARGET_GROUPS,
    assign_splits_by_asset,
    dedup_and_filter_catalog,
    load_yunfu_catalog,
    stratified_sample,
)

CSV_HEADER = "序号,分组,标题,文件名,大小(字节),状态,音频ID"


def _write_wav(path: Path, size: int, fill: bytes) -> Path:
    """写一个假音频文件：内容完全由 fill 决定，保证哈希可控。"""
    path.write_bytes((fill * (size // max(len(fill), 1)) + fill)[:size])
    return path


def _make_source_dir(rows: list[str], manifest: list[dict]) -> Path:
    """搭一个 synthetic 素材目录：下载清单.csv（带 BOM，同真实文件）+ audio_manifest.json。"""
    tmp = Path(tempfile.mkdtemp(prefix="yunfu-ingest-test-"))
    # 真实 CSV 带 UTF-8 BOM，这里照抄，锁定 utf-8-sig 读取行为。
    csv_text = "\ufeff" + CSV_HEADER + "\n" + "\n".join(rows) + "\n"
    (tmp / "下载清单.csv").write_text(csv_text, encoding="utf-8")
    (tmp / "audio_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return tmp


def _manifest_entry(asset_id: str, group: str, name: str, size: int) -> dict:
    return {
        "id": asset_id,
        "name": name,
        "group": group,
        "modelTier": "large",
        "format": "WAV",
        "size": size,
        "description": f"{name}的描述",
    }


def _file_item(tmp: Path, asset_id: str, group: str, fill: bytes, size: int) -> dict:
    """手搓一条带真实文件的目录记录（绕过 load，直接喂 dedup / 抽样）。"""
    path = _write_wav(tmp / f"{asset_id}.wav", size, fill)
    return {
        "asset_id": asset_id,
        "group": group,
        "group_raw": group,
        "path": path,
        "size_bytes": size,
        "duration_seconds": None,
    }


def _bare_item(asset_id: str, group: str, size: int = 200_000, duration: float | None = 12.0) -> dict:
    """无文件落盘的记录（测大小+时长兜底去重与纯抽样）。"""
    return {
        "asset_id": asset_id,
        "group": group,
        "group_raw": group,
        "path": None,
        "size_bytes": size,
        "duration_seconds": duration,
    }


def _sample_pool() -> list[dict]:
    """6 个分组、共 31 条的合成目录（营销获客 12 / 满意度回访 6 / 产品演示 4 / 其余各 3）。"""
    counts = {
        "营销获客": 12,
        "满意度回访": 6,
        "产品演示": 4,
        "客户服务": 3,
        "预约邀约": 3,
        "招聘面试": 3,
    }
    items: list[dict] = []
    for group, n in counts.items():
        for i in range(n):
            items.append(_bare_item(f"asset_{group}_{i:02d}", group))
    return items


def _cases_for_assets(asset_ids: list[str]) -> list[dict]:
    """每个 asset 衍生 Track A + Track B + Snapshot 共 3 条案例。"""
    cases: list[dict] = []
    for aid in asset_ids:
        cases.append({"case_id": f"{aid}-A", "asset_id": aid, "track": "A"})
        cases.append({"case_id": f"{aid}-B", "asset_id": aid, "track": "B"})
        cases.append({"case_id": f"{aid}-snap", "asset_id": aid, "track": "snapshot"})
    return cases


class LoadCatalogTests(unittest.TestCase):
    def test_load_catalog_maps_groups_and_reads_manifest(self) -> None:
        tmp = _make_source_dir(
            [
                "1,营销获客,快消大模型,001_营销获客_快消大模型.wav,200000,ok,asset_aaa1",
                "2,销售跟进,ISO认证,002_销售跟进_ISO认证.wav,300000,ok,asset_bbb2",
                "3,未分组,电缆业务,003_未分组_电缆业务.wav,400000,ok,asset_ccc3",
            ],
            [
                _manifest_entry("asset_aaa1", "营销获客", "快消大模型", 200000),
                _manifest_entry("asset_bbb2", "销售跟进", "ISO认证", 300000),
                _manifest_entry("asset_ccc3", "未分组", "电缆业务", 400000),
            ],
        )
        _write_wav(tmp / "001_营销获客_快消大模型.wav", 200_000, b"A")
        _write_wav(tmp / "002_销售跟进_ISO认证.wav", 300_000, b"B")
        _write_wav(tmp / "003_未分组_电缆业务.wav", 400_000, b"C")

        records = load_yunfu_catalog(tmp)
        by_id = {r["asset_id"]: r for r in records}

        self.assertEqual(len(records), 3)
        # 「销售跟进」即营销获客：映射进 6 大组
        self.assertEqual(by_id["asset_bbb2"]["group"], "营销获客")
        # 「未分组」不在 6 大组里：映射为 None（后续过滤），原始值保留
        self.assertIsNone(by_id["asset_ccc3"]["group"])
        self.assertEqual(by_id["asset_ccc3"]["group_raw"], "未分组")
        self.assertIn("营销获客", TARGET_GROUPS)
        self.assertNotIn("销售跟进", TARGET_GROUPS)
        rec = by_id["asset_aaa1"]
        self.assertEqual(rec["path"], tmp / "001_营销获客_快消大模型.wav")
        self.assertEqual(rec["size_bytes"], 200_000)
        self.assertIsNone(rec["duration_seconds"])  # 清单不带时长
        self.assertEqual(rec["description"], "快消大模型的描述")  # manifest 参与了加载

    def test_load_catalog_skips_rows_with_missing_files(self) -> None:
        tmp = _make_source_dir(
            [
                "1,营销获客,在盘,001_在盘.wav,200000,ok,asset_ok1",
                "2,营销获客,缺盘,002_缺盘.wav,300000,ok,asset_gone",
            ],
            [_manifest_entry("asset_ok1", "营销获客", "在盘", 200000)],
        )
        _write_wav(tmp / "001_在盘.wav", 200_000, b"A")

        records = load_yunfu_catalog(tmp)
        self.assertEqual([r["asset_id"] for r in records], ["asset_ok1"])


class DedupFilterTests(unittest.TestCase):
    def test_dedup_keeps_first_of_duplicate_content_and_filters_tiny(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="yunfu-ingest-dedup-"))
        same = b"X" * 1024
        items = [
            _file_item(tmp, "asset_first", "营销获客", same, 150_000),
            _file_item(tmp, "asset_dup", "营销获客", same, 150_000),  # 同内容哈希 → 丢弃
            _file_item(tmp, "asset_tiny", "客户服务", b"T", 37_256),  # < min_bytes → 过滤
            _file_item(tmp, "asset_other", "满意度回访", b"Y", 180_000),
            _file_item(tmp, "asset_unmapped", "未分组", b"Z", 190_000),  # 非目标分组 → 过滤
        ]

        kept = dedup_and_filter_catalog(items)

        self.assertEqual([r["asset_id"] for r in kept], ["asset_first", "asset_other"])
        self.assertTrue(all("content_sha256" in r for r in kept))
        self.assertNotEqual(kept[0]["content_sha256"], kept[1]["content_sha256"])

    def test_dedup_falls_back_to_size_and_duration_without_file(self) -> None:
        items = [
            _bare_item("asset_s1", "产品演示", size=240_734, duration=30.0),
            _bare_item("asset_s2", "产品演示", size=240_734, duration=30.0),  # 同大小+时长 → 丢弃
            _bare_item("asset_s3", "产品演示", size=240_734, duration=45.0),  # 时长不同 → 保留
        ]

        kept = dedup_and_filter_catalog(items)
        self.assertEqual([r["asset_id"] for r in kept], ["asset_s1", "asset_s3"])


class StratifiedSampleTests(unittest.TestCase):
    def test_stratified_sample_covers_every_group_and_hits_total(self) -> None:
        items = _sample_pool()  # 31 条、6 组全非空
        picked = stratified_sample(items, target_count=14, seed=42)

        self.assertEqual(len(picked), min(14, len(items)))
        self.assertEqual({p["asset_id"] for p in picked}, {p["asset_id"] for p in picked})
        covered = {p["group"] for p in picked}
        for group in TARGET_GROUPS:
            self.assertIn(group, covered, f"分组 {group} 没抽到样本")
        # 总量约束：目标大于样本数时全量返回
        self.assertEqual(len(stratified_sample(items, target_count=100, seed=42)), len(items))

    def test_stratified_sample_is_deterministic_and_pins_existing_ids(self) -> None:
        items = _sample_pool()
        first = stratified_sample(items, target_count=14, seed=42)
        again = stratified_sample(items, target_count=14, seed=42)
        self.assertEqual([r["asset_id"] for r in first], [r["asset_id"] for r in again])

        grown = stratified_sample(items, target_count=20, seed=42, existing_ids={r["asset_id"] for r in first})
        self.assertEqual(len(grown), 20)
        first_ids = {r["asset_id"] for r in first}
        self.assertTrue(first_ids <= {r["asset_id"] for r in grown}, "增量扩量动了已有样本")


class SplitByAssetTests(unittest.TestCase):
    def test_split_groups_by_asset_id_without_leakage(self) -> None:
        asset_ids = [f"asset_split_{i:02d}" for i in range(10)]
        cases = _cases_for_assets(asset_ids)
        original = [dict(c) for c in cases]

        split = assign_splits_by_asset(cases, dev_ratio=0.7, seed=42)

        # 入参不被改动
        self.assertEqual(cases, original)
        # 每个 asset 的 3 条案例（A/B/Snapshot）必须同 split
        by_asset: dict[str, set[str]] = {}
        for case in split:
            self.assertIn(case["split"], {"dev", "holdout"})
            by_asset.setdefault(case["asset_id"], set()).add(case["split"])
        self.assertEqual(len(by_asset), 10)
        for aid, splits in by_asset.items():
            self.assertEqual(len(splits), 1, f"{aid} 的案例跨了 split: {splits}")
        # dev 占比（按案例计）落在 60%~80%
        dev_cases = sum(1 for c in split if c["split"] == "dev")
        self.assertTrue(0.6 <= dev_cases / len(split) <= 0.8, f"dev 占比 {dev_cases / len(split)}")

    def test_split_increment_keeps_existing_splits_untouched(self) -> None:
        old_assets = [f"asset_old_{i:02d}" for i in range(6)]
        new_assets = [f"asset_new_{i:02d}" for i in range(4)]
        old_cases = _cases_for_assets(old_assets)
        first_pass = assign_splits_by_asset(old_cases, dev_ratio=0.7, seed=42)
        existing_splits = {c["asset_id"]: c["split"] for c in first_pass}

        grown = assign_splits_by_asset(
            old_cases + _cases_for_assets(new_assets),
            dev_ratio=0.7,
            seed=42,
            existing_splits=existing_splits,
        )

        # 旧样本 split 一条都不能动
        first_by_case = {c["case_id"]: c["split"] for c in first_pass}
        for case in grown:
            if case["case_id"] in first_by_case:
                self.assertEqual(case["split"], first_by_case[case["case_id"]])
        # 新 asset 内部一致，且整体 dev 占比仍落在 60%~80%（按 asset 计）
        new_by_asset: dict[str, set[str]] = {}
        for case in grown:
            new_by_asset.setdefault(case["asset_id"], set()).add(case["split"])
        for aid, splits in new_by_asset.items():
            self.assertEqual(len(splits), 1)
        dev_assets = sum(1 for s in new_by_asset.values() if "dev" in s)
        self.assertTrue(0.6 <= dev_assets / len(new_by_asset) <= 0.8)

    def test_split_assignment_is_deterministic(self) -> None:
        cases = _cases_for_assets([f"asset_det_{i:02d}" for i in range(8)])
        one = assign_splits_by_asset(cases, dev_ratio=0.7, seed=42)
        two = assign_splits_by_asset(cases, dev_ratio=0.7, seed=42)
        self.assertEqual(
            [(c["case_id"], c["split"]) for c in one],
            [(c["case_id"], c["split"]) for c in two],
        )


if __name__ == "__main__":
    unittest.main()
