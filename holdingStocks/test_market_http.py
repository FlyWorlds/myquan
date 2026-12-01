"""单元测试：统一抗 501 / WAF 熔断与多源自动切换网关 (test_market_http.py)。"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import holdingStocks.market_http as mh


class _FakeResp:
    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text
        self.content = text.encode("gbk", errors="ignore")


class TestMarketHttp(unittest.TestCase):
    def setUp(self) -> None:
        mh.reset_host_breakers()

    def tearDown(self) -> None:
        mh.reset_host_breakers()

    def test_http_501_trips_host_and_fails_over_to_eastmoney(self) -> None:
        calls: list[str] = []

        def _fake_get(url: str, headers=None, timeout=8.0):
            calls.append(url)
            if "proxy.finance.qq.com" in url:
                return _FakeResp(501, '<!DOCTYPE html><html>waf.tencent.com/501page.html</html>')
            if "push2his.eastmoney.com" in url:
                return _FakeResp(
                    200,
                    json.dumps({
                        "rc": 0,
                        "data": {
                            "klines": [
                                "2026-11-26,0.697,0.701,0.705,0.688,10000,700000",
                                "2026-11-27,0.701,0.766,0.766,0.701,20000,1500000",
                            ]
                        },
                    }),
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(mh._session(), "get", side_effect=_fake_get):
            rows1 = mh.fetch_kline_rows("sh512480", "daily", count=10)
            rows2 = mh.fetch_kline_rows("sh510300", "daily", count=10)

        self.assertEqual(len(rows1), 2)
        self.assertEqual(rows1[-1]["close"], 0.766)
        self.assertEqual(len(rows2), 2)

        # proxy.finance.qq.com was called only ONCE (tripped after first 501, skipped on second call)
        qq_calls = [u for u in calls if "proxy.finance.qq.com" in u]
        em_calls = [u for u in calls if "push2his.eastmoney.com" in u]
        self.assertEqual(len(qq_calls), 1)
        self.assertEqual(len(em_calls), 2)

        health = mh.get_host_health()["hosts"]
        self.assertTrue(health["proxy.finance.qq.com"]["tripped"])
        self.assertFalse(health["push2his.eastmoney.com"]["tripped"])

    def test_http_200_disguised_waf_html_trips_host(self) -> None:
        def _fake_get(url: str, headers=None, timeout=8.0):
            return _FakeResp(200, '<!DOCTYPE html><script>var i=location.href;waf.tencent.com</script>')

        with patch.object(mh._session(), "get", side_effect=_fake_get):
            res = mh.http_get_text("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh512480")
        self.assertIsNone(res)
        health = mh.get_host_health()["hosts"]
        self.assertTrue(health["web.ifzq.gtimg.cn"]["tripped"])

    def test_batch_qt_failover_on_501(self) -> None:
        def _fake_get(url: str, headers=None, timeout=4.5):
            if "://qt.gtimg.cn" in url:
                return _FakeResp(501, "WAF 501")
            if "web.sqt.gtimg.cn" in url:
                return _FakeResp(200, 'v_sh512480="1~半导体ETF~512480~0.766~0.696";')
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(mh._session(), "get", side_effect=_fake_get):
            txt = mh.fetch_qt_lines("sh512480")
        self.assertIn("512480", txt)
        self.assertIn("0.766", txt)

    def test_daily_falls_back_to_web_ifzq_when_proxy_and_em_fail(self) -> None:
        calls: list[str] = []

        def _fake_get(url: str, headers=None, timeout=8.0):
            calls.append(url)
            if "proxy.finance.qq.com" in url:
                return _FakeResp(501, "WAF 501")
            if "push2his.eastmoney.com" in url:
                raise TimeoutError("Read timed out")
            if "web.ifzq.gtimg.cn" in url:
                return _FakeResp(
                    200,
                    json.dumps({
                        "code": 0,
                        "data": {
                            "sh510300": {
                                "qfqday": [
                                    ["2026-11-26", "4.01", "4.05", "4.06", "4.00", "10000"],
                                    ["2026-11-27", "4.05", "4.10", "4.12", "4.04", "15000"],
                                ]
                            }
                        },
                    }),
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(mh._session(), "get", side_effect=_fake_get):
            rows = mh.fetch_kline_rows("sh510300", "daily", count=10, start_date="2026-11-01")

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["close"], 4.10)
        self.assertTrue(any("web.ifzq.gtimg.cn" in u for u in calls))

    def test_minute_falls_back_to_sina_and_trips_repeated_timeout(self) -> None:
        em_calls: list[str] = []

        def _fake_get(url: str, headers=None, timeout=8.0):
            if "gtimg.cn" in url or "proxy.finance.qq.com" in url:
                return _FakeResp(501, "WAF 501")
            if "push2his.eastmoney.com" in url:
                em_calls.append(url)
                raise TimeoutError("Read timed out")
            if "quotes.sina.cn" in url:
                return _FakeResp(
                    200,
                    json.dumps([
                        {
                            "day": "2026-11-27 14:30:00",
                            "open": "4.080",
                            "high": "4.110",
                            "low": "4.075",
                            "close": "4.100",
                            "volume": "500000",
                        },
                        {
                            "day": "2026-11-27 15:00:00",
                            "open": "4.100",
                            "high": "4.120",
                            "low": "4.095",
                            "close": "4.115",
                            "volume": "600000",
                        },
                    ]),
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(mh._session(), "get", side_effect=_fake_get):
            rows1 = mh.fetch_kline_rows("sh510300", "30m", count=10)
            rows2 = mh.fetch_kline_rows("sh510500", "30m", count=10)
            rows3 = mh.fetch_kline_rows("sh512480", "30m", count=10)

        self.assertEqual(len(rows1), 2)
        self.assertEqual(rows1[-1]["date"], "2026-11-27 15:00")
        self.assertAlmostEqual(rows1[-1]["close"], 4.115)
        self.assertEqual(len(rows2), 2)
        self.assertEqual(len(rows3), 2)
        # push2his.eastmoney.com should trip after 2 consecutive timeouts and be skipped on the 3rd call
        self.assertEqual(len(em_calls), 2)
        self.assertTrue(mh.get_host_health()["hosts"]["push2his.eastmoney.com"]["tripped"])

    def test_large_intraday_count_prefers_eastmoney_and_caps_sina_datalen(self) -> None:
        calls: list[str] = []

        def _fake_get(url: str, headers=None, timeout=8.0):
            calls.append(url)
            if "push2his.eastmoney.com" in url:
                return _FakeResp(
                    200,
                    json.dumps({
                        "rc": 0,
                        "data": {
                            "klines": [
                                "2026-11-26 14:25,0.755,0.758,0.760,0.754,12000,900000",
                                "2026-11-26 14:30,0.758,0.762,0.763,0.757,13000,980000",
                            ]
                        },
                    }),
                )
            raise AssertionError(f"Unexpected URL before Eastmoney: {url}")

        with patch.object(mh._session(), "get", side_effect=_fake_get):
            rows = mh.fetch_kline_rows("sh588170", "intraday", count=5000)

        self.assertEqual(len(rows), 2)
        self.assertEqual(len(calls), 1)
        self.assertIn("push2his.eastmoney.com", calls[0])
        self.assertIn("klt=5", calls[0])
        self.assertIn("lmt=5000", calls[0])

        mh.reset_host_breakers()
        fallback_calls: list[str] = []

        def _fake_em_fail_then_sina(url: str, headers=None, timeout=8.0):
            fallback_calls.append(url)
            if "push2his.eastmoney.com" in url:
                return _FakeResp(501, "WAF 501")
            if "quotes.sina.cn" in url:
                return _FakeResp(
                    200,
                    json.dumps([
                        {
                            "day": "2026-11-26 14:25:00",
                            "open": "0.755",
                            "high": "0.760",
                            "low": "0.754",
                            "close": "0.758",
                            "volume": "1200000",
                        }
                    ]),
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(mh._session(), "get", side_effect=_fake_em_fail_then_sina):
            rows_fb = mh.fetch_kline_rows("sh588170", "intraday", count=5000)

        self.assertEqual(len(rows_fb), 1)
        sina_urls = [u for u in fallback_calls if "quotes.sina.cn" in u]
        self.assertEqual(len(sina_urls), 1)
        self.assertIn("scale=5", sina_urls[0])
        self.assertIn("datalen=1023", sina_urls[0])


if __name__ == "__main__":
    unittest.main()
