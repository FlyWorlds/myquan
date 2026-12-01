"""Regression checks for ETF branch cleanup: no Strategy 1/16/17 pools, auto-buy, buy alerts, or paper holds."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_HOLD = Path(__file__).resolve().parent
for _p in (str(_ROOT), str(_HOLD)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _has_pandas() -> bool:
    try:
        import pandas  # noqa: F401

        return True
    except ImportError:
        return False


class EtfCleanupStaticTests(unittest.TestCase):
    def test_pages_index_vue_removes_legacy_alert_and_paper_hold_sections(self) -> None:
        vue_text = (_HOLD / "watch-ui" / "pages" / "index.vue").read_text(encoding="utf-8")
        for forbidden in (
            "alertPoolCount",
            "paperHoldings",
            "策略持有",
            "buyEventCards",
            "sellAlertRows",
            "otherAlertCards",
            "snap?.strategy1",
        ):
            self.assertNotIn(forbidden, vue_text, f"Found removed legacy UI token: {forbidden}")
        self.assertIn("纸面持仓（置顶）", vue_text)
        self.assertIn("今日平仓", vue_text)
        self.assertIn("<SelfWatchlistManager />", vue_text)

    def test_watch_config_defaults_to_etf_strategy(self) -> None:
        cfg_text = (_HOLD / "watch_config.py").read_text(encoding="utf-8")
        self.assertIn('STRATEGY_ID = "etf_strategy"', cfg_text)


@unittest.skipUnless(_has_pandas(), "requires project virtualenv dependencies (pandas)")
class EtfCleanupRuntimeTests(unittest.TestCase):
    def test_watchlists_skip_strategy1_strategy16_and_factor28_pools(self) -> None:
        import watch_config as cfg
        from strategy import watch_universe

        self.assertEqual(cfg.STRATEGY_ID, "etf_strategy")
        with mock.patch.object(cfg, "strategy1_watchlist", side_effect=AssertionError("strategy1 loaded")), \
             mock.patch.object(cfg, "strategy16_watchlist", side_effect=AssertionError("strategy16 loaded")), \
             mock.patch.object(cfg, "strategy1_codes", side_effect=AssertionError("strategy1_codes loaded")), \
             mock.patch.object(cfg, "core_leader_codes", side_effect=AssertionError("core_leader loaded")), \
             mock.patch.object(cfg, "factor28_codes", side_effect=AssertionError("factor28 loaded")), \
             mock.patch.object(watch_universe, "_RUNTIME_SELF_PICKS", (("510300", "沪深300ETF"),)):
            wl = cfg.strategy_watchlist({})
            self.assertEqual([w["code"] for w in wl], ["510300"])
            self.assertEqual(cfg.overlay_watchlist({}), [])
            self.assertEqual(cfg.all_active_strategy_codes({}), {"510300"})

    def test_full_scan_never_appends_strategy1_or_16b_on_etf_branch(self) -> None:
        import index
        import watch_config as cfg
        from strategy import watch_universe

        with mock.patch.object(cfg, "strategy1_watchlist", side_effect=AssertionError("strategy1 scan")), \
             mock.patch.object(index, "_strategy16b_watchlist", side_effect=AssertionError("16b scan")), \
             mock.patch.object(watch_universe, "_RUNTIME_SELF_PICKS", (("510300", "沪深300ETF"),)):
            rows = index._scan_watchlist({"positions": {}}, full=True)
        self.assertEqual([w["code"] for w in rows], ["510300"])

    def test_align_scope_purges_legacy_strategy1_unheld_entries(self) -> None:
        import index
        from alert_retention import LIVE_ALERT_RETENTION
        from strategy import watch_universe

        data = {
            "positions": {
                "510300": {"qty": 1000, "cost": 4.0},
                "002989": {"qty": 0, "cost": None, "pool": True},
                "600967": {"qty": 0, "cost": None},
            },
            "realized_today": {"601595": {"session": "2026-12-01", "qty": 100}},
            "portfolio_pool": ["510300", "002989", "600967", "601595"],
            "alert_sticky": {"002989": {"session": "2026-12-01", "stop_touched": True}},
            "condition_buy_orders": {
                "session": "2026-12-01",
                "orders": {
                    "002989": {"strategy": "strategy1", "status": "TRIGGERED"},
                    "600967": {"strategy": "strategy16", "status": "FILLED"},
                },
            },
        }
        saved = []
        with mock.patch.object(index, "load_holdings", return_value=data), \
             mock.patch.object(index, "save_holdings", side_effect=lambda d: saved.append(d)), \
             mock.patch.object(index, "trading_session_date", return_value="2026-12-01"), \
             mock.patch.object(watch_universe, "_RUNTIME_SELF_PICKS", ()), \
             mock.patch.object(LIVE_ALERT_RETENTION, "purge_unheld_foreign") as purge_mock:
            index._align_active_signal_scope()

        self.assertTrue(saved)
        self.assertIn("510300", data["positions"])
        self.assertNotIn("002989", data["positions"])
        self.assertNotIn("600967", data["positions"])
        self.assertEqual(data["portfolio_pool"], ["510300", "601595"])
        self.assertEqual(data["condition_buy_orders"]["orders"], {})
        self.assertEqual(data["alert_sticky"], {})
        purge_mock.assert_called_once_with(set(), set())

    def test_build_watch_snapshot_skips_strategy1_16_17_panels_on_etf_branch(self) -> None:
        import watch_config as cfg
        from watch_snapshot import build_watch_snapshot

        rows = [
            {
                "代码": "510300",
                "名称": "沪深300ETF",
                "持仓": 1000,
                "置顶": True,
                "持仓状态": "持有",
                "现价": 4.10,
                "开盘": 4.05,
                "昨收": 4.02,
            }
        ]
        with mock.patch.object(cfg, "strategy1_codes", side_effect=AssertionError("s1 codes")), \
             mock.patch.object(cfg, "core_leader_codes", side_effect=AssertionError("s16 codes")), \
             mock.patch.object(cfg, "ziyang_codes", side_effect=AssertionError("s17 codes")):
            snap = build_watch_snapshot(
                rows=rows,
                indices=[],
                account={},
                meta={"strategyId": "etf_strategy", "clock": "2026-12-01 14:00:00"},
                portfolio_codes={"510300"},
                strategy_codes=set(),
            )
        self.assertEqual([r["代码"] for r in snap["holdings"]], ["510300"])
        self.assertEqual(snap["strategy1"], [])
        self.assertEqual(snap["strategy16"], [])
        self.assertEqual(snap["strategy17"], [])


if __name__ == "__main__":
    unittest.main()
