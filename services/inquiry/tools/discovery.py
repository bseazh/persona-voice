"""M5 · Supplier discovery pipeline (T2.3).

Five deterministic steps, each auditable via the JSON ledger:

    1. Search    — profile-derived keywords hit a pluggable SearchProvider.
    2. Extract   — polite fetching + boilerplate-free main-text extraction.
    3. Verify    — keep only candidates whose page yields a callable phone
                   (400 hotline / landline / mobile) with its source page.
    4. Dedup     — merge by normalized phone or normalized company name,
                   recording the merge reason in the dedup table.
    5. Classify  — tag exactly one of the four closed categories:
                   实体租赁 / 纯代理 / 云算力 / 仅售机.

Output is ``DiscoveryLedger``: the three audit tables (candidates / sources /
dedups) plus ``list[SupplierRef]`` ready for ``compile_call_tasks()``; every
ref traces back to a fetched source URL.

Cross-scenario red line (00-MODULE-MAP §4): nothing in this engine may test
for scene-specific words such as a hardware model or device class.  All
scene vocabulary (city, subject, transaction verbs, category signal words)
is derived from the ``InquiryTaskSpec`` profile or its ``constraints``
discovery block, so the same pipeline serves rental and purchase profiles
with zero engine changes.

Live search (acceptance level A) needs ``SERPAPI_API_KEY``; without it the
pipeline still delivers on fixtures (acceptance level B).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Callable, Iterable, Protocol

from services.inquiry.schemas import InquiryTaskSpec, SupplierRef

# --------------------------------------------------------------------------
# Closed category contract (task card: exactly these four, nothing else).
# --------------------------------------------------------------------------

CANDIDATE_CATEGORIES: tuple[str, ...] = ("实体租赁", "纯代理", "云算力", "仅售机")

# Priority order = list order: a page that both rents physical units and
# sells GPU cloud capacity is an 实体租赁 lead, because physical rental is
# what the inquiry can actually use.
DEFAULT_CATEGORY_SIGNALS: dict[str, tuple[str, ...]] = {
    "实体租赁": (
        "设备租赁", "设备出租", "整机出租", "实体租赁", "租赁服务",
        "月租", "租金", "租期", "押金", "出租", "送货上门", "送装",
        "上门维修", "备用机",
    ),
    "云算力": (
        "云服务器", "云算力", "算力租赁", "云主机", "算力云", "GPU云",
        "弹性算力", "数据中心", "IDC机房",
    ),
    "仅售机": (
        "整机销售", "新机出售", "现货销售", "直销", "出售", "销售", "售卖",
    ),
    "纯代理": (
        "代理", "经销商", "授权经销", "渠道合作", "代购", "中间商",
    ),
}

# Strong evidence that the vendor physically handles units.  Decided BEFORE
# the cloud table: pages saying "算力租赁服务" also contain the loose word
# "租赁服务", and a pure cloud farm must not pass as a physical-rental lead.
# Loose rental words (出租/月租/租金/租赁服务…) stay in the 实体租赁 table as
# a last-resort fallback for pages that never name a physical operation.
PHYSICAL_DELIVERY_SIGNALS: tuple[str, ...] = (
    "设备租赁", "设备出租", "整机出租", "实体租赁", "押金", "送货上门",
    "送装", "上门维修", "备用机", "租期",
)

# Query verbs keyed by TransactionType — generic commerce vocabulary only.
_TRANSACTION_QUERY_VERBS: dict[str, tuple[str, ...]] = {
    "rental": ("租赁", "出租"),
    "purchase": ("采购", "供应"),
    "service": ("服务", "外包"),
    "custom_manufacturing": ("定制", "加工"),
}

_DISCOVERY_CONSTRAINT_KEY = "discovery"


# --------------------------------------------------------------------------
# Step 1 · Keyword derivation (profile-driven; the engine stays scene-blind).
# --------------------------------------------------------------------------


def _subject_core_label(label: str) -> str:
    """Pick the most informative segment of a subject label.

    ``低配 · Model X 12GB`` → ``Model X 12GB``; a label without a tier
    prefix (``5kW 变频机组``) stays intact.  The rule counts alphanumeric
    characters, so it never needs to know which hardware family it faces.
    """
    segments = [seg.strip() for seg in re.split(r"[·—–|]", label) if seg.strip()]
    if not segments:
        return label.strip()
    return max(segments, key=lambda seg: (len(re.findall(r"[A-Za-z0-9]", seg)), len(seg)))


def derive_search_keywords(profile: InquiryTaskSpec) -> list[str]:
    """Derive one query group per profile; no scene words inside the engine.

    Sources: ``constraints.delivery_city`` + transaction-type verbs +
    subject labels, optionally extended by
    ``constraints.discovery.extra_queries`` (profile owners may add scene
    vocabulary there without touching this module).
    """
    city = str(profile.constraints.get("delivery_city", "") or "").strip()
    verbs = _TRANSACTION_QUERY_VERBS.get(profile.transaction_type.value, ("询价",))
    queries: list[str] = []
    for subject in profile.subjects:
        token = _subject_core_label(subject.label)
        for verb in verbs:
            parts = [p for p in (city, token, verb) if p]
            queries.append(" ".join(parts))
    extra = profile.constraints.get(_DISCOVERY_CONSTRAINT_KEY)
    if isinstance(extra, dict):
        # M9-A: brand/platform keywords — one focused query per brand so agent /
        # platform rental pages (联想/浪潮/华三/易点云…) surface with real phones.
        # Scene vocabulary stays profile-owned via ``scene_word``; engine stays blind.
        brands = [str(b).strip() for b in extra.get("brand_keywords", ()) if str(b).strip()]
        scene = str(extra.get("scene_word", "") or "").strip()
        for brand in brands:
            for verb in verbs:
                parts = [p for p in (city, scene, brand, verb) if p]
                queries.append(" ".join(parts))
        queries.extend(str(q) for q in extra.get("extra_queries", ()) if str(q).strip())
    seen: set[str] = set()
    ordered: list[str] = []
    for query in queries:
        if query not in seen:
            seen.add(query)
            ordered.append(query)
    return ordered


def derive_category_signals(profile: InquiryTaskSpec) -> dict[str, tuple[str, ...]]:
    """Default signal words, overridable via ``constraints.discovery.signals``."""
    extra = profile.constraints.get(_DISCOVERY_CONSTRAINT_KEY)
    signals = {k: tuple(v) for k, v in DEFAULT_CATEGORY_SIGNALS.items()}
    if isinstance(extra, dict) and isinstance(extra.get("signals"), dict):
        for category, words in extra["signals"].items():
            if category in CANDIDATE_CATEGORIES and isinstance(words, (list, tuple)):
                signals[category] = tuple(words)
    return signals


# --------------------------------------------------------------------------
# Step 3 helpers · phone verification.
# --------------------------------------------------------------------------

_PHONE_KIND_400 = "hotline_400"
_PHONE_KIND_LANDLINE = "landline"
_PHONE_KIND_MOBILE = "mobile"

# Preference when several numbers live on one page: hotline > landline >
# mobile — a company switchboard is the safer first dial for B2B inquiry.
_KIND_PREFERENCE = (_PHONE_KIND_400, _PHONE_KIND_LANDLINE, _PHONE_KIND_MOBILE)

_RE_400 = re.compile(r"(?<!\d)400[-\s]?(\d{3,4})[-\s]?(\d{4})(?!\d)")
_RE_LANDLINE = re.compile(r"(?<!\d)(0\d{2,3})[-\s]?(\d{7,8})(?!\d)")
# Segmented landline style: 0755-2600 1122 / 0769-8234-5678 (needs separators
# so it does not collide with the contiguous pattern above).
_RE_LANDLINE_SPLIT = re.compile(r"(?<!\d)(0\d{2,3})[-\s](\d{3,4})[-\s](\d{3,4})(?!\d)")
_RE_MOBILE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")

_LANDLINE_PATTERNS = (_RE_LANDLINE, _RE_LANDLINE_SPLIT)


@dataclass
class PhoneHit:
    raw: str
    normalized: str
    kind: str
    context: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


# Direct-dial cities whose area code is 0XX (3 digits); everything else is 0XXX.
_THREE_DIGIT_AREA_CODES = frozenset(
    {"010", "020", "021", "022", "023", "024", "025", "026", "027", "028", "029"}
)


def normalize_phone(raw: str) -> str | None:
    """Human-readable canonical form; ``None`` when the raw text is not one
    of the three callable kinds."""
    kind = _phone_kind(raw)
    digits = re.sub(r"\D", "", raw)
    if kind == _PHONE_KIND_400:
        body = digits[3:]                      # 400 hotline body is 7 digits
        return f"400-{body[:3]}-{body[3:]}"    # canonical display: 400-XXX-XXXX
    if kind == _PHONE_KIND_MOBILE:
        return digits
    if kind == _PHONE_KIND_LANDLINE:
        area = digits[:3] if digits[:3] in _THREE_DIGIT_AREA_CODES else digits[:4]
        return f"{area}-{digits[len(area):]}"
    return None


def _phone_kind(raw: str) -> str | None:
    if _RE_400.search(raw):
        return _PHONE_KIND_400
    if any(pattern.search(raw) for pattern in _LANDLINE_PATTERNS):
        return _PHONE_KIND_LANDLINE
    if _RE_MOBILE.search(raw):
        return _PHONE_KIND_MOBILE
    return None


def extract_phones(text: str, context_radius: int = 24) -> list[PhoneHit]:
    """Pull callable numbers out of free text with a small context window.

    Long model/price digit runs are ignored by construction (boundary guards
    ``(?<!\\d)`` / ``(?!\\d)`` and strict shape rules per kind).
    """
    hits: list[PhoneHit] = []
    seen_keys: set[str] = set()
    for pattern, kind in (
        (_RE_400, _PHONE_KIND_400),
        (_RE_LANDLINE, _PHONE_KIND_LANDLINE),
        (_RE_LANDLINE_SPLIT, _PHONE_KIND_LANDLINE),
        (_RE_MOBILE, _PHONE_KIND_MOBILE),
    ):
        for match in pattern.finditer(text):
            raw = match.group(0).strip()
            normalized = normalize_phone(raw)
            if normalized is None:
                continue
            key = re.sub(r"\D", "", normalized)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            start, end = max(0, match.start() - context_radius), min(len(text), match.end() + context_radius)
            context = re.sub(r"\s+", " ", text[start:end]).strip()
            hits.append(PhoneHit(raw=raw, normalized=normalized, kind=kind, context=context))
    hits.sort(key=lambda h: (_KIND_PREFERENCE.index(h.kind), h.raw))
    return hits


def _phone_key(phone: str) -> str:
    return re.sub(r"\D", "", phone)


# --------------------------------------------------------------------------
# Company name helpers (used for dedup and SupplierRef.name).
# --------------------------------------------------------------------------

_RE_COMPANY_NAME = re.compile(
    r"[一-龥A-Za-z0-9（）()]{4,40}?"
    r"(?:股份有限公司|有限责任公司|有限公司|集团公司|分公司|集团)"
)
_COMPANY_SUFFIXES = ("股份有限公司", "有限责任公司", "有限公司", "集团公司", "集团", "公司")

# Common lead-in phrases glued in front of the legal entity in prose
# ("欢迎联系XX有限公司"); stripped repeatedly so the entity itself remains.
_NAME_LEAD_PATTERN = re.compile(r"^(欢迎联系|联系人|联系|咨询|委托|供应商|企业名称|公司名称|主体|经销商)")

_FULLWIDTH_TABLE = str.maketrans({"（": "(", "）": ")", "　": " "})


def normalize_company(name: str) -> str:
    """Loose key for same-company merging: drop bracketed qualifiers and
    whitespace/punctuation, then legal suffixes, so alias spellings collide
    on purpose."""
    cleaned = name.translate(_FULLWIDTH_TABLE)
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"[()【】\[\]\s·・\-—_/]", "", cleaned)
    cleaned = re.sub(r"[一-龥]{0,4}分公司$", "", cleaned)
    changed = True
    while changed and cleaned:
        changed = False
        for suffix in _COMPANY_SUFFIXES:
            if cleaned.endswith(suffix):
                cleaned = cleaned[: -len(suffix)]
                changed = True
    return cleaned or name.strip()


def _strip_name_leads(name: str) -> str:
    previous = None
    while previous != name:
        previous = name
        name = _NAME_LEAD_PATTERN.sub("", name)
    return name


def extract_company_name(title: str, text: str) -> str | None:
    """Prefer a legal company entity found in the page body (lead-in phrases
    stripped), fall back to a cleaned page title."""
    for match in _RE_COMPANY_NAME.finditer(text):
        return _strip_name_leads(match.group(0))
    # Title fallback: only drop explicit site-name segments after "|"/"｜";
    # hyphens are kept because company names themselves may contain them.
    cleaned = re.split(r"[|｜]", title)[0].strip()
    return cleaned or None


# --------------------------------------------------------------------------
# Step 2 · Polite fetching + main-text extraction.
# --------------------------------------------------------------------------

BOILERPLATE_TAGS = frozenset(
    {"script", "style", "noscript", "template", "svg", "head", "nav",
     "footer", "aside", "form", "iframe", "button", "select", "option"}
)

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class _MainTextParser(HTMLParser):
    """Zero-dependency main-text extractor: drops boilerplate tags, keeps
    block-level text content, collapses whitespace."""

    _BLOCK_TAGS = frozenset(
        {"p", "div", "section", "article", "li", "tr", "h1", "h2", "h3",
         "h4", "h5", "h6", "br", "td", "th", "blockquote", "dt", "dd"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:  # type: ignore[override]
        if tag in BOILERPLATE_TAGS:
            self._skip_depth += 1
        elif tag in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:  # type: ignore[override]
        if tag in BOILERPLATE_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._chunks.append(data)

    def text(self) -> str:
        joined = "".join(self._chunks)
        lines = [re.sub(r"\s+", " ", line).strip() for line in joined.splitlines()]
        return "\n".join(line for line in lines if line)


def extract_main_text(html: str) -> str:
    parser = _MainTextParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed fixture HTML must not kill the pipeline
        pass
    return parser.text()


@dataclass
class FetchOutcome:
    url: str
    status: int          # 0 = exhausted retries / transport failure
    text: str            # raw body (HTML); empty on failure
    attempts: int
    error: str | None = None


class Fetcher(Protocol):
    def fetch(self, url: str) -> FetchOutcome: ...


@dataclass
class PolitenessPolicy:
    """Crawl-etiquette contract reported in the delivery document."""

    user_agent: str = "inquiry-agent-v2-discovery/0.1 (B2B inquiry research; polite crawler)"
    min_interval_seconds: float = 3.0        # ≥3s between any two requests
    timeout_seconds: float = 15.0
    max_retries: int = 2                     # retry cap on transient failures
    retry_backoff_seconds: float = 4.0       # exponential: 4s, 8s, ...
    rate_limit_backoff_seconds: float = 60.0 # 429 → wait ≥60s (M1 lesson)


class HttpFetcher:
    """Rate-limited fetcher with explicit UA, retry cap and backoff."""

    def __init__(
        self,
        session: Any | None = None,
        policy: PolitenessPolicy | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        if session is None:
            import requests

            session = requests.Session()
        self._session = session
        self.policy = policy or PolitenessPolicy()
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._last_request_at: float | None = None

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self.policy.min_interval_seconds - (self._clock() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _request(self, url: str):
        return self._session.get(
            url,
            timeout=self.policy.timeout_seconds,
            headers={"User-Agent": self.policy.user_agent},
        )

    def fetch(self, url: str) -> FetchOutcome:
        attempts = 0
        error: str | None = None
        total_tries = self.policy.max_retries + 1
        for attempt in range(1, total_tries + 1):
            attempts = attempt
            self._throttle()
            try:
                response = self._request(url)
                status = int(getattr(response, "status_code", 0))
                if status in RETRYABLE_STATUS:
                    error = f"http {status}"
                    if attempt < total_tries:
                        self._backoff(status, attempt)
                        continue
                    break
                body = getattr(response, "text", "") or ""
                return FetchOutcome(url=url, status=status, text=body, attempts=attempts)
            except Exception as exc:  # transport errors are transient too
                error = f"{type(exc).__name__}: {exc}"
                if attempt < total_tries:
                    self._backoff(None, attempt)
                    continue
                break
        return FetchOutcome(url=url, status=0, text="", attempts=attempts, error=error)

    def _backoff(self, status: int | None, attempts: int) -> None:
        if status == 429:
            # M1 lesson: a 429 means "back off hard", never hammer the host.
            self._sleep(self.policy.rate_limit_backoff_seconds)
        else:
            self._sleep(self.policy.retry_backoff_seconds * (2 ** (attempts - 1)))


class FixtureFetcher:
    """Serves pre-captured pages from ``{url: {"status": int, "html": str}}``."""

    def __init__(self, pages: dict[str, dict[str, Any]]) -> None:
        self._pages = pages
        self.fetched_urls: list[str] = []

    def fetch(self, url: str) -> FetchOutcome:
        self.fetched_urls.append(url)
        page = self._pages.get(url)
        if page is None:
            return FetchOutcome(url=url, status=0, text="", attempts=1, error="not in fixture set")
        return FetchOutcome(
            url=url,
            status=int(page.get("status", 200)),
            text=str(page.get("html", "")),
            attempts=1,
        )


# --------------------------------------------------------------------------
# Search providers.
# --------------------------------------------------------------------------


@dataclass
class SearchHit:
    query: str
    rank: int
    title: str
    url: str
    snippet: str = ""


class SearchProvider(Protocol):
    def search(self, query: str) -> list[SearchHit]: ...


class SearchCredentialError(RuntimeError):
    """Raised when live search is requested but credentials are missing."""


class BochaSearchProvider:
    """Acceptance level A (CN): real Chinese web search via Bocha AI (needs BOCHA_API_KEY)."""

    ENDPOINT = "https://api.bochaai.com/v1/web-search"

    def __init__(
        self,
        api_key: str | None = None,
        results_per_query: int = 8,
        timeout_seconds: float = 20.0,
        endpoint: str | None = None,
        request_fn: Callable[[str, bytes, dict[str, str], float], tuple[int, str]] | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("BOCHA_API_KEY", "")
        if not self.api_key:
            raise SearchCredentialError(
                "Live Bocha search requires BOCHA_API_KEY; "
                "use FixtureSearchProvider for dry-run (acceptance level B)."
            )
        self._results_per_query = results_per_query
        self._timeout = timeout_seconds
        self._endpoint = endpoint or os.environ.get("BOCHA_SEARCH_URL", self.ENDPOINT)
        self._request_fn = request_fn or self._default_post

    @staticmethod
    def _default_post(
        url: str, body: bytes, headers: dict[str, str], timeout: float
    ) -> tuple[int, str]:
        import urllib.error
        import urllib.request

        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(resp.status), resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="replace")[:300]
            return int(err.code), detail

    def search(self, query: str) -> list[SearchHit]:
        body = json.dumps(
            {"query": query, "count": self._results_per_query, "summary": True},
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "persona-voice-discovery/2.0",
        }
        status, text = self._request_fn(self._endpoint, body, headers, self._timeout)
        if status != 200:
            raise SearchCredentialError(f"Bocha search failed (http {status}): {text[:240]}")
        payload = json.loads(text)
        pages = payload.get("data", {}).get("webPages", {}).get("value", []) or []
        hits: list[SearchHit] = []
        for rank, item in enumerate(pages, start=1):
            url = str(item.get("url", "")).strip()
            if not url:
                continue
            hits.append(
                SearchHit(
                    query=query,
                    rank=rank,
                    title=str(item.get("name", "")).strip(),
                    url=url,
                    snippet=str(item.get("summary") or item.get("snippet") or "").strip(),
                )
            )
        return hits


class SerpApiSearchProvider:
    """Acceptance level A: real web search via SerpApi (needs SERPAPI_API_KEY)."""

    ENDPOINT = "https://serpapi.com/search.json"

    def __init__(
        self,
        api_key: str | None = None,
        session: Any | None = None,
        results_per_query: int = 10,
        fetcher: HttpFetcher | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("SERPAPI_API_KEY", "")
        if not self.api_key:
            raise SearchCredentialError(
                "Live search requires SERPAPI_API_KEY; "
                "use FixtureSearchProvider for dry-run (acceptance level B)."
            )
        self._session = session
        self._results_per_query = results_per_query
        self._fetcher = fetcher or HttpFetcher(session=session)

    def search(self, query: str) -> list[SearchHit]:
        url = f"{self.ENDPOINT}?q={query}&engine=google&hl=zh-cn&num={self._results_per_query}&api_key={self.api_key}"
        outcome = self._fetcher.fetch(url)
        if outcome.status != 200:
            raise SearchCredentialError(f"SerpApi request failed (http {outcome.status}): {outcome.error}")
        payload = json.loads(outcome.text)
        hits: list[SearchHit] = []
        for rank, item in enumerate(payload.get("organic_results", []) or [], start=1):
            hits.append(
                SearchHit(
                    query=query,
                    rank=rank,
                    title=str(item.get("title", "")),
                    url=str(item.get("link", "")),
                    snippet=str(item.get("snippet", "")),
                )
            )
        return hits


class FixtureSearchProvider:
    """Acceptance level B: deterministic search results from a captured map."""

    def __init__(self, results: dict[str, list[dict[str, Any]]]) -> None:
        self._results = results
        self.queries_served: list[str] = []

    def search(self, query: str) -> list[SearchHit]:
        self.queries_served.append(query)
        hits: list[SearchHit] = []
        for rank, item in enumerate(self._results.get(query, []), start=1):
            hits.append(
                SearchHit(
                    query=query,
                    rank=rank,
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    snippet=str(item.get("snippet", "")),
                )
            )
        return hits


# --------------------------------------------------------------------------
# Ledger (three audit tables) and pipeline.
# --------------------------------------------------------------------------


@dataclass
class CandidateRecord:
    """Table 1 · every raw search hit and how it ended."""

    candidate_id: str
    query: str
    rank: int
    url: str
    title: str
    hit_queries: list[str]
    status: str            # kept | merged_same_phone | merged_same_company |
                           # dropped_no_phone | dropped_unclassified | dropped_fetch_failed
    category: str | None = None
    supplier_id: str | None = None
    source_id: str | None = None
    phones: list[dict[str, str]] = field(default_factory=list)
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SourceRecord:
    """Table 2 · fetched pages: URL + fetch time + which phones came from it."""

    source_id: str
    url: str
    fetched_at: str
    http_status: int
    title: str
    text_chars: int
    phones: list[dict[str, str]] = field(default_factory=list)
    supplier_ids: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DedupRecord:
    """Table 3 · merge decisions with their justification."""

    kept_supplier_id: str
    dropped_candidate_id: str
    reason: str            # same_phone | same_company
    matched_key: str
    dropped_url: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:10]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class DiscoveryLedger:
    profile_id: str
    generated_at: str
    keywords: list[str]
    candidates: list[CandidateRecord] = field(default_factory=list)
    sources: list[SourceRecord] = field(default_factory=list)
    dedups: list[DedupRecord] = field(default_factory=list)
    suppliers: list[SupplierRef] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "generated_at": self.generated_at,
            "keywords": list(self.keywords),
            "candidates": [c.to_dict() for c in self.candidates],
            "sources": [s.to_dict() for s in self.sources],
            "dedups": [d.to_dict() for d in self.dedups],
            "suppliers": [json.loads(s.model_dump_json()) for s in self.suppliers],
            "stats": dict(self.stats),
        }

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, ensure_ascii=False, indent=2)


def classify_supplier(
    text: str,
    signals: dict[str, tuple[str, ...]] | None = None,
) -> str | None:
    """Closed-category tag; ``None`` when the main text carries no signal.

    Decision order: strong physical-delivery evidence → 云算力 / 仅售机 /
    纯代理 tables → loose 实体租赁 words as a final fallback.  This keeps
    "算力租赁服务" pages (no physical evidence) out of 实体租赁.
    """
    table = signals or DEFAULT_CATEGORY_SIGNALS
    if any(signal in text for signal in PHYSICAL_DELIVERY_SIGNALS):
        return "实体租赁"
    for category in CANDIDATE_CATEGORIES:
        if category == "实体租赁":
            continue
        if any(signal in text for signal in table.get(category, ())):
            return category
    if any(signal in text for signal in table.get("实体租赁", ())):
        return "实体租赁"
    return None


class DiscoveryPipeline:
    """Runs the five steps over injected providers; deterministic & testable."""

    def __init__(
        self,
        profile: InquiryTaskSpec,
        search_provider: SearchProvider,
        fetcher: Fetcher,
        now_fn: Callable[[], str] = _utc_now,
        category_signals: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        self.profile = profile
        self._search = search_provider
        self._fetcher = fetcher
        self._now = now_fn
        self._signals = category_signals or derive_category_signals(profile)

    # -- step 5 ----------------------------------------------------------
    def _classify(self, text: str) -> str | None:
        return classify_supplier(text, self._signals)

    # -- steps 1–5 --------------------------------------------------------
    def run(self) -> DiscoveryLedger:
        keywords = derive_search_keywords(self.profile)
        ledger = DiscoveryLedger(
            profile_id=self.profile.profile_id,
            generated_at=self._now(),
            keywords=keywords,
        )

        # 1 · Search — merge hits per URL so one page is fetched once no
        # matter how many queries surfaced it.
        by_url: dict[str, list[SearchHit]] = {}
        for query in keywords:
            for hit in self._search.search(query):
                by_url.setdefault(hit.url, []).append(hit)

        fetch_at = self._now()
        kept: list[dict[str, Any]] = []
        for url, hits in by_url.items():
            first = hits[0]
            fetch_at = self._now()
            candidate_id = f"cand_{_digest(first.query, url)}"
            source_id = f"src_{_digest(url)}"
            candidate = CandidateRecord(
                candidate_id=candidate_id,
                query=first.query,
                rank=first.rank,
                url=url,
                title=first.title,
                hit_queries=[h.query for h in hits],
                status="kept",
                source_id=source_id,
            )

            # 2 · Extract — polite fetch + boilerplate-free main text.
            outcome = self._fetcher.fetch(url)
            source = SourceRecord(
                source_id=source_id,
                url=url,
                fetched_at=fetch_at,
                http_status=outcome.status,
                title=first.title,
                text_chars=0,
                error=outcome.error,
            )
            ledger.sources.append(source)
            if outcome.status != 200 or not outcome.text:
                candidate.status = "dropped_fetch_failed"
                candidate.detail = outcome.error or f"http {outcome.status}"
                ledger.candidates.append(candidate)
                continue

            main_text = extract_main_text(outcome.text)
            source.text_chars = len(main_text)

            # 3 · Verify — no callable phone on the page ⇒ drop.
            phone_hits = extract_phones(main_text)
            source.phones = [p.to_dict() for p in phone_hits]
            candidate.phones = [p.to_dict() for p in phone_hits]
            if not phone_hits:
                candidate.status = "dropped_no_phone"
                ledger.candidates.append(candidate)
                continue

            name = extract_company_name(first.title, main_text)
            if not name:
                candidate.status = "dropped_unclassified"
                candidate.detail = "no company name on page"
                ledger.candidates.append(candidate)
                continue

            # 5 · Classify (before dedup so merged refs carry the category).
            category = self._classify(main_text)
            if category is None:
                candidate.status = "dropped_unclassified"
                candidate.detail = "no closed-category signal in main text"
                ledger.candidates.append(candidate)
                continue
            candidate.category = category
            ledger.candidates.append(candidate)   # kept candidates are audited too

            kept.append(
                {
                    "candidate": candidate,
                    "name": name,
                    "name_key": normalize_company(name),
                    "phone": phone_hits[0],
                    "phone_key": _phone_key(phone_hits[0].normalized),
                    "phones": phone_hits,
                    "source": source,
                }
            )

        # 4 · Dedup — same phone or same normalized company merges, with the
        # reason written to the dedup table.
        supplier_entries: dict[str, dict[str, Any]] = {}   # supplier_id -> entry
        phone_index: dict[str, str] = {}                   # phone_key -> supplier_id
        name_index: dict[str, str] = {}                    # name_key -> supplier_id
        for entry in kept:
            candidate = entry["candidate"]
            supplier_id = phone_index.get(entry["phone_key"]) or name_index.get(entry["name_key"])
            if supplier_id:
                reason = "same_phone" if entry["phone_key"] in phone_index else "same_company"
                master = supplier_entries[supplier_id]
                master["aliases"].add(entry["name"])
                # Merge by dial digits — page context differs, numbers may not.
                seen_digits = {_phone_key(p.normalized) for p in master["phones"]}
                for phone_hit in entry["phones"]:
                    if _phone_key(phone_hit.normalized) not in seen_digits:
                        seen_digits.add(_phone_key(phone_hit.normalized))
                        master["phones"].append(phone_hit)
                master["candidate_ids"].append(candidate.candidate_id)
                candidate.status = f"merged_{reason}"
                candidate.supplier_id = supplier_id
                ledger.dedups.append(
                    DedupRecord(
                        kept_supplier_id=supplier_id,
                        dropped_candidate_id=candidate.candidate_id,
                        reason=reason,
                        matched_key=entry["phone_key"] if reason == "same_phone" else entry["name_key"],
                        dropped_url=candidate.url,
                    )
                )
                continue
            digest = _digest(entry["name_key"], entry["phone_key"])
            supplier_id = f"sup_{digest}"
            supplier_entries[supplier_id] = {
                "id": supplier_id,
                "name": entry["name"],
                "aliases": {entry["name"]},
                "phones": list(entry["phones"]),
                "category": entry["candidate"].category,
                "source": entry["source"],
                "candidate_ids": [entry["candidate"].candidate_id],
                "title": entry["candidate"].title,
            }
            phone_index.setdefault(entry["phone_key"], supplier_id)
            name_index.setdefault(entry["name_key"], supplier_id)
            entry["candidate"].supplier_id = supplier_id

        # Emit SupplierRefs + close out the audit tables.
        for supplier_id, entry in supplier_entries.items():
            source = entry["source"]
            source.supplier_ids.append(supplier_id)
            primary = entry["phones"][0]
            extras = [p.normalized for p in entry["phones"][1:]]
            alias_note = "；别名=" + "、".join(sorted(entry["aliases"] - {entry["name"]})) \
                if len(entry["aliases"]) > 1 else ""
            extra_note = f"；备选号码={'、'.join(extras)}" if extras else ""
            notes = (
                f"[{entry['category']}] 来源页《{entry['title']}》首号={primary.kind}"
                f"{alias_note}{extra_note}"
            )
            ledger.suppliers.append(
                SupplierRef(
                    supplier_id=supplier_id,
                    name=entry["name"],
                    phone=primary.normalized,
                    source_url=source.url,
                    notes=notes,
                )
            )
            for candidate in ledger.candidates:
                if candidate.candidate_id in entry["candidate_ids"]:
                    candidate.supplier_id = supplier_id

        ledger.stats = {
            "keywords": len(keywords),
            "unique_urls": len(by_url),
            "candidates": len(ledger.candidates),
            "kept": sum(1 for c in ledger.candidates if c.status == "kept"),
            "merged_same_phone": sum(1 for c in ledger.candidates if c.status == "merged_same_phone"),
            "merged_same_company": sum(1 for c in ledger.candidates if c.status == "merged_same_company"),
            "dropped_no_phone": sum(1 for c in ledger.candidates if c.status == "dropped_no_phone"),
            "dropped_unclassified": sum(1 for c in ledger.candidates if c.status == "dropped_unclassified"),
            "dropped_fetch_failed": sum(1 for c in ledger.candidates if c.status == "dropped_fetch_failed"),
            "sources": len(ledger.sources),
            "dedups": len(ledger.dedups),
            "suppliers": len(ledger.suppliers),
            "categories": {
                cat: sum(1 for s in ledger.suppliers if (s.notes or "").startswith(f"[{cat}]"))
                for cat in CANDIDATE_CATEGORIES
            },
        }
        return ledger


# --------------------------------------------------------------------------
# CLI dry-run (acceptance level B) · fixture JSON → ledger JSON.
# --------------------------------------------------------------------------


def _load_fixture(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "search" not in data or "pages" not in data:
        raise SystemExit("fixture JSON must contain 'search' and 'pages' sections")
    return data


def run_fixture_dry_run(profile: InquiryTaskSpec, fixture_path: str) -> DiscoveryLedger:
    data = _load_fixture(fixture_path)
    pipeline = DiscoveryPipeline(
        profile=profile,
        search_provider=FixtureSearchProvider(data["search"]),
        fetcher=FixtureFetcher(data["pages"]),
    )
    return pipeline.run()


def main(argv: Iterable[str] | None = None) -> int:
    from services.inquiry.main_agent import load_profile

    parser = argparse.ArgumentParser(description="M5 supplier discovery dry-run (fixture-driven)")
    parser.add_argument("--profile-id", required=True, help="e.g. workstation_rental")
    parser.add_argument("--fixture-json", required=True, help="captured {search, pages} JSON")
    parser.add_argument("--output", default=None, help="ledger output JSON path (default stdout)")
    args = parser.parse_args(list(argv) if argv is not None else None)

    profile = load_profile(args.profile_id)
    ledger = run_fixture_dry_run(profile, args.fixture_json)
    payload = json.dumps(ledger.to_dict(), ensure_ascii=False, indent=2)
    if args.output:
        ledger.save(args.output)
        print(f"ledger written to {args.output}: {ledger.stats['suppliers']} suppliers")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
