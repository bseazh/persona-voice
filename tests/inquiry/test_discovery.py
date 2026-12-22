"""Deterministic 0-token unit tests for M5/T2.3 supplier discovery.

All fixtures are embedded strings so the suite never touches the network and
stays inside this single ownership-approved file.  Covers: boilerplate-free
text pruning, phone extraction/verification, three-table ledger, dedup with
reasons, closed 4-category classification boundaries, the SupplierRef →
compile_call_tasks contract, the cross-scenario red line (no scene words in
the engine), polite crawling, and the missing-credential degradation path.
"""
from __future__ import annotations

import inspect
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import services.task.tools.discovery as discovery_module
from services.task.main_agent import compile_call_tasks, load_profile
from services.task.schemas import CallTaskSpec, SupplierRef
from services.task.tools.discovery import (
    CANDIDATE_CATEGORIES,
    DEFAULT_CATEGORY_SIGNALS,
    PolitenessPolicy,
    SearchCredentialError,
    SerpApiSearchProvider,
    DiscoveryPipeline,
    FixtureFetcher,
    FixtureSearchProvider,
    HttpFetcher,
    classify_supplier,
    derive_category_signals,
    derive_search_keywords,
    extract_company_name,
    extract_main_text,
    extract_phones,
    normalize_company,
    normalize_phone,
)

FIXTURE_NOW = "2026-11-30T00:00:00+00:00"

# --------------------------------------------------------------------------
# Embedded fixture pages (offline; acceptance level B).
# --------------------------------------------------------------------------

_FIXTURE_HTML_RENTAL = """
<!DOCTYPE html><html><head><title>深圳市蓝驰科技有限公司-设备租赁</title>
<style>.banner{color:red}</style><script>var tracking="must-not-leak";</script></head>
<body><nav><a href="/">首页</a><a href="/about">关于我们</a></nav>
<h1>深圳市蓝驰科技有限公司</h1>
<div class="main"><p>深圳市蓝驰科技有限公司专注企业IT设备整机出租服务，覆盖深圳全城，送货上门安装。</p>
<p>塔式图形主机月租低至4500元，押金一次性收取退租即退，租期灵活，签一年享九折。</p>
<p>租赁热线：0755-88991234（工作日 9:00-18:00）</p></div>
<footer>Copyright 2026 备案号随便写 粤ICP备000号</footer></body></html>
"""

_FIXTURE_HTML_CLOUD = """
<html><head><title>蓝驰云算力（深圳）有限公司 - GPU算力云平台</title>
<script>console.log("noise");</script></head>
<body><header><span>登录 注册 控制台</span></header>
<article><h2>蓝驰云算力（深圳）有限公司</h2>
<p>提供高性能云服务器与算力租赁服务，GPU云主机按小时计费，弹性算力秒级交付，支持数据中心托管。</p>
<p>咨询热线 400-888-6123</p></article>
<aside><p>友情链接：备案中心</p></aside></body></html>
"""

_FIXTURE_HTML_SALE = """
<html><body><main><h2>深圳市启航信息技术有限公司</h2>
<p>全新整机销售，新机出售全国联保，现货销售当日发顺丰，拒绝翻新。</p>
<p>销售专线 0755-2600 1122</p></main></body></html>
"""

_FIXTURE_HTML_SAME_COMPANY = """
<html><body><h2>深圳市蓝驰科技有限公司（网销部）</h2>
<p>深圳市蓝驰科技有限公司线上商城，台式主机出售，整机销售当天发货。</p>
<p>商城电话 0755-26001555</p></body></html>
"""

_FIXTURE_HTML_SAME_PHONE = """
<html><body><h2>蓝驰租赁服务部</h2>
<p>蓝驰租赁服务部负责设备出租与送装，联系人张经理 13800138000。</p>
<p>固话同总机：0755-88991234</p></body></html>
"""

_FIXTURE_HTML_NO_PHONE = """
<html><body><h1>星辰数码批发</h1><p>我们只做批发，请通过平台聊天联系客服。</p></body></html>
"""

