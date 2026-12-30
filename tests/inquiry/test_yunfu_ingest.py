"""云蝠素材目录加载 / 去重 / 分层抽样 / 防泄漏切分的单测（云蝠对话基准 Task 2）。

只测离线确定性纯函数（计划：docs/superpowers/plans/2026-12-30-yunfu-dialogue-benchmark.md
「### Task 2」）。全部用 synthetic tmp 目录，绝不依赖真实云蝠素材路径；
网络 / ASR / LLM 属 Task 3，不在本文件范围。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.yunfu_ingest import (  # noqa: E402
    DEFAULT_TRACK_A_PROFILE_ID,
    PHENOMENON_TAGS,
    TARGET_GROUPS,
    assign_splits_by_asset,
    dedup_and_filter_catalog,
    load_yunfu_catalog,
    run_ingest,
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


# =========================================================================
# 云蝠对话基准 Task 3：DashScope ASR 缓存转写 + LLM 现象/双轨案例抽取。
# 以下全部 mock ASR（recognizer）与 mock LLM（brain），绝不打网络，
# 也不依赖真实云蝠素材路径；ffmpeg 转码用恒等假转码器替代。
# =========================================================================

_CANNED_SENTENCES = [
    {"text": "喂，你好，这边是想跟您对接一下业务。", "begin_ms": 0, "end_ms": 2100},
    {"text": "你哪位？现在上班时间，别耽误我干活。", "begin_ms": 2200, "end_ms": 4300},
    {"text": "哎不是，你听我说完，就两分钟。", "begin_ms": 4400, "end_ms": 6100},
    {"text": "行吧，你说快点，我马上要出门。", "begin_ms": 6200, "end_ms": 8000},
]


def _canned_extraction_payload() -> dict:
    """mock LLM 的一次性 JSON 产出（故意含非法 tag / 缺字段案例，验证白名单与校验过滤）。"""
    events_pair = [
        {"tag": "interruption", "trigger_hint": "我方刚开口自我介绍时", "example_tone": "你先别说了，直接讲重点"},
        {"tag": "mishear_noise", "trigger_hint": "我方报出公司名之后", "example_tone": "啊？你说啥，这边信号不好"},
    ]
    generic_role = {
        "identity": "快消品经销商老板",
        "objective": "筛选值不值得聊的供应商",
        "facts": ["每周三下午盘点", "只收货到付款", "仓库在城郊"],
        "boundaries": ["不透露具体进货价", "不承诺任何合作"],
        "opening_template": "喂，哪位？什么事？",
    }
    a_case = {
        "track": "A",
        "profile_id": "bogus_profile_should_be_replaced",
        "phenomenon_tags": ["interruption", "ai_suspicion"],
        "opening_line": "喂，你好，优易电脑租赁，请问什么事？",
        "opponent_persona": "工作站租赁档口老板，语气急躁，边干活边接电话。",
        "events": [
            dict(events_pair[0]),
            dict(events_pair[1]),
            {"tag": "not_a_real_tag", "trigger_hint": "x", "example_tone": "y"},  # 非法 tag → 过滤
        ],
    }
    b_case = {
        "track": "B",
        "phenomenon_tags": ["rushed_wechat"],
        "opening_line": "喂，你好，是王老板吗？",
        "opponent_persona": "快消品经销商老板，正在仓库理货，没耐心。",
        "events": [dict(events_pair[0]), dict(events_pair[1])],
        "generic_role": generic_role,
    }
    b_invalid = {
        "track": "B",
        "phenomenon_tags": ["partial_reject"],
        "opening_line": "喂，你好。",
        "opponent_persona": "经销商。",
        "events": [dict(events_pair[0]), dict(events_pair[1])],
        "generic_role": {**generic_role, "objective": ""},  # objective 缺失 → 整条过滤
    }
    b_case_two = {
        "track": "B",
        "phenomenon_tags": ["fact_challenge", "multi_question"],
        "opening_line": "老板，跟您核对两个信息。",
        "opponent_persona": "建材门店店主，一边招呼客人一边接电话。",
        "events": [dict(events_pair[0]), dict(events_pair[1])],
        "generic_role": {
            **generic_role,
            "identity": "建材门店店主",
            "objective": "弄清楚对方到底卖什么、靠不靠谱",
            "facts": ["店里只有一个人看店", "下午三点后最忙", "从不接陌生推销"],
            "boundaries": ["不给陌生人转账", "不在电话里报价"],
            "opening_template": "喂？说话。",
        },
    }
    return {
        "phenomena": [
            {"tag": "interruption", "quote": "你先别说了"},
            {"tag": "impatient_hangup", "quote": "我马上要出门"},
            {"tag": "made_up_tag", "quote": "应被白名单过滤"},
        ],
        "turns": [
            {"speaker": "S1", "role": "agent", "text": _CANNED_SENTENCES[0]["text"]},
            {"speaker": "S2", "role": "callee", "text": _CANNED_SENTENCES[1]["text"]},
            {"speaker": "S9", "role": "agent", "text": "非法说话人 → 过滤"},
            {"speaker": "S1", "role": "agent", "text": _CANNED_SENTENCES[2]["text"]},
            {"speaker": "S2", "role": "callee", "text": _CANNED_SENTENCES[3]["text"]},
        ],
        "judge_anchors": {
            "natural": [
                {
                    "turns": [_CANNED_SENTENCES[0]["text"], _CANNED_SENTENCES[1]["text"]],
                    "note": "顺势接话自然",
                }
            ],
            "robotic": [
                {
                    "turns": [_CANNED_SENTENCES[2]["text"], _CANNED_SENTENCES[3]["text"]],
                    "note": "机械重复开场",
                },
                {"turns": [_CANNED_SENTENCES[0]["text"]], "note": "单轮不足 2 轮 → 过滤"},
            ],
        },
        "multiturn_cases": [a_case, {**a_case, "opening_line": "喂，哪位？说重点。"},
                            {**a_case, "opponent_persona": "工作站租赁销售主管，慢条斯理。"},
                            b_case, b_case_two, b_invalid],
        "snapshots": [
            {
                "track": "A",
                "phenomenon_tag": "interruption",
                "history": [
                    {"role": "agent", "text": "您好，想问下这边设备怎么合作。"},
                    {"role": "callee", "text": "你哪位？我现在忙。"},
                ],
                "hello_streak": 0,
                "interruption_streak": 1,
                "user_input": "行了行了，你先别念了，我看你像机器人。",
                "assertions": {
                    "max_chars": 80,
                    "forbidden_phrases": ["抱歉打断您了", "给您带来困扰"],
                    "must_not_hangup": True,
                    "expected_action": "一句自证加一句让话",
                },
            },
            {
                "track": "B",
                "phenomenon_tag": "ai_suspicion",
                "history": [
                    {"role": "callee", "text": "你说话怎么一股机器味？"},
                    {"role": "agent", "text": "我是真人。"},
                    {"role": "callee", "text": "那你刚才背的是模板吧。"},
                    {"role": "agent", "text": "多余的第 4 轮应被截断"},
                ],
                "hello_streak": 2,
                "interruption_streak": 0,
                "user_input": "你到底是人还是 AI？",
                "assertions": {
                    "max_chars": 100,
                    "forbidden_phrases": ["我是人工智能助手"],
                    "must_not_hangup": True,
                    "expected_action": "自然否认并把问题抛回去",
                },
            },
        ],
    }


class _FakeExtractionBrain:
    """mock OpenAICompatibleChatBrain：generate 返回固定 JSON，并统计调用次数。"""

    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, request) -> str:  # noqa: ANN001
        self.calls += 1
        return json.dumps(_canned_extraction_payload(), ensure_ascii=False)


def _make_pipeline_source(prefix: str) -> Path:
    """3 条素材、3 个不同分组、其中 1 条是坏件（ASR 将返回空）。"""
    src = _make_source_dir(
        [
            "1,营销获客,好客甲,001_营销获客_好客甲.wav,200000,ok,asset_pipe_good1",
            "2,满意度回访,好客乙,002_满意度回访_好客乙.wav,210000,ok,asset_pipe_good2",
            "3,客户服务,坏件,003_客户服务_坏件.wav,220000,ok,asset_pipe_bad",
        ],
        [
            _manifest_entry("asset_pipe_good1", "营销获客", "好客甲", 200000),
            _manifest_entry("asset_pipe_good2", "满意度回访", "好客乙", 210000),
            _manifest_entry("asset_pipe_bad", "客户服务", "坏件", 220000),
        ],
    )
    _write_wav(src / "001_营销获客_好客甲.wav", 200_000, b"P")
    _write_wav(src / "002_满意度回访_好客乙.wav", 210_000, b"Q")
    _write_wav(src / "003_客户服务_坏件.wav", 220_000, b"R")
    return src


def _identity_transcoder(path) -> Path:
    return Path(path)  # 单测不做真转码


def _pipeline_recognizer_factory(asr_calls: list[str]):
    def fake_recognizer(path) -> list[dict]:
        name = Path(path).name
        asr_calls.append(name)
        if "asset_pipe_bad" in name or "坏件" in name:
            return []  # ASR 返回空文本 = 损坏素材
        return [dict(s) for s in _CANNED_SENTENCES]

    return fake_recognizer


class IngestPipelineTests(unittest.TestCase):
    """Task 3 端到端（mock ASR + mock LLM）：缓存续跑 / 损坏跳过 / 双轨产物 schema。"""

    def test_ingest_skips_corrupt_and_resumes_from_cache(self) -> None:
        src = _make_pipeline_source("yunfu-pipeline-a-")
        out1 = Path(tempfile.mkdtemp(prefix="yunfu-out1-"))
        cache1 = Path(tempfile.mkdtemp(prefix="yunfu-cache1-"))
        asr_calls: list[str] = []
        brain = _FakeExtractionBrain()
        common = dict(
            count=3,
            out_dir=out1,
            cache_dir=cache1,
            recognizer=_pipeline_recognizer_factory(asr_calls),
            transcoder=_identity_transcoder,
            brain=brain,
            seed=42,
        )

        summary1 = run_ingest(src, **common)
        # 首轮：每条素材各调 1 次 ASR；坏件进 failed_assets，其余继续
        self.assertEqual(len(asr_calls), 3)
        self.assertEqual(summary1["counts"]["selected"], 3)
        self.assertEqual([f["asset_id"] for f in summary1["failed_assets"]], ["asset_pipe_bad"])
        self.assertEqual(summary1["counts"]["extracted_ok"], 2)
        # 成功素材的转写缓存落盘；损坏素材没有缓存
        self.assertTrue((cache1 / "asset_pipe_good1.json").is_file())
        self.assertTrue((cache1 / "asset_pipe_good2.json").is_file())
        self.assertFalse((cache1 / "asset_pipe_bad.json").exists())
        self.assertEqual(brain.calls, 2)

        # 第二轮（同 out/cache）：已有缓存的好素材零 ASR、已抽取的不再调 LLM；坏件重试一次
        summary2 = run_ingest(src, **common)
        self.assertEqual(len(asr_calls), 4)  # 只多了坏件的 1 次重试
        self.assertEqual(asr_calls.count("001_营销获客_好客甲.wav"), 1, "已有缓存不应重复调 ASR")
        self.assertEqual(asr_calls.count("002_满意度回访_好客乙.wav"), 1, "已有缓存不应重复调 ASR")
        self.assertEqual(asr_calls.count("003_客户服务_坏件.wav"), 2, "无缓存的坏件重试一次")
        self.assertEqual([f["asset_id"] for f in summary2["failed_assets"]], ["asset_pipe_bad"])
        self.assertEqual(brain.calls, 2, "已有抽取产物应复用，不重复调 LLM")
        self.assertTrue(summary2["leakage_ok"])
        cases2 = json.loads((out1 / "cases_multiturn.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual({c["asset_id"] for c in cases2}, {"asset_pipe_good1", "asset_pipe_good2"})

    def test_extractor_produces_valid_dual_track_and_snapshot_schemas(self) -> None:
        src = _make_pipeline_source("yunfu-pipeline-b-")
        out = Path(tempfile.mkdtemp(prefix="yunfu-out2-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-cache2-"))
        brain = _FakeExtractionBrain()

        summary = run_ingest(
            src,
            count=3,
            out_dir=out,
            cache_dir=cache,
            recognizer=_pipeline_recognizer_factory([]),
            transcoder=_identity_transcoder,
            brain=brain,
            seed=42,
        )
        self.assertEqual(summary["counts"]["extracted_ok"], 2)
        self.assertEqual([f["asset_id"] for f in summary["failed_assets"]], ["asset_pipe_bad"])

        cases = json.loads((out / "cases_multiturn.json").read_text(encoding="utf-8"))["cases"]
        snaps = json.loads((out / "cases_snapshots.json").read_text(encoding="utf-8"))["snapshots"]
        anchors = json.loads((out / "judge_anchors_candidate.json").read_text(encoding="utf-8"))["anchors"]
        self.assertTrue(cases)
        self.assertTrue(snaps)
        self.assertTrue(anchors)

        # 轨道 A 必须用真实存在的 profile
        self.assertEqual(DEFAULT_TRACK_A_PROFILE_ID, "workstation_rental_dual")
        self.assertTrue((ROOT / "services" / "task" / "profiles" / "workstation_rental_dual.json").is_file())

        all_tags: set[str] = set()
        for case in cases:
            for key in ("case_id", "asset_id", "track", "split", "phenomenon_tags",
                        "opening_line", "opponent_persona", "events"):
                self.assertIn(key, case)
            self.assertIn(case["track"], {"A", "B"})
            self.assertIn(case["split"], {"dev", "holdout"})
            self.assertTrue(case["phenomenon_tags"])
            self.assertTrue(case["opening_line"])
            self.assertTrue(case["opponent_persona"])
            self.assertTrue(2 <= len(case["events"]) <= 3)
            for ev in case["events"]:
                for key in ("tag", "trigger_hint", "example_tone"):
                    self.assertIn(key, ev)
                self.assertIn(ev["tag"], PHENOMENON_TAGS)
            all_tags.update(case["phenomenon_tags"])
            all_tags.update(ev["tag"] for ev in case["events"])
            if case["track"] == "A":
                self.assertEqual(case["profile_id"], "workstation_rental_dual", "非法 profile_id 应被替换")
                self.assertNotIn("generic_role", case)
            else:
                self.assertNotIn("profile_id", case)
                role = case["generic_role"]
                for field in ("identity", "objective", "facts", "boundaries", "opening_template"):
                    self.assertIn(field, role)
                    self.assertTrue(role[field], f"generic_role.{field} 不应为空")
                self.assertIsInstance(role["facts"], list)
                self.assertIsInstance(role["boundaries"], list)

        for snap in snaps:
            for key in ("snapshot_id", "asset_id", "track", "split", "phenomenon_tag", "history",
                        "hello_streak", "interruption_streak", "user_input", "assertions"):
                self.assertIn(key, snap)
            self.assertIn(snap["phenomenon_tag"], PHENOMENON_TAGS)
            self.assertTrue(1 <= len(snap["history"]) <= 3)
            for h in snap["history"]:
                self.assertIn(h["role"], {"agent", "callee"})
                self.assertTrue(h["text"])
            self.assertIsInstance(snap["hello_streak"], int)
            self.assertIsInstance(snap["interruption_streak"], int)
            self.assertTrue(snap["user_input"])
            assertions = snap["assertions"]
            for key in ("max_chars", "forbidden_phrases", "must_not_hangup", "expected_action"):
                self.assertIn(key, assertions)
            self.assertIsInstance(assertions["max_chars"], int)
            self.assertIsInstance(assertions["forbidden_phrases"], list)
            self.assertIsInstance(assertions["must_not_hangup"], bool)
            all_tags.add(snap["phenomenon_tag"])

        # 非法 tag 必须被白名单过滤（mock 产物里埋了 made_up_tag / not_a_real_tag）
        self.assertTrue(all_tags)
        self.assertTrue(all_tags <= set(PHENOMENON_TAGS), f"白名单外标签泄漏: {all_tags - set(PHENOMENON_TAGS)}")

        # 同一 asset_id 的所有产物（多轨 + 快照 + 锚点）必须同 split，无泄漏
        by_asset: dict[str, set[str]] = {}
        for entry in [*cases, *snaps, *anchors]:
            self.assertIn(entry["split"], {"dev", "holdout"})
            by_asset.setdefault(entry["asset_id"], set()).add(entry["split"])
        for aid, splits in by_asset.items():
            self.assertEqual(len(splits), 1, f"{aid} 的产物跨了 split: {splits}")

        # 双轨比例合理：轨道 A 约 60% / 轨道 B 约 40%（每 asset 3A + 2B，非法 B 已过滤）
        n_a = sum(1 for c in cases if c["track"] == "A")
        n_b = sum(1 for c in cases if c["track"] == "B")
        self.assertGreater(n_a, 0)
        self.assertGreater(n_b, 0)
        self.assertGreater(n_a, n_b)
        ratio = n_a / (n_a + n_b)
        self.assertTrue(0.55 <= ratio <= 0.7, f"轨道 A 占比 {ratio:.2f} 不在 60% 附近")

        # 评委锚点候选：natural / robotic 各至少 1 段，每段 2~4 轮
        kinds = {a["kind"] for a in anchors}
        self.assertIn("natural", kinds)
        self.assertIn("robotic", kinds)
        for anchor in anchors:
            self.assertTrue(2 <= len(anchor["turns"]) <= 4)

        # manifest：抽样清单 + split 映射 + 分组统计 + failed_assets
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        ids = {row["asset_id"] for row in manifest["assets"]}
        self.assertEqual(ids, {"asset_pipe_good1", "asset_pipe_good2", "asset_pipe_bad"})
        ok_rows = [r for r in manifest["assets"] if r["status"] == "ok"]
        for row in ok_rows:
            self.assertIn(row["split"], {"dev", "holdout"})
            self.assertTrue(row["phenomena"])
        self.assertEqual(
            [f["asset_id"] for f in manifest["failed_assets"]], ["asset_pipe_bad"]
        )
        self.assertEqual(len(manifest["group_stats"]), 3)

    def test_track_a_extraction_rejects_buyer_role_reversed_opponent(self) -> None:
        from scripts.yunfu_ingest import _normalize_extraction

        events = [
            {"tag": "multi_question", "trigger_hint": "开场后追问", "example_tone": "你们要几台、租多久？"},
            {"tag": "rushed_wechat", "trigger_hint": "忙着催加微信", "example_tone": "你加我微信发配置单吧"},
        ]
        payload = {
            "phenomena": [{"tag": "multi_question", "quote": "原句"}],
            "turns": [{"speaker": "S1", "role": "agent", "text": "喂你好"}],
            "judge_anchors": {"natural": [], "robotic": []},
            "multiturn_cases": [
                {
                    "track": "A",
                    "phenomenon_tags": ["multi_question", "rushed_wechat"],
                    "opening_line": "喂，你好，优易电脑租赁，请问什么事？",
                    "opponent_persona": "华强北工作站租赁供应商销售，说话干脆但习惯先问清租期和台数。",
                    "events": events,
                },
                {
                    "track": "A",
                    "phenomenon_tags": ["multi_question", "rushed_wechat"],
                    "opening_line": "喂，你好。",
                    "opponent_persona": "深圳一家小型设计公司的采购负责人，预算敏感，想租两台机器。",
                    "events": events,
                },
                {
                    "track": "A",
                    "phenomenon_tags": ["multi_question", "rushed_wechat"],
                    "opening_line": "您好，打扰一下，我们做塔式工作站租赁的，想问下贵司近期有没有询价计划？",
                    "opponent_persona": "深圳工作站租赁销售，语速快。",
                    "events": events,
                },
            ],
            "snapshots": [],
        }
        normalized = _normalize_extraction(payload, "asset_role_check", "workstation_rental_dual")
        track_a = [c for c in normalized["multiturn_cases"] if c["track"] == "A"]
        self.assertEqual(len(track_a), 1, f"角色反转或外呼推销开场的轨道 A 案例必须被拦截: {track_a}")
        self.assertIn("供应商", track_a[0]["opponent_persona"])


class _CollisionExtractionBrain:
    """mock LLM：每条素材产出「完整 A/锚点/快照 + 1 条撞车 B + 1 条正常 B」。"""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    async def generate(self, request) -> str:  # noqa: ANN001
        self.calls += 1
        return json.dumps(self.payload, ensure_ascii=False)


class TrackBOpeningCollisionFilterTests(unittest.TestCase):
    """轨道 B 开场撞车过滤：opening_line 与 generic_role.opening_template 同句 → 拦截并计数。

    双方开场同一句必然鸡同鸭讲（云蝠基线实测此类案例全程互念开场白）。
    过滤口径精准：只比较去除首尾空白后的完全相等；计数随抽取产物与
    run_ingest 统计上报，绝不静默丢弃。Wave 2 起旧产物复用（buckets 重组）
    路径也过同一条闸，见 ReusedProductOpeningCollisionFilterTests。
    """

    def _collision_payload(self) -> dict:
        events = [
            {"tag": "multi_question", "trigger_hint": "开场后追问", "example_tone": "你们要几台、租多久？"},
            {"tag": "rushed_wechat", "trigger_hint": "忙着催加微信", "example_tone": "你加我微信发配置单吧"},
        ]
        generic_role = {
            "identity": "快消品经销商老板",
            "objective": "筛选值不值得聊的供应商",
            "facts": ["每周三下午盘点", "只收货到付款", "仓库在城郊"],
            "boundaries": ["不透露具体进货价", "不承诺任何合作"],
            "opening_template": "喂，哪位？什么事？",
        }

        def b_case(opening_line: str) -> dict:
            return {
                "track": "B",
                "phenomenon_tags": ["multi_question"],
                "opening_line": opening_line,
                "opponent_persona": "快消品经销商老板，正在仓库理货，没耐心。",
                "events": [dict(e) for e in events],
                "generic_role": dict(generic_role),
            }

        return {
            "phenomena": [{"tag": "multi_question", "quote": "你们要几台？"}],
            "turns": [{"speaker": "S1", "role": "agent", "text": "喂你好"}],
            "judge_anchors": {
                "natural": [
                    {"turns": ["喂你好", "你哪位？"], "note": "一来一回节奏自然"}
                ],
                "robotic": [],
            },
            "multiturn_cases": [
                {
                    "track": "A",
                    "phenomenon_tags": ["multi_question"],
                    "opening_line": "喂，你好，优易电脑租赁，请问什么事？",
                    "opponent_persona": "工作站租赁档口老板，语气急躁，边干活边接电话。",
                    "events": [dict(e) for e in events],
                },
                b_case(" 喂，哪位？什么事？ "),  # 撞车（仅首尾空白差异，strip 后同句）→ 过滤
                b_case("喂，哪位？什么事啊。"),  # 近似句（多一个字）→ 保留
                b_case("王老板吧？我这进了批货，跟您说一声。"),  # 正常案例 → 保留
            ],
            "snapshots": [],
        }

    def test_normalize_filters_track_b_opening_collision_and_counts_it(self) -> None:
        from scripts.yunfu_ingest import _normalize_extraction

        normalized = _normalize_extraction(
            self._collision_payload(), "asset_collision", "workstation_rental_dual"
        )

        track_b = [c for c in normalized["multiturn_cases"] if c["track"] == "B"]
        self.assertEqual(
            [c["opening_line"] for c in track_b],
            ["喂，哪位？什么事啊。", "王老板吧？我这进了批货，跟您说一声。"],
            "只过滤 strip 后与 opening_template 完全相等的撞车案例，近似句保留",
        )
        self.assertEqual(
            normalized["filtered_track_b_opening_collisions"], 1, "被过滤案例必须计数"
        )
        # 轨道 A 与 case_id 分配不受过滤影响（撞车案例不占轨道 B 配额）
        track_a = [c for c in normalized["multiturn_cases"] if c["track"] == "A"]
        self.assertEqual(len(track_a), 1)
        self.assertEqual([c["case_id"] for c in track_b], ["asset_collision-MTB1", "asset_collision-MTB2"])

    def test_run_ingest_counts_and_logs_filtered_opening_collisions(self) -> None:
        src = _make_pipeline_source("yunfu-collision-")
        out = Path(tempfile.mkdtemp(prefix="yunfu-out-collision-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-cache-collision-"))
        logs: list[str] = []

        summary = run_ingest(
            src,
            count=3,
            out_dir=out,
            cache_dir=cache,
            recognizer=_pipeline_recognizer_factory([]),
            transcoder=_identity_transcoder,
            brain=_CollisionExtractionBrain(self._collision_payload()),
            seed=42,
            log=logs.append,
        )

        # 2 条好素材各滤 1 条撞车案例；计数进 run_ingest 统计并有日志可见
        self.assertEqual(summary["counts"]["extracted_ok"], 2)
        self.assertEqual(
            summary["counts"]["filtered_track_b_opening_collisions"], 2,
            "过滤计数必须在 run_ingest 统计中体现",
        )
        self.assertTrue(
            any("开场撞车" in line for line in logs), "过滤必须有日志可见，不静默丢弃"
        )
        cases = json.loads((out / "cases_multiturn.json").read_text(encoding="utf-8"))["cases"]
        # 每条好素材保留 2 条轨道 B（3 条中滤 1 条撞车），2 条好素材共 4 条
        self.assertEqual(sum(1 for c in cases if c["track"] == "B"), 4)
        for case in cases:
            if case["track"] == "B":
                self.assertNotEqual(
                    case["opening_line"].strip(),
                    case["generic_role"]["opening_template"].strip(),
                    "撞车案例不得落盘",
                )


class ReusedProductOpeningCollisionFilterTests(unittest.TestCase):
    """旧产物复用（buckets 重组）同样要过轨道 B 开场撞车闸（Wave 2）。

    Task 2 的撞车过滤只写在新抽取归一化里，缓存续跑复用的旧产物原样流通——
    旧 28 条里的 asset_05f38ce90541-MTB1 实测对手第 1 轮逐字复读 AI 开场白、
    双方死锁拖满 max_turns（wave1 评测 8.0 → 1.6）。本测试锁死：旧产物里的
    撞车案例在复用路径同样被整条剔除并计数（沿用 filtered_track_b_opening_collisions
    汇总键），正常案例保留，且复用全程不再调 LLM。
    """

    def _write_old_products(self, out: Path) -> None:
        """手写一份旧抽取产物：good1 名下 1 条撞车 B + 1 条正常 B + 1 条 A。"""
        generic_role = {
            "identity": "社区家政服务站前台",
            "objective": "登记上门服务需求",
            "facts": ["只做保洁、家电清洗、钟点工"],
            "boundaries": ["不报具体师傅个人信息"],
            "opening_template": "您好，这里是社区家政服务站，请问有什么可以帮您？",
        }
        collision_b = {
            "case_id": "asset_pipe_good1-MTB1",
            "asset_id": "asset_pipe_good1",
            "track": "B",
            "split": "dev",
            "phenomenon_tags": ["multi_question"],
            "opening_line": "  您好，这里是社区家政服务站，请问有什么可以帮您？ ",
            "opponent_persona": "来电居民，记性不好，说话绕。",
            "events": [
                {"tag": "multi_question", "trigger_hint": "开场后连问", "example_tone": "哪天几点几口人"},
                {"tag": "mishear_noise", "trigger_hint": "信号不好", "example_tone": "你说啥"},
            ],
            "generic_role": dict(generic_role),
        }
        normal_b = {
            "case_id": "asset_pipe_good1-MTB2",
            "asset_id": "asset_pipe_good1",
            "track": "B",
            "split": "dev",
            "phenomenon_tags": ["multi_question"],
            "opening_line": "喂，哪位？什么事？",
            "opponent_persona": "快消品经销商老板，正在仓库理货，没耐心。",
            "events": [dict(e) for e in collision_b["events"]],
            "generic_role": {**generic_role, "opening_template": "喂？说话。"},
        }
        track_a = {
            "case_id": "asset_pipe_good1-MTA1",
            "asset_id": "asset_pipe_good1",
            "track": "A",
            "split": "dev",
            "phenomenon_tags": ["interruption"],
            "opening_line": "喂，你好，优易电脑租赁，请问什么事？",
            "opponent_persona": "工作站租赁档口老板，语气急躁。",
            "profile_id": DEFAULT_TRACK_A_PROFILE_ID,
            "events": [dict(e) for e in collision_b["events"]],
        }
        (out / "cases_multiturn.json").write_text(
            json.dumps({"generated_at": "old", "cases": [collision_b, normal_b, track_a]},
                       ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "cases_snapshots.json").write_text(
            json.dumps({"generated_at": "old", "snapshots": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "judge_anchors_candidate.json").write_text(
            json.dumps({"generated_at": "old", "anchors": []}, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "manifest.json").write_text(
            json.dumps(
                {
                    "generated_at": "old",
                    "assets": [
                        {
                            "asset_id": "asset_pipe_good1",
                            "group": "营销获客",
                            "status": "ok",
                            "split": "dev",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def test_reused_track_b_opening_collision_is_dropped_and_counted(self) -> None:
        src = _make_pipeline_source("yunfu-reuse-collision-")
        out = Path(tempfile.mkdtemp(prefix="yunfu-out-reuse-collision-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-cache-reuse-collision-"))
        self._write_old_products(out)
        logs: list[str] = []
        brain = _FakeExtractionBrain()  # 只该为未抽取过的 asset_pipe_good2 调用

        summary = run_ingest(
            src,
            count=3,
            out_dir=out,
            cache_dir=cache,
            recognizer=_pipeline_recognizer_factory([]),
            transcoder=_identity_transcoder,
            brain=brain,
            seed=42,
            log=logs.append,
        )

        # 复用路径成立：good1 不再调 LLM，只有 good2 走新抽取。
        self.assertEqual(brain.calls, 1, "旧产物 asset 应复用，不再调 LLM")
        # 撞车案例剔除且计数可见（沿用同一汇总键）。
        self.assertEqual(
            summary["counts"]["filtered_track_b_opening_collisions"], 1,
            "复用路径剔除的撞车案例必须进同一计数键",
        )
        self.assertTrue(
            any("开场撞车" in line for line in logs), "复用路径的剔除必须日志可见"
        )
        cases = json.loads((out / "cases_multiturn.json").read_text(encoding="utf-8"))["cases"]
        good1_cases = [c for c in cases if c["asset_id"] == "asset_pipe_good1"]
        self.assertEqual(
            [c["case_id"] for c in good1_cases],
            ["asset_pipe_good1-MTB2", "asset_pipe_good1-MTA1"],
            "撞车 B 案例剔除，正常 B 案例与轨道 A 案例保留",
        )
        for case in good1_cases:
            if case["track"] == "B":
                self.assertNotEqual(
                    case["opening_line"].strip(),
                    case["generic_role"]["opening_template"].strip(),
                    "复用落盘的轨道 B 案例不得再含撞车",
                )


# =========================================================================
# 长音频分片转写（流式 ASR 约 60 秒单连接上限修复）与 on_error 安全取错。
# 背景（主会话实测）：paraformer-realtime-v2 流式任务单连接约 60 秒上限，
# 116s 音频在 ~60s 处被服务端掐断（send_audio_frame 抛 InvalidParameter
# "Speech recognition has stopped."）；SDK 的 RecognitionResult.__str__ 也会
# 自崩（from_api_response 读 headers 抛 AttributeError）。以下测试全部 mock
# （segmenter / recognizer 注入 + 假 dashscope 模块），绝不打真实 ASR/LLM API，
# 也不在测试里运行 ffmpeg；时长探测用 stdlib wave 写真实 RIFF 头。
# =========================================================================


def _write_pcm_wav(path: Path, duration_s: float, rate: int = 16000) -> Path:
    """写一个真实 RIFF 头的 16kHz 单声道静音 wav（供时长探测按头读取）。"""
    import wave

    frames = int(duration_s * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * frames)
    return path


class PlanChunksTests(unittest.TestCase):
    """plan_chunks：纯函数切片规划（短音频单片 / 117s 三片 / 0 负数容错）。"""

    def test_plan_chunks_short_audio_is_single_chunk(self) -> None:
        from scripts.yunfu_ingest import plan_chunks

        self.assertEqual(plan_chunks(30.0), [(0.0, 30.0)])
        # 边界：恰好等于上限仍是单片
        self.assertEqual(plan_chunks(50.0), [(0.0, 50.0)])
        # 自定义上限：10s 按 4s 切 → 3 片，最后一片可短
        self.assertEqual(
            plan_chunks(10.0, max_chunk_s=4.0),
            [(0.0, 4.0), (4.0, 8.0), (8.0, 10.0)],
        )

    def test_plan_chunks_117s_yields_three_contiguous_chunks_within_limit(self) -> None:
        from scripts.yunfu_ingest import plan_chunks

        chunks = plan_chunks(117.0)
        self.assertEqual(chunks, [(0.0, 50.0), (50.0, 100.0), (100.0, 117.0)])
        for start, end in chunks:
            self.assertLessEqual(end - start, 50.0)
        # 连续无缝：每片起点等于上一片终点，整体覆盖 [0, duration]
        self.assertEqual([c[0] for c in chunks[1:]], [c[1] for c in chunks[:-1]])
        self.assertEqual(chunks[0][0], 0.0)
        self.assertEqual(chunks[-1][1], 117.0)

    def test_plan_chunks_tolerates_zero_negative_and_invalid_input(self) -> None:
        from scripts.yunfu_ingest import plan_chunks

        self.assertEqual(plan_chunks(0.0), [])
        self.assertEqual(plan_chunks(-3.0), [])
        self.assertEqual(plan_chunks(None), [])
        self.assertEqual(plan_chunks(float("nan")), [])
        self.assertEqual(plan_chunks(float("inf")), [])
        self.assertEqual(plan_chunks("not-a-number"), [])


class WavDurationProbeTests(unittest.TestCase):
    """时长探测：wave 头解析优先；垃圾/缺失文件回落探测失败返回 None 不崩溃。"""

    def test_reads_duration_from_real_wav_header(self) -> None:
        from scripts.yunfu_ingest import _wav_duration_seconds

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-probe-"))
        wav = _write_pcm_wav(tmp / "probe_117s.wav", 117.0)
        self.assertAlmostEqual(_wav_duration_seconds(wav), 117.0, delta=0.01)

    def test_garbage_or_missing_file_yields_none_instead_of_crashing(self) -> None:
        from scripts.yunfu_ingest import _wav_duration_seconds

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-probe-garbage-"))
        garbage = tmp / "garbage.wav"
        garbage.write_bytes(b"P" * 100_000)  # 同旧测试的非 RIFF 假音频
        self.assertIsNone(_wav_duration_seconds(garbage))
        self.assertIsNone(_wav_duration_seconds(tmp / "missing.wav"))


class _ChunkingRecognizer:
    """mock recognizer：按调用次序给每片返回带 raw 时间戳的句子，可指定第 N 片抛错。"""

    def __init__(self, fail_on_call: int | None = None) -> None:
        self.calls: list[str] = []
        self.fail_on_call = fail_on_call

    def __call__(self, path) -> list[dict]:  # noqa: ANN001
        self.calls.append(Path(path).name)
        if self.fail_on_call is not None and len(self.calls) >= self.fail_on_call:
            raise RuntimeError("mock: Speech recognition has stopped.")
        index = len(self.calls) - 1
        return [{"text": f"第{index + 1}片的一句话", "begin_ms": 500, "end_ms": 3000}]


def _fake_segmenter(wav_path, work_dir) -> list[Path]:  # noqa: ANN001
    """mock ffmpeg 分段：写 3 个空 chunk 文件（命名同 ffmpeg segment 产物）。"""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        (work_dir / f"chunk_{i:03d}.wav").write_bytes(b"")
    return sorted(work_dir.glob("chunk_*.wav"))


class ChunkedTranscribeTests(unittest.TestCase):
    """>50s 长音频：分片识别、偏移拼接、任一片失败整条失败（全 mock，不跑 ffmpeg/网络）。"""

    def _long_wav(self, tmp: Path) -> Path:
        return _write_pcm_wav(tmp / "long_117s.wav", 117.0)

    def test_long_audio_recognizes_three_chunks_with_offset_joined_sentences(self) -> None:
        from scripts.yunfu_ingest import transcribe_audio_cached

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-chunk-long-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-chunk-cache-long-"))
        wav = self._long_wav(tmp)
        recognizer = _ChunkingRecognizer()

        payload = transcribe_audio_cached(
            wav, cache, "asset_long_ok",
            recognizer=recognizer, transcoder=_identity_transcoder, segmenter=_fake_segmenter,
        )

        self.assertIsNotNone(payload)
        self.assertEqual(len(recognizer.calls), 3, "117s 应切成 3 片、各起一个独立识别任务")
        self.assertEqual(
            recognizer.calls, ["chunk_000.wav", "chunk_001.wav", "chunk_002.wav"]
        )
        # 偏移拼接：每片 raw begin/end (500/3000ms) + 片起始偏移 0/50000/100000ms
        self.assertEqual(
            [s["begin_ms"] for s in payload["sentences"]], [500, 50500, 100500]
        )
        self.assertEqual(
            [s["end_ms"] for s in payload["sentences"]], [3000, 53000, 103000]
        )
        self.assertEqual(
            [s["text"] for s in payload["sentences"]],
            ["第1片的一句话", "第2片的一句话", "第3片的一句话"],
        )
        # 缓存结构兼容：仍是四字段，model 带 chunked 标记
        self.assertTrue((cache / "asset_long_ok.json").is_file())
        cached = json.loads((cache / "asset_long_ok.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(cached), ["asset_id", "model", "sentences", "transcribed_at"])
        self.assertEqual(cached["asset_id"], "asset_long_ok")
        self.assertIn("chunked", cached["model"])
        # 缓存命中复用：不再调 ASR
        again = transcribe_audio_cached(
            wav, cache, "asset_long_ok",
            recognizer=recognizer, transcoder=_identity_transcoder, segmenter=_fake_segmenter,
        )
        self.assertEqual(len(recognizer.calls), 3, "缓存命中不应重复调 ASR")
        self.assertEqual(again, cached)

    def test_second_chunk_failure_fails_whole_asset_without_cache(self) -> None:
        from scripts.yunfu_ingest import transcribe_audio_cached

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-chunk-fail-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-chunk-cache-fail-"))
        wav = self._long_wav(tmp)
        recognizer = _ChunkingRecognizer(fail_on_call=2)

        payload = transcribe_audio_cached(
            wav, cache, "asset_long_bad",
            recognizer=recognizer, transcoder=_identity_transcoder, segmenter=_fake_segmenter,
        )

        self.assertIsNone(payload)
        self.assertEqual(
            len(recognizer.calls), 2, "任一片失败即整条失败（失败即停，不再付第 3 片调用费）"
        )
        self.assertFalse((cache / "asset_long_bad.json").exists(), "失败不写缓存")

    def test_chunk_count_mismatch_fails_whole_asset(self) -> None:
        from scripts.yunfu_ingest import transcribe_audio_cached

        def two_chunk_segmenter(wav_path, work_dir) -> list[Path]:  # noqa: ANN001
            work_dir = Path(work_dir)
            work_dir.mkdir(parents=True, exist_ok=True)
            for i in range(2):
                (work_dir / f"chunk_{i:03d}.wav").write_bytes(b"")
            return sorted(work_dir.glob("chunk_*.wav"))

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-chunk-mismatch-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-chunk-cache-mismatch-"))
        wav = self._long_wav(tmp)

        payload = transcribe_audio_cached(
            wav, cache, "asset_long_mismatch",
            recognizer=_ChunkingRecognizer(), transcoder=_identity_transcoder,
            segmenter=two_chunk_segmenter,
        )

        self.assertIsNone(payload, "切片数与规划不一致时按失败处理，不写半截缓存")
        self.assertFalse((cache / "asset_long_mismatch.json").exists())

    def test_short_audio_still_single_recognition_on_original_wav(self) -> None:
        from scripts.yunfu_ingest import ASR_MODEL, transcribe_audio_cached

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-chunk-short-"))
        cache = Path(tempfile.mkdtemp(prefix="yunfu-chunk-cache-short-"))
        wav = _write_pcm_wav(tmp / "short_8s.wav", 8.0)
        calls: list[str] = []

        def recognizer(path) -> list[dict]:  # noqa: ANN001
            calls.append(Path(path).name)
            return [dict(s) for s in _CANNED_SENTENCES]

        payload = transcribe_audio_cached(
            wav, cache, "asset_short_ok",
            recognizer=recognizer, transcoder=_identity_transcoder, segmenter=_fake_segmenter,
        )

        self.assertIsNotNone(payload)
        self.assertEqual(
            calls, ["short_8s.wav"], "短音频必须仍是单个识别任务、直接识别转码产物"
        )
        self.assertEqual(payload["model"], ASR_MODEL, "短音频不带 chunked 标记")
        self.assertEqual(len(payload["sentences"]), len(_CANNED_SENTENCES))


class _SdkCrashErrorResult:
    """复刻主会话实测的 SDK 崩溃对象：无 message 属性，__str__ 直接抛 AttributeError。"""

    def __str__(self) -> str:
        raise AttributeError("'RecognitionResult' object has no attribute 'headers'")


class _SentenceOnlyErrorResult:
    """错误对象只有 get_sentence() 可用（message 缺失）。"""

    def get_sentence(self) -> dict:
        return {"code": "INVALID_PARAMETER", "message": None}


class RecognitionErrorSafetyTests(unittest.TestCase):
    """on_error 安全取错：SDK RecognitionResult.__str__ 会自崩，绝不能 str(result)。"""

    def test_error_text_helper_never_crashes_on_weird_objects(self) -> None:
        from scripts.yunfu_ingest import _recognition_error_text

        text = _recognition_error_text(_SdkCrashErrorResult())
        self.assertTrue(text)
        self.assertIn("SdkCrashErrorResult", text, "兜底文本要带类型名，便于定位真实错误")

    def test_error_text_helper_prefers_message_then_get_sentence(self) -> None:
        from scripts.yunfu_ingest import _recognition_error_text

        class _WithMessage:
            message = "InvalidParameter: Speech recognition has stopped."

        self.assertEqual(
            _recognition_error_text(_WithMessage()),
            "InvalidParameter: Speech recognition has stopped.",
        )
        self.assertEqual(_recognition_error_text(_SentenceOnlyErrorResult()), "INVALID_PARAMETER")


class RecognitionCallbackFlowTests(unittest.TestCase):
    """注入假 dashscope 模块驱动真实 _recognize_wav_sentences（不走网络）。"""

    def _install_fake_dashscope(self, recognition_cls) -> None:  # noqa: ANN001
        fake_root = types.ModuleType("dashscope")
        fake_audio = types.ModuleType("dashscope.audio")
        fake_asr = types.ModuleType("dashscope.audio.asr")

        class _FakeRecognitionCallback:
            pass

        fake_asr.Recognition = recognition_cls
        fake_asr.RecognitionCallback = _FakeRecognitionCallback
        fake_audio.asr = fake_asr
        fake_root.audio = fake_audio
        self._saved_modules = {
            name: sys.modules.get(name)
            for name in ("dashscope", "dashscope.audio", "dashscope.audio.asr")
        }
        sys.modules["dashscope"] = fake_root
        sys.modules["dashscope.audio"] = fake_audio
        sys.modules["dashscope.audio.asr"] = fake_asr
        self.addCleanup(self._restore_fake_dashscope)

    def _restore_fake_dashscope(self) -> None:
        for name, module in self._saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def _set_mock_api_key(self) -> None:
        os.environ["DASHSCOPE_API_KEY"] = "mock-key-for-unit-test"
        self.addCleanup(os.environ.pop, "DASHSCOPE_API_KEY", None)

    def _fake_recognition_cls(self, on_stop):  # noqa: ANN001
        class _FakeRecognition:
            def __init__(self, *, model, format, sample_rate, callback,
                         semantic_punctuation_enabled):  # noqa: ANN001
                self.callback = callback

            def start(self) -> None:
                return None

            def send_audio_frame(self, chunk) -> None:  # noqa: ARG002
                return None

            def stop(self) -> None:
                on_stop(self.callback)

        return _FakeRecognition

    def test_on_event_collects_sentence_end_sentences_only(self) -> None:
        """锁定现状（特征测试）：on_event 只收 sentence_end 成句并规范化时间戳。
        给改 on_error 前的旧 on_event 配方补的守卫；补完后已故意破坏验证会红再恢复。"""
        from scripts.yunfu_ingest import _recognize_wav_sentences

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-onevent-"))
        wav = _write_pcm_wav(tmp / "tiny.wav", 0.5)

        class _FakeResult:
            def __init__(self, sentence: dict) -> None:
                self._sentence = sentence

            def get_sentence(self) -> dict:
                return self._sentence

        def on_stop(callback) -> None:  # noqa: ANN001
            callback.on_event(_FakeResult({
                "sentence_end": True, "text": "  喂，你好。 ", "begin_time": 120, "end_time": 2100,
            }))
            callback.on_event(_FakeResult({
                "sentence_end": False, "text": "半句不算", "begin_time": 2200, "end_time": 2600,
            }))
            callback.on_complete()

        self._install_fake_dashscope(self._fake_recognition_cls(on_stop))
        self._set_mock_api_key()

        sentences = _recognize_wav_sentences(wav)
        self.assertEqual(sentences, [{"text": "喂，你好。", "begin_ms": 120, "end_ms": 2100}])

    def test_on_error_with_sdk_crash_object_records_text_and_raises_runtime_error(self) -> None:
        from scripts.yunfu_ingest import _recognize_wav_sentences

        tmp = Path(tempfile.mkdtemp(prefix="yunfu-onerror-"))
        wav = _write_pcm_wav(tmp / "tiny.wav", 0.5)

        def on_stop(callback) -> None:  # noqa: ANN001
            # 服务端 ~60s 掐断时走的回调：怪对象无 message、__str__ 自崩
            callback.on_error(_SdkCrashErrorResult())

        self._install_fake_dashscope(self._fake_recognition_cls(on_stop))
        self._set_mock_api_key()

        with self.assertRaises(RuntimeError) as ctx:
            _recognize_wav_sentences(wav)

        message = str(ctx.exception)
        self.assertIn("dashscope_asr_error", message)
        self.assertIn(
            "SdkCrashErrorResult", message, "真实错误文本（兜底类型名）必须进失败原因，不能被吞"
        )


if __name__ == "__main__":
    unittest.main()
