"""单元测试：国家队宽基 ETF 持仓解析与全景数据接口。"""

from __future__ import annotations

import unittest

from holdingStocks.national_team_etf import (
    get_national_team_etf_payload,
    parse_top10_holders_from_report_text,
)


class TestNationalTeamEtf(unittest.TestCase):
    def test_parse_top10_holders_wrapped_names(self) -> None:
        sample = """
前十名持有人

序号              持有人名称                    持有份额（份）          占上市总份额比例

 1    中央汇金资产管理有                        28,538,696,695.00            43.34%
        限责任公司

 2    中央汇金投资有限责任公司                        27,355,388,757.00            41.54%

 3    友邦人寿保险有限公司－分红                        287,439,560.00              0.44%

 4    中国人寿保险股份有限公司                          279,682,780.00              0.42%

        易方达基金－中央汇金资产管理有限

 5    责任公司－易方达基金－汇金资管单                  254,000,077.00              0.39%
        一资产管理计划

 11   合计                                            56,715,207,869.00           86.13%
"""
        holders = parse_top10_holders_from_report_text(sample)
        self.assertEqual(len(holders), 5)
        self.assertEqual(holders[0]["name"], "中央汇金资产管理有限责任公司")
        self.assertTrue(holders[0]["is_national_team"])
        self.assertEqual(holders[3]["name"], "中国人寿保险股份有限公司")
        self.assertFalse(holders[3]["is_national_team"])
        self.assertEqual(
            holders[4]["name"],
            "易方达基金－中央汇金资产管理有限责任公司－易方达基金－汇金资管单一资产管理计划",
        )
        self.assertTrue(holders[4]["is_national_team"])
        self.assertAlmostEqual(holders[4]["ratio_pct"], 0.39, places=2)

    def test_get_national_team_etf_payload(self) -> None:
        p = get_national_team_etf_payload(force_refresh=False)
        self.assertEqual(p["summary"]["etf_count"], 12)
        self.assertGreater(p["summary"]["total_scale_yi"], 5000.0)
        self.assertGreaterEqual(p["summary"]["huijin_etf_count"], 10)
        e300 = next(x for x in p["etfs"] if x["code"] == "510300")
        self.assertGreater(len(e300["daily_series"]), 30)
        self.assertGreater(e300["huijin_ratio_pct"], 70.0)
        self.assertEqual(len(e300["top10_holders"]), 10)
        nov24 = next((x for x in e300["daily_series"] if x["date"] == "2026-11-24"), None)
        self.assertIsNotNone(nov24)
        self.assertAlmostEqual(nov24["scale"], 221341192478.91, places=0)


if __name__ == "__main__":
    unittest.main()