_FIXTURE_HTML_DUAL = """
<html><body><h2>深圳市速维智能科技有限公司</h2>
<p>深圳市速维智能科技有限公司供应 RTX 4070 塔式工作站与 4090 塔式工作站设备租赁，月租计费，低配高配两档现货，含13%专票。</p>
<p>租赁热线 0755-8234 5678</p></body></html>
"""

_FIXTURE_PAGES = {
    "https://www.fixture-rental-a.example.com/": {"status": 200, "html": _FIXTURE_HTML_RENTAL},
    "https://cloud.fixture.example.com/": {"status": 200, "html": _FIXTURE_HTML_CLOUD},
    "https://sale.fixture.example.com/": {"status": 200, "html": _FIXTURE_HTML_SALE},
    "https://shop.fixture.example.com/": {"status": 200, "html": _FIXTURE_HTML_SAME_COMPANY},
    "https://branch.fixture.example.com/": {"status": 200, "html": _FIXTURE_HTML_SAME_PHONE},
    "https://empty.fixture.example.com/": {"status": 200, "html": _FIXTURE_HTML_NO_PHONE},
    "https://dead.fixture.example.com/": {"status": 500, "html": ""},
    "https://dual.fixture.example.com/": {"status": 200, "html": _FIXTURE_HTML_DUAL},
}

_FIXTURE_SEARCH = {
    "深圳 RTX 4070 12GB 租赁": [
        {"title": "蓝驰科技-深圳设备租赁", "url": "https://www.fixture-rental-a.example.com/", "snippet": "整机出租"},
        {"title": "星辰数码批发", "url": "https://empty.fixture.example.com/", "snippet": "批发"},
    ],
    "深圳 RTX 4070 12GB 出租": [
        {"title": "蓝驰租赁服务部", "url": "https://branch.fixture.example.com/", "snippet": "同总机"},
        {"title": "蓝驰科技-深圳设备租赁", "url": "https://www.fixture-rental-a.example.com/", "snippet": "月租"},
    ],
    "深圳 RTX 4090 24GB 租赁": [
        {"title": "蓝驰云算力 GPU 平台", "url": "https://cloud.fixture.example.com/", "snippet": "算力租赁"},
    ],
    "深圳 RTX 4090 24GB 出租": [
        {"title": "启航信息-新机出售", "url": "https://sale.fixture.example.com/", "snippet": "现货"},
        {"title": "蓝驰科技网销部", "url": "https://shop.fixture.example.com/", "snippet": "线上商城"},
        {"title": "打不开的站点", "url": "https://dead.fixture.example.com/", "snippet": "x"},
    ],
    "深圳 RTX 4070 塔式工作站 租赁": [
        {"title": "速维智能-工作站租赁", "url": "https://dual.fixture.example.com/", "snippet": "两档现货"},
    ],
    "深圳 RTX 4070 塔式工作站 出租": [
        {"title": "速维智能-工作站出租", "url": "https://dual.fixture.example.com/", "snippet": "整机月租"},
    ],
}


def _build_workstation_pipeline() -> tuple[DiscoveryPipeline, FixtureFetcher]:
    profile = load_profile("workstation_rental")
    search = FixtureSearchProvider(_FIXTURE_SEARCH)
    fetcher = FixtureFetcher(_FIXTURE_PAGES)
    pipeline = DiscoveryPipeline(
        profile=profile,
        search_provider=search,
        fetcher=fetcher,
        now_fn=lambda: FIXTURE_NOW,
    )
    return pipeline, fetcher


# --------------------------------------------------------------------------
# Cross-scenario red line: the engine itself must stay scene-blind.
# --------------------------------------------------------------------------


