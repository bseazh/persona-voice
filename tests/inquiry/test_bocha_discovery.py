"""0-Token unit tests for BochaSearchProvider in M5 discovery pipeline."""
from __future__ import annotations

import json
import unittest

from services.inquiry.tools.discovery import (
    BochaSearchProvider,
    SearchCredentialError,
)


class BochaSearchProviderTests(unittest.TestCase):
    def test_missing_key_raises_credential_error(self) -> None:
        with self.assertRaises(SearchCredentialError):
            BochaSearchProvider(api_key="")

    def test_parses_bocha_web_pages_into_search_hits(self) -> None:
        sample = {
            "code": 200,
            "data": {
                "webPages": {
                    "value": [
                        {
                            "name": "优易电脑租赁（深圳）有限公司",
                            "url": "https://example.com/youyi",
                            "snippet": "深圳工作站租赁 0755-25518069",
                            "summary": "提供企业实体工作站出租与上门服务",
                        },
                        {
                            "name": "易点云企业租机",
                            "url": "https://example.com/edianyun",
                            "snippet": "400-810-9528",
                        },
                    ]
                }
            },
        }

        def fake_post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, str]:
            self.assertIn("bochaai.com", url)
            self.assertEqual(headers["Authorization"], "Bearer test-key")
            req_json = json.loads(body.decode("utf-8"))
            self.assertEqual(req_json["query"], "深圳 工作站 租赁")
            return 200, json.dumps(sample, ensure_ascii=False)

        provider = BochaSearchProvider(api_key="test-key", request_fn=fake_post)
        hits = provider.search("深圳 工作站 租赁")
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0].title, "优易电脑租赁（深圳）有限公司")
        self.assertEqual(hits[0].url, "https://example.com/youyi")
        self.assertIn("实体工作站出租", hits[0].snippet)
        self.assertEqual(hits[1].rank, 2)

    def test_quota_403_raises_clear_error(self) -> None:
        def fake_403(_u: str, _b: bytes, _h: dict[str, str], _t: float) -> tuple[int, str]:
            return 403, '{"message":"You do not have enough money or package quota","code":"403"}'

        provider = BochaSearchProvider(api_key="test-key", request_fn=fake_403)
        with self.assertRaises(SearchCredentialError) as ctx:
            provider.search("深圳 保洁")
        self.assertIn("403", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
