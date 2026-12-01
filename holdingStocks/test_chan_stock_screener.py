"""单元测试：缠论个股自选池与多因子选股引擎 (test_chan_stock_screener.py)。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import holdingStocks.chan_stock_screener as screener


class TestChanStockScreener(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_storage = os.environ.get("HOLDINGS_STORAGE")
        os.environ["HOLDINGS_STORAGE"] = "file"
        screener._STOCK_POOL_CACHE = None

    def tearDown(self) -> None:
        screener._STOCK_POOL_CACHE = None
        if self._orig_storage is None:
            os.environ.pop("HOLDINGS_STORAGE", None)
        else:
            os.environ["HOLDINGS_STORAGE"] = self._orig_storage

    def test_pool_normalize_and_save_dedup(self) -> None:
        saved = screener.save_chan_stock_pool([
            {"code": "600519", "name": "贵州茅台"},
            {"symbol": "SH600519", "name": "重复茅台"},
            {"code": "300750", "name": "宁德时代"},
            "002594",
        ])
        self.assertEqual([x["symbol"] for x in saved], ["sh600519", "sz300750", "sz002594"])
        loaded, from_default = screener.load_chan_stock_pool()
        self.assertFalse(from_default)
        self.assertEqual(len(loaded), 3)

    def test_normalize_screen_params_aliases_and_range_order(self) -> None:
        params = screener.normalize_screen_params({
            "universes": ["hs300", "zz500", "zz1000", "zz2000", "invalid"],
            "periods": ["5分钟", "30分钟", "日"],
            "buy_types": ["1买", "2买", "3买"],
            "vol_ratio_min": 5.0,
            "vol_ratio_max": 1.0,
            "turnover_min": 1.5,
            "turnover_max": 12.0,
            "volatility_min": None,
            "volatility_max": 80,
        })
        self.assertEqual(params["universes"], ["hs300", "zz500", "zz1000", "zz2000"])
        self.assertEqual(params["periods"], ["intraday", "30m", "daily"])
        self.assertEqual(params["buy_types"], ["buy1", "buy2", "buy3"])
        self.assertEqual((params["vol_ratio_min"], params["vol_ratio_max"]), (1.0, 5.0))
        self.assertEqual((params["turnover_min"], params["turnover_max"]), (1.5, 12.0))
        self.assertIsNone(params["volatility_min"])
        self.assertEqual(params["volatility_max"], 80.0)

        defaults = screener.normalize_screen_params({})
        self.assertEqual(defaults["universes"], ["zz1000"])
        self.assertEqual(defaults["periods"], ["30m"])
        self.assertEqual(defaults["buy_types"], ["buy2"])

    def test_compute_daily_quant_metrics_with_live_snapshot(self) -> None:
        rows = [
            {"date": f"2026-11-{day:02d}", "close": 10.0 + (0.2 if day % 2 == 0 else -0.1), "vol": 1000.0}
            for day in range(10, 27)
        ]
        # Append live intraday bar on 2026-11-27 with 2.5x volume
        snap = {
            "session": "2026-11-27",
            "last_price": 10.4,
            "open": 10.1,
            "high": 10.5,
            "low": 10.0,
            "vol_lots": 2500.0,
        }
        metrics = screener.compute_daily_quant_metrics(rows, snap)
        self.assertIsNotNone(metrics)
        self.assertEqual(metrics["vol_ratio"], 2.5)
        self.assertGreater(metrics["volatility_pct"], 0.0)

    def test_match_chan_period_result_filters_buy_types(self) -> None:
        buy2_data = {
            "status": "ok",
            "target1": 12.0,
            "stop_loss": 9.5,
            "risk_reward": 2.1,
            "latest_marker": {"type": "buy2", "label": "2买", "date": "2026-11-30", "price": 10.2, "desc": "底分型不破前低"},
        }
        sell1_data = {
            "status": "ok",
            "latest_marker": {"type": "sell1", "label": "1卖", "date": "2026-11-30", "price": 11.8},
        }
        hit = screener.match_chan_period_result(buy2_data, "30m", {"buy1", "buy2", "buy3"})
        self.assertIsNotNone(hit)
        self.assertEqual(hit["period_label"], "30分钟")
        self.assertEqual(hit["signal_label"], "2买")
        self.assertIsNone(screener.match_chan_period_result(sell1_data, "daily", {"buy1", "buy2", "buy3"}))

    def test_run_chan_stock_screen_end_to_end_mocked(self) -> None:
        fake_pool = [
            {"symbol": "sh600519", "code": "600519", "name": "贵州茅台", "universes": ["沪深300"]},
            {"symbol": "sz300750", "code": "300750", "name": "宁德时代", "universes": ["沪深300"]},
            {"symbol": "sz002117", "code": "002117", "name": "东港股份", "universes": ["中证2000"]},
        ]
        fake_snaps = {
            "sh600519": {
                "symbol": "sh600519", "name": "贵州茅台", "last_price": 1500.0, "prev_close": 1480.0,
                "open": 1485.0, "high": 1510.0, "low": 1480.0, "vol_lots": 30000.0,
                "turnover_pct": 3.2, "change_pct": 1.35, "amplitude_pct": 2.03, "session": "2026-11-30",
            },
            "sz300750": {
                "symbol": "sz300750", "name": "宁德时代", "last_price": 240.0, "prev_close": 235.0,
                "open": 236.0, "high": 242.0, "low": 235.0, "vol_lots": 50000.0,
                "turnover_pct": 4.5, "change_pct": 2.13, "amplitude_pct": 2.98, "session": "2026-11-30",
            },
            "sz002117": {
                "symbol": "sz002117", "name": "东港股份", "last_price": 11.2, "prev_close": 11.0,
                "open": 11.0, "high": 11.3, "low": 10.9, "vol_lots": 20000.0,
                "turnover_pct": 25.0, "change_pct": 1.82, "amplitude_pct": 3.64, "session": "2026-11-30",
            },
        }
        def _fake_kline(symbol: str, period: str = "daily", **kwargs):
            base = 1480.0 if "600519" in symbol else 235.0
            return [
                {
                    "date": f"2026-11-{d:02d}",
                    "close": round(base * (1.012 if d % 2 == 0 else 0.992), 2),
                    "vol": 10000.0,
                }
                for d in range(10, 29)
            ]

        def _fake_chan(query: str, period: str = "daily", **kwargs):
            if "600519" in query and period == "30m":
                return {
                    "status": "ok",
                    "target1": 1600.0,
                    "stop_loss": 1450.0,
                    "risk_reward": 2.0,
                    "latest_marker": {"type": "buy3", "label": "3买", "date": "2026-11-30 14:30", "price": 1495.0, "desc": "突破回踩"},
                }
            return {
                "status": "ok",
                "latest_marker": {"type": "sell1", "label": "1卖", "date": "2026-11-30", "price": 241.0},
            }

        with (
            patch.object(screener, "build_universe_pool", return_value=(fake_pool, {"hs300": "mock", "zz2000": "mock"})),
            patch.object(screener, "_fetch_batch_stock_snapshots", return_value=fake_snaps),
            patch("market_http.fetch_kline_rows", side_effect=_fake_kline),
            patch("strategy2_watch.get_chan_analysis_chart_data", side_effect=_fake_chan),
        ):
            res = screener.run_chan_stock_screen({
                "universes": ["hs300", "zz2000"],
                "periods": ["intraday", "30m", "daily"],
                "buy_types": ["buy1", "buy2", "buy3"],
                "vol_ratio_min": 1.0,
                "vol_ratio_max": 5.0,
                "turnover_min": 1.0,
                "turnover_max": 15.0,
                "volatility_min": 10.0,
                "volatility_max": 90.0,
            })

        self.assertEqual(res["total_universe"], 3)
        self.assertEqual(res["after_turnover"], 2)  # sz002117 excluded (25% > 15%)
        self.assertEqual(res["after_vol_filters"], 2)
        self.assertEqual(res["matched_count"], 1)
        self.assertEqual(res["results"][0]["code"], "600519")
        self.assertEqual(res["results"][0]["signal_label"], "3买")
        self.assertEqual(res["results"][0]["vol_ratio"], 3.0)

    def test_signal_recency_days_filter(self) -> None:
        from datetime import date

        self.assertEqual(screener.normalize_screen_params({})["signal_days"], 5)
        self.assertIsNone(screener.normalize_screen_params({"signal_days": None})["signal_days"])
        self.assertEqual(screener.normalize_screen_params({"signal_days": 3})["signal_days"], 3)

        klines = [
            {"date": "2026-11-26 14:30"},
            {"date": "2026-11-27 10:00"},
            {"date": "2026-11-30 14:30"},
        ]
        # 2026-11-27 is 1 trading day before 2026-11-30 -> matches 2-day window, excluded by 1-day window
        ok_2d, ago_2d = screener.evaluate_signal_recency_days("2026-11-27 14:30", klines, 2)
        ok_1d, _ = screener.evaluate_signal_recency_days("2026-11-27 14:30", klines, 1)
        self.assertTrue(ok_2d)
        self.assertEqual(ago_2d, 1)
        self.assertFalse(ok_1d)

        # Fallback to trading_calendar when klines are omitted
        ok_cal, ago_cal = screener.evaluate_signal_recency_days(
            "2026-11-27 14:30",
            None,
            2,
            ref_date=date(2026, 11, 30),
        )
        self.assertTrue(ok_cal)
        self.assertEqual(ago_cal, 1)

        buy2_data = {
            "status": "ok",
            "kline": klines,
            "latest_marker": {"type": "buy2", "label": "2买", "date": "2026-11-26 14:30", "price": 10.2},
        }
        self.assertIsNone(screener.match_chan_period_result(buy2_data, "30m", {"buy2"}, max_signal_days=2))
        hit_3d = screener.match_chan_period_result(buy2_data, "30m", {"buy2"}, max_signal_days=3)
        self.assertIsNotNone(hit_3d)
        self.assertEqual(hit_3d["days_ago"], 2)


if __name__ == "__main__":
    unittest.main()