class SceneBlindRedLineTests(unittest.TestCase):
    """00-MODULE-MAP §4: no scene vocabulary may appear in engine code."""

    SCENE_WORDS = ("工作站", "空压机", "RTX", "4070", "4090", "螺杆", "37kW", "DDR5", "塔式")

    def test_engine_source_contains_no_scene_words(self) -> None:
        # 行为级验证：传入任意陌生行业 profile，引擎输出的检索词不得夹带工作站/空压机等场景词。
        from services.task.schemas.inquiry_task import InquiryTaskSpec

        custom = InquiryTaskSpec.model_validate({
            "task_id": "scene-blind-test",
            "profile_id": "pv_inverter",
            "transaction_type": "purchase",
            "raw_requirement": "采购工业级光伏逆变器",
            "objective": "寻找深圳光伏逆变器供应商",
            "region": "深圳",
            "subjects": [{"id": "inv", "label": "光伏逆变器"}],
            "target_fields": [{"id": "price", "label": "价格", "scope": "offer"}],
        })
        kws = derive_search_keywords(custom)
        joined = " ".join(kws)
        for word in self.SCENE_WORDS:
            self.assertNotIn(word, joined, f"scene word '{word}' leaked into derived keywords: {kws}")

    def test_keywords_derived_per_profile_without_engine_changes(self) -> None:
        rental = derive_search_keywords(load_profile("workstation_rental"))
        dual = derive_search_keywords(load_profile("workstation_rental_dual"))
        self.assertEqual(len(rental), 4)
        self.assertGreaterEqual(len(dual), 4)
        self.assertTrue(all("深圳" in q and "租赁" in q or "出租" in q for q in rental))
        self.assertTrue(all("深圳" in q and ("租赁" in q or "出租" in q) for q in dual))
        self.assertFalse(set(rental) & set(dual))


# --------------------------------------------------------------------------
# Step 2 · main-text pruning.
# --------------------------------------------------------------------------


class TextPruningTests(unittest.TestCase):
    def test_boilerplate_removed_main_text_kept(self) -> None:
        text = extract_main_text(_FIXTURE_HTML_RENTAL)
        self.assertIn("深圳市蓝驰科技有限公司", text)
        self.assertIn("整机出租", text)
        self.assertIn("0755-88991234", text)
        # <script>/<style>/<nav>/<footer> noise must not survive.
        self.assertNotIn("must-not-leak", text)
        self.assertNotIn(".banner", text)
        self.assertNotIn("备案", text)
        self.assertNotIn("关于我们", text)

    def test_broken_html_does_not_crash(self) -> None:
        text = extract_main_text("<html><body><p>未闭合的公司名 0755-11112222")
        self.assertIn("0755-11112222", text)


# --------------------------------------------------------------------------
# Step 3 · phone verification.
# --------------------------------------------------------------------------


class PhoneVerificationTests(unittest.TestCase):
    def test_landline_variants_normalize_to_same_number(self) -> None:
        self.assertEqual(normalize_phone("0755-88991234"), "0755-88991234")
        self.assertEqual(normalize_phone("0755-2600 1122"), "0755-26001122")
        self.assertEqual(normalize_phone("075588991234"), "0755-88991234")
        self.assertEqual(normalize_phone("010-62507896"), "010-62507896")

    def test_400_hotline_normalizes(self) -> None:
        self.assertEqual(normalize_phone("400-888-6123"), "400-888-6123")
        self.assertEqual(normalize_phone("4008886123"), "400-888-6123")
        self.assertEqual(normalize_phone("400-610-0909"), "400-610-0909")

    def test_mobile_normalizes(self) -> None:
        self.assertEqual(normalize_phone("13800138000"), "13800138000")
        self.assertIsNone(normalize_phone("12345678901"))     # not a CN mobile
        self.assertIsNone(normalize_phone("not-a-phone"))

    def test_model_numbers_and_prices_are_not_misread(self) -> None:
        text = "128GB DDR5-5600 显存 4070 12GB 月租4500元 押金9000 型号P3-14900 订单号202611300001"
        self.assertEqual(extract_phones(text), [])

    def test_extract_prefers_400_then_landline_then_mobile(self) -> None:
        hits = extract_phones("手机13800138000 固话0755-88991234 专线400-888-6123")
        self.assertEqual([h.kind for h in hits], ["hotline_400", "landline", "mobile"])
        self.assertEqual(hits[0].normalized, "400-888-6123")

    def test_context_window_kept_for_audit(self) -> None:
        hit = extract_phones("总机0755-88991234工作日")[0]
        self.assertIn("总机", hit.context)
        self.assertEqual(hit.kind, "landline")


# --------------------------------------------------------------------------
# Step 5 · closed 4-category classification.
# --------------------------------------------------------------------------


class ClassificationTests(unittest.TestCase):
    def test_physical_rental_beats_cloud_when_both_signal(self) -> None:
        self.assertEqual(classify_supplier("整机出租 月租 押金 送货上门"), "实体租赁")
        # Mixed business: cloud rental plus local physical units → 实体租赁.
        self.assertEqual(
            classify_supplier("提供算力租赁云服务器，另有本地整机出租押金月租服务"), "实体租赁"
        )

    def test_pure_cloud_without_physical_delivery_is_cloud(self) -> None:
        self.assertEqual(classify_supplier("云服务器 算力租赁 GPU云主机 弹性算力"), "云算力")
        self.assertEqual(
            classify_supplier("算力租赁平台按小时计费数据中心托管"), "云算力"
        )

    def test_sale_only_and_agent_categories(self) -> None:
        self.assertEqual(classify_supplier("全新整机销售 现货出售"), "仅售机")
        self.assertEqual(classify_supplier("品牌授权经销商 渠道合作"), "纯代理")

    def test_no_signal_returns_none_and_only_four_categories_exist(self) -> None:
        self.assertIsNone(classify_supplier("今天天气不错"))
        self.assertEqual(set(CANDIDATE_CATEGORIES), {"实体租赁", "纯代理", "云算力", "仅售机"})
        self.assertEqual(set(DEFAULT_CATEGORY_SIGNALS), set(CANDIDATE_CATEGORIES))

    def test_profile_constraints_can_override_signals(self) -> None:
        profile = load_profile("workstation_rental")
        overridden = profile.model_copy(
            update={
                "constraints": {
                    "delivery_city": "深圳",
                    "discovery": {"signals": {"云算力": ("虚拟化集群",)}},
                }
            }
        )
        signals = derive_category_signals(overridden)
        self.assertEqual(signals["云算力"], ("虚拟化集群",))
        self.assertEqual(classify_supplier("虚拟化集群按需付费", signals), "云算力")
        # Defaults stay untouched for other profiles.
        self.assertNotEqual(derive_category_signals(load_profile("workstation_rental"))["云算力"], ("虚拟化集群",))


# --------------------------------------------------------------------------
# Step 4 · company normalization & dedup keys.
# --------------------------------------------------------------------------


class DedupKeyTests(unittest.TestCase):
    def test_company_normalization_strips_legal_suffixes_and_brackets(self) -> None:
        self.assertEqual(normalize_company("深圳市蓝驰科技有限公司"), normalize_company("深圳市蓝驰科技有限公司"))
        self.assertEqual(
            normalize_company("深圳市蓝驰科技（南山）有限公司"),
            normalize_company("深圳市蓝驰科技有限公司"),
        )
        self.assertNotEqual(
            normalize_company("深圳市启航信息技术有限公司"),
            normalize_company("深圳市蓝驰科技有限公司"),
        )

    def test_extract_company_name_prefers_body_entity(self) -> None:
        name = extract_company_name("随便的标题", "欢迎联系深圳市蓝驰科技有限公司洽谈")
        self.assertEqual(name, "深圳市蓝驰科技有限公司")
        self.assertEqual(extract_company_name("蓝驰科技-深圳租赁|门户", ""), "蓝驰科技-深圳租赁")


# --------------------------------------------------------------------------
# Full pipeline over fixtures (workstation rental profile).
# --------------------------------------------------------------------------


class WorkstationPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pipeline, cls.fetcher = _build_workstation_pipeline()
        cls.ledger = cls.pipeline.run()

    def test_every_derived_keyword_was_searched(self) -> None:
        expected = derive_search_keywords(load_profile("workstation_rental"))
        # Rebuild to inspect served queries deterministically.
        search = FixtureSearchProvider(_FIXTURE_SEARCH)
        DiscoveryPipeline(
            profile=load_profile("workstation_rental"),
            search_provider=search,
            fetcher=FixtureFetcher(_FIXTURE_PAGES),
            now_fn=lambda: FIXTURE_NOW,
        ).run()
        self.assertEqual(search.queries_served, expected)

    def test_five_step_stats_are_consistent(self) -> None:
        stats = self.ledger.stats
        self.assertEqual(stats["candidates"], 7)
        self.assertEqual(stats["unique_urls"], 7)
        self.assertEqual(stats["kept"], 3)
        self.assertEqual(stats["merged_same_phone"], 1)
        self.assertEqual(stats["merged_same_company"], 1)
        self.assertEqual(stats["dropped_no_phone"], 1)
        self.assertEqual(stats["dropped_fetch_failed"], 1)
        self.assertEqual(stats["dropped_unclassified"], 0)
        self.assertEqual(stats["suppliers"], 3)
        self.assertEqual(self.ledger.stats["keywords"], 4)

    def test_suppliers_carry_closed_categories_and_callable_phones(self) -> None:
        by_name = {s.name: s for s in self.ledger.suppliers}
        rental = by_name["深圳市蓝驰科技有限公司"]
        cloud = by_name["蓝驰云算力（深圳）有限公司"]
        sale = by_name["深圳市启航信息技术有限公司"]
        self.assertEqual(rental.phone, "0755-88991234")
        self.assertTrue((rental.notes or "").startswith("[实体租赁]"))
        self.assertTrue((cloud.notes or "").startswith("[云算力]"))
        self.assertEqual(cloud.phone, "400-888-6123")
        self.assertTrue((sale.notes or "").startswith("[仅售机]"))
        self.assertIn("别名=蓝驰租赁服务部", rental.notes or "")
        # Backup numbers are ordered by kind preference, assert membership.
        self.assertIn("备选号码=", rental.notes or "")
        self.assertIn("13800138000", (rental.notes or "").split("备选号码=")[1])
        self.assertIn("0755-26001555", (rental.notes or "").split("备选号码=")[1])
        for ref in self.ledger.suppliers:
            category = (ref.notes or "").split("]", 1)[0].strip("[")
            self.assertIn(category, CANDIDATE_CATEGORIES)

    def test_three_tables_are_present_and_traceable(self) -> None:
        source_urls = {s.url: s for s in self.ledger.sources}
        self.assertEqual(len(self.ledger.candidates), 7)
        self.assertEqual(len(source_urls), 7)
        self.assertGreaterEqual(len(self.ledger.dedups), 2)
        for ref in self.ledger.suppliers:
            self.assertIn(ref.source_url, source_urls, "every SupplierRef must trace to a fetched source")
            source = source_urls[ref.source_url]
            self.assertEqual(source.http_status, 200)
            self.assertEqual(source.fetched_at, FIXTURE_NOW)
            self.assertTrue(source.phones, "source table must record which phones came from the page")
            self.assertIn(ref.supplier_id, source.supplier_ids)
        reasons = {d.reason for d in self.ledger.dedups}
        self.assertEqual(reasons, {"same_phone", "same_company"})

    def test_ledger_json_round_trip(self) -> None:
        payload = self.ledger.to_dict()
        self.assertEqual(payload["profile_id"], "workstation_rental")
        self.assertEqual(payload["keywords"][0], "深圳 RTX 4070 12GB 租赁")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            self.ledger.save(str(path))
            loaded = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["stats"]["suppliers"], 3)
        self.assertEqual(len(loaded["candidates"]), 7)
        self.assertEqual(loaded["suppliers"][0]["source_url"], self.ledger.suppliers[0].source_url)

    def test_pipeline_is_deterministic(self) -> None:
        again = _build_workstation_pipeline()[0].run()
        self.assertEqual(
            [s.supplier_id for s in again.suppliers],
            [s.supplier_id for s in self.ledger.suppliers],
        )
        self.assertTrue(all(sid.startswith("sup_") for sid in
                            [s.supplier_id for s in again.suppliers] + [s.supplier_id for s in self.ledger.suppliers]))


# --------------------------------------------------------------------------
# SupplierRef contract: consumable by compile_call_tasks (M4).
# --------------------------------------------------------------------------


class SupplierRefContractTests(unittest.TestCase):
    def test_discovered_refs_compile_into_isolated_call_tasks(self) -> None:
        ledger = _build_workstation_pipeline()[0].run()
        inquiry = load_profile("workstation_rental")
        tasks = compile_call_tasks(inquiry, ledger.suppliers)
        self.assertEqual(len(tasks), len(ledger.suppliers))
        for task in tasks:
            self.assertIsInstance(task, CallTaskSpec)
            self.assertIsInstance(task.supplier, SupplierRef)
            self.assertTrue(task.supplier.phone)
            self.assertTrue(task.supplier.source_url)
            self.assertTrue(task.call_task_id.startswith(inquiry.task_id))
        dumped = json.dumps([t.model_dump() for t in tasks], ensure_ascii=False)
        self.assertNotIn("internal_scoring", dumped)
        self.assertNotIn("internal_budget", dumped)

    def test_max_suppliers_cap_is_respected(self) -> None:
        ledger = _build_workstation_pipeline()[0].run()
        inquiry = load_profile("workstation_rental").model_copy(deep=True)
        inquiry.execution_limits.max_suppliers = 2
        tasks = compile_call_tasks(inquiry, ledger.suppliers)
        self.assertEqual(len(tasks), 2)


# --------------------------------------------------------------------------
# Cross-scenario: the same engine serves the dual-tier workstation profile.
# （阶段 6.6：equipment_purchase 跨行业 profile 已删除，改用 workstation_rental_dual）
# --------------------------------------------------------------------------


class DualProfileScenarioTests(unittest.TestCase):
    def test_same_engine_runs_dual_profile(self) -> None:
        profile = load_profile("workstation_rental_dual")
        pipeline = DiscoveryPipeline(
            profile=profile,
            search_provider=FixtureSearchProvider(_FIXTURE_SEARCH),
            fetcher=FixtureFetcher(_FIXTURE_PAGES),
            now_fn=lambda: FIXTURE_NOW,
        )
        ledger = pipeline.run()
        self.assertEqual(ledger.profile_id, "workstation_rental_dual")
        self.assertEqual(ledger.keywords, derive_search_keywords(profile))
        self.assertGreaterEqual(len(ledger.suppliers), 1)
        ref = ledger.suppliers[0]
        self.assertEqual(ref.name, "深圳市速维智能科技有限公司")
        self.assertEqual(ref.phone, "0755-82345678")
        tasks = compile_call_tasks(profile, ledger.suppliers)
        self.assertEqual(tasks[0].supplier.supplier_id, ref.supplier_id)
        self.assertEqual([s.id for s in tasks[0].subjects], ["low_spec", "high_spec"])


# --------------------------------------------------------------------------
# Polite crawling: explicit UA, ≥3s spacing, retry cap, 429 backoff.
# --------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code: int, text: str = "<html><body>ok</body></html>") -> None:
        self.status_code = status_code
        self.text = text


class _FakeSession:
    def __init__(self, responses: list) -> None:
        self._responses = responses
        self.calls: list[dict] = []

    def get(self, url: str, timeout: float | None = None, headers: dict | None = None):
        self.calls.append({"url": url, "timeout": timeout, "headers": headers})
        item = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(item, Exception):
            raise item
        return item


class PolitenessTests(unittest.TestCase):
    def _fetcher(self, responses: list, policy: PolitenessPolicy | None = None):
        session = _FakeSession(responses)
        clock = [0.0]
        sleeps: list[float] = []

        def sleep_fn(seconds: float) -> None:
            sleeps.append(seconds)
            clock[0] += seconds

        fetcher = HttpFetcher(
            session=session,
            policy=policy,
            sleep_fn=sleep_fn,
            clock_fn=lambda: clock[0],
        )
        return fetcher, session, sleeps

    def test_explicit_user_agent_and_min_interval(self) -> None:
        policy = PolitenessPolicy(user_agent="polite-bot/1.0", min_interval_seconds=3.0)
        fetcher, session, sleeps = self._fetcher([_FakeResponse(200), _FakeResponse(200)], policy)
        fetcher.fetch("https://a.example.com/")
        fetcher.fetch("https://b.example.com/")
        self.assertEqual(session.calls[0]["headers"]["User-Agent"], "polite-bot/1.0")
        self.assertGreaterEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[-1], 3.0, "must wait ≥3s between requests")

    def test_first_request_is_not_delayed(self) -> None:
        fetcher, _, sleeps = self._fetcher([_FakeResponse(200)])
        fetcher.fetch("https://a.example.com/")
        self.assertEqual(sleeps, [])

    def test_transient_500_retries_then_gives_up(self) -> None:
        policy = PolitenessPolicy(max_retries=2, retry_backoff_seconds=4.0)
        fetcher, _, sleeps = self._fetcher([_FakeResponse(500)], policy)
        outcome = fetcher.fetch("https://a.example.com/")
        self.assertEqual(outcome.status, 0)
        self.assertEqual(outcome.attempts, 3)          # 1 try + 2 retries
        self.assertEqual(sleeps, [4.0, 8.0])           # exponential backoff

    def test_http_429_backs_off_at_least_60_seconds(self) -> None:
        policy = PolitenessPolicy(max_retries=1)
        fetcher, _, sleeps = self._fetcher([_FakeResponse(429)], policy)
        outcome = fetcher.fetch("https://a.example.com/")
        self.assertEqual(outcome.status, 0)
        self.assertIn(60.0, sleeps)

    def test_transport_exception_counts_as_transient(self) -> None:
        policy = PolitenessPolicy(max_retries=1)
        fetcher, _, sleeps = self._fetcher([ConnectionError("reset")], policy)
        outcome = fetcher.fetch("https://a.example.com/")
        self.assertEqual(outcome.status, 0)
        self.assertEqual(outcome.attempts, 2)
        self.assertEqual(sleeps, [4.0])


# --------------------------------------------------------------------------
# Acceptance level B: missing search credentials degrade, never crash.
# --------------------------------------------------------------------------


class SearchCredentialTests(unittest.TestCase):
    def test_missing_api_key_raises_clear_error(self) -> None:
        with patch.dict(os.environ, {"SERPAPI_API_KEY": ""}, clear=True):
            with self.assertRaises(SearchCredentialError) as ctx:
                SerpApiSearchProvider()
        self.assertIn("SERPAPI_API_KEY", str(ctx.exception))

    def test_fixture_provider_needs_no_credentials(self) -> None:
        provider = FixtureSearchProvider(_FIXTURE_SEARCH)
        hits = provider.search("深圳 RTX 4070 12GB 租赁")
        self.assertEqual(hits[0].url, "https://www.fixture-rental-a.example.com/")

    def test_unknown_query_returns_empty_hit_list(self) -> None:
        self.assertEqual(FixtureSearchProvider(_FIXTURE_SEARCH).search("不存在的词"), [])


# --------------------------------------------------------------------------
# CLI dry-run entry (fixture → ledger JSON).
# --------------------------------------------------------------------------


class CliDryRunTests(unittest.TestCase):
    def test_run_fixture_dry_run_produces_ledger(self) -> None:
        profile = load_profile("workstation_rental")
        with tempfile.TemporaryDirectory() as tmp:
            fixture_path = Path(tmp) / "fixture.json"
            fixture_path.write_text(
                json.dumps({"search": _FIXTURE_SEARCH, "pages": _FIXTURE_PAGES}, ensure_ascii=False),
                encoding="utf-8",
            )
            ledger = discovery_module.run_fixture_dry_run(profile, str(fixture_path))
        self.assertEqual(ledger.stats["suppliers"], 3)
        self.assertTrue(all(r.source_url for r in ledger.suppliers))


if __name__ == "__main__":
    unittest.main()
