"""Strategy Simulator Lifecycle + Live Quote Intraminute Trigger.

Layer A 与 Paper 严格隔离。不写 holdings / capital / exit engine。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_HOLD = Path(__file__).resolve().parent
for p in (str(_ROOT), str(_HOLD)):
    if p not in sys.path:
        sys.path.insert(0, p)

import strategy_simulator as sim  # noqa: E402

_TEST_NOW = datetime(2026, 9, 23, 9, 50, 0)


def _eval(**kw):
    kw.setdefault("now", _TEST_NOW)
    kw.setdefault("stale_after", 86400.0)  # 测试默认放宽；stale 用例显式覆盖
    return sim.evaluate_live_transition(**kw)


class _TmpSim(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        root = Path(self._td.name)
        self._state = root / "strategy_sim_state.json"
        self._events = root / "strategy_signal_events.json"
        self._p_state = mock.patch.object(sim, "STATE_FILE", self._state)
        self._p_events = mock.patch.object(sim, "EVENTS_FILE", self._events)
        self._p_state.start()
        self._p_events.start()
        self._p_pnl = mock.patch("watch_config.STRATEGY_PNL_START", "2026-01-01")
        self._p_pnl.start()
        sim.reset_memory_for_tests()

    def tearDown(self) -> None:
        self._p_state.stop()
        self._p_events.stop()
        self._p_pnl.stop()
        sim.reset_memory_for_tests()
        self._td.cleanup()


class TestSimulatorLifecycle(_TmpSim):
    def test_flat_no_mark(self) -> None:
        book = sim.empty_book(strategy_id="strategy16", symbol="600330")
        sim.mark_book(book, 10.0)
        a = book["cumulative_return_pct"]
        sim.mark_book(book, 12.0)
        self.assertEqual(book["state"], "FLAT")
        self.assertEqual(float(book["virtual_shares"]), 0.0)
        self.assertEqual(book["cumulative_return_pct"], a)

    def test_buy_transition(self) -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.08,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
            reason="test",
        )
        self.assertEqual(r["transition"], "BUY")
        self.assertEqual(r["book"]["state"], "LONG")
        self.assertEqual(r["book"]["entry_price"], 10.0)
        self.assertAlmostEqual(float(r["book"]["single_return_pct"]), 0.8, places=2)
        self.assertEqual(r["book"]["entry_time"], "2026-09-23 09:31:05")
        self.assertGreater(float(r["book"]["virtual_shares"]), 0)
        self.assertEqual(r["event"]["execution_model"], "quote_touch_row_levels")

    def test_apply_row_exposes_model_semantics(self) -> None:
        book = sim.empty_book(strategy_id="strategy16", symbol="600330")
        row: dict = {}
        sim.apply_book_to_row(row, book)
        self.assertEqual(row["策略收益语义"], "strategy_simulator_ledger")
        self.assertEqual(row["策略历史口径"], "daily_open_break_fixed_stop")
        self.assertEqual(row["策略实时口径"], "quote_touch_row_levels")
        self.assertEqual(row["策略退出口径"], "row_sell_level_live")

    def test_factor26_replay_bootstrap(self) -> None:
        book = sim.empty_book(strategy_id="strategy16", symbol="600330")
        info = sim.bootstrap_book_from_factor26_replay(
            book,
            {
                "source": "1m",
                "trades": [
                    {"date": "2026-09-23", "side": "buy", "px": 10.0, "ts": "2026-09-23 09:35:00"},
                    {"date": "2026-09-24", "side": "sell", "px": 10.5, "ts": "2026-09-24 10:05:00"},
                ],
            },
            persist=False,
        )
        self.assertTrue(info["applied"])
        self.assertEqual(book["bootstrap_model"], "factor26_1m_replay")
        self.assertEqual(book["state"], "FLAT")
        self.assertGreater(float(book["virtual_cash"]), float(book["initial_cash"]))

    def test_before_pnl_start_skips_buy(self) -> None:
        with mock.patch("watch_config.STRATEGY_PNL_START", "2026-10-08"):
            r = _eval(
                strategy_id="strategy16",
                symbol="002273",
                live_last=24.72,
                quote_ts="2026-09-30 10:00:00",
                buy_level=20.0,
                sell_level=19.0,
                allow_entry=True,
                reason="test",
            )
        self.assertEqual(r["skipped"], "before_pnl_start")
        self.assertIsNone(r["transition"])
        self.assertEqual(r["book"]["state"], "FLAT")
        self.assertEqual(float(r["book"]["trades"]), 0)

    def test_long_live_mark(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.08,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        b1 = sim.get_book("strategy16", "600330")
        r1 = float(b1["cumulative_return_pct"])
        sim.mark_book(b1, 10.50, quote_ts="2026-09-23 09:31:20")
        sim.save_state()
        b2 = sim.get_book("strategy16", "600330")
        self.assertGreater(float(b2["cumulative_return_pct"]), r1)
        self.assertAlmostEqual(
            float(b2["single_return_pct"]), (10.50 / 10.0 - 1) * 100, places=2
        )

    def test_sell_transition_and_freeze(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.08,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        r = _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=9.40,
            quote_ts="2026-09-24 09:45:00",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=False,
        )
        self.assertEqual(r["transition"], "SELL")
        self.assertEqual(r["book"]["state"], "FLAT")
        frozen = float(r["book"]["cumulative_return_pct"])
        book = sim.get_book("strategy16", "600330")
        sim.mark_book(book, 20.0)
        self.assertEqual(float(book["cumulative_return_pct"]), frozen)
        self.assertEqual(float(book["virtual_shares"]), 0.0)

    def test_second_trade(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="002636",
            live_last=10.0,
            quote_ts="2026-09-23 09:31:05",
            buy_level=9.9,
            sell_level=9.5,
            allow_entry=True,
        )
        _eval(
            strategy_id="strategy16",
            symbol="002636",
            live_last=9.4,
            quote_ts="2026-09-24 10:00:00",
            buy_level=9.9,
            sell_level=9.5,
            allow_entry=False,
        )
        r = _eval(
            strategy_id="strategy16",
            symbol="002636",
            live_last=10.2,
            quote_ts="2026-09-25 09:40:00",
            buy_level=10.0,
            sell_level=9.6,
            allow_entry=True,
        )
        self.assertEqual(r["transition"], "BUY")
        self.assertEqual(r["book"]["entry_price"], 10.0)
        self.assertEqual(int(r["book"]["trades"]), 1)

    def test_ten_signals_all_simulated(self) -> None:
        codes = [f"{600000 + i}" for i in range(10)]
        for i, code in enumerate(codes):
            r = _eval(
                strategy_id="strategy16",
                symbol=code,
                live_last=10.0 + i * 0.01,
                quote_ts=f"2026-09-23 09:31:{i:02d}",
                buy_level=10.0,
                sell_level=9.0,
                allow_entry=True,
            )
            self.assertEqual(r["transition"], "BUY", msg=code)
            self.assertEqual(r["book"]["state"], "LONG", msg=code)
        books = sim.snapshot_books("strategy16")
        self.assertEqual(sum(1 for b in books.values() if b.get("state") == "LONG"), 10)

    def test_paper_limit_does_not_block_simulator(self) -> None:
        for i in range(5):
            code = f"60120{i}"
            r = _eval(
                strategy_id="strategy16",
                symbol=code,
                live_last=11.0,
                quote_ts="2026-09-23 09:35:00",
                buy_level=10.5,
                sell_level=10.0,
                allow_entry=True,
            )
            self.assertEqual(r["transition"], "BUY")

    def test_zero_paper_cash_does_not_block_simulator(self) -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol="600552",
            live_last=10.5,
            quote_ts="2026-09-23 09:35:00",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        self.assertEqual(r["transition"], "BUY")
        self.assertGreater(float(r["book"]["virtual_shares"]), 0)

    def test_paper_stop_does_not_close_strategy(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="603328",
            live_last=15.0,
            quote_ts="2026-09-23 09:35:00",
            buy_level=14.0,
            sell_level=13.0,
            allow_entry=True,
        )
        book = sim.get_book("strategy16", "603328")
        self.assertEqual(book["state"], "LONG")
        sim.mark_book(book, 13.5)
        self.assertEqual(book["state"], "LONG")

    def test_strategy_sell_does_not_force_paper_exit(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="000070",
            live_last=18.0,
            quote_ts="2026-09-23 09:35:00",
            buy_level=17.0,
            sell_level=16.0,
            allow_entry=True,
        )
        r = _eval(
            strategy_id="strategy16",
            symbol="000070",
            live_last=15.5,
            quote_ts="2026-09-24 10:00:00",
            buy_level=17.0,
            sell_level=16.0,
            allow_entry=False,
        )
        self.assertEqual(r["transition"], "SELL")
        self.assertNotIn("持仓", r["book"])
        self.assertNotIn("account_cash", r["book"])


class TestLiveRealtime(_TmpSim):
    def test_live_buy_intraminute(self) -> None:
        r0 = _eval(
            strategy_id="strategy16",
            symbol="600540",
            live_last=10.18,
            quote_ts="2026-09-23 09:31:02",
            buy_level=10.20,
            sell_level=9.8,
            allow_entry=True,
        )
        self.assertIsNone(r0["transition"])
        r1 = _eval(
            strategy_id="strategy16",
            symbol="600540",
            live_last=10.21,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.20,
            sell_level=9.8,
            allow_entry=True,
        )
        self.assertEqual(r1["transition"], "BUY")
        self.assertEqual(r1["book"]["entry_time"], "2026-09-23 09:31:05")
        self.assertEqual(r1["book"]["entry_price"], 10.20)

    def test_live_sell_intraminute(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600540",
            live_last=10.30,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.20,
            sell_level=9.80,
            allow_entry=True,
        )
        r = _eval(
            strategy_id="strategy16",
            symbol="600540",
            live_last=9.75,
            quote_ts="2026-09-24 09:31:18",
            buy_level=10.20,
            sell_level=9.80,
            allow_entry=False,
        )
        self.assertEqual(r["transition"], "SELL")
        self.assertEqual(r["book"]["exit_time"], "2026-09-24 09:31:18")

    def test_no_duplicate_buy(self) -> None:
        for px, sec in ((10.01, "01"), (10.02, "02"), (10.03, "03"), (10.04, "04")):
            r = _eval(
                strategy_id="strategy16",
                symbol="603042",
                live_last=px,
                quote_ts=f"2026-09-23 09:32:{sec}",
                buy_level=10.0,
                sell_level=9.5,
                allow_entry=True,
            )
            if sec == "01":
                self.assertEqual(r["transition"], "BUY")
            else:
                self.assertIsNone(r["transition"])
                self.assertEqual(r["book"]["state"], "LONG")

    def test_no_duplicate_sell(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="603042",
            live_last=10.5,
            quote_ts="2026-09-23 09:32:00",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        first = True
        for px, sec in ((9.40, "10"), (9.30, "11"), (9.20, "12")):
            r = _eval(
                strategy_id="strategy16",
                symbol="603042",
                live_last=px,
                quote_ts=f"2026-09-24 09:40:{sec}",
                buy_level=10.0,
                sell_level=9.5,
                allow_entry=False,
            )
            if first:
                self.assertEqual(r["transition"], "SELL")
                first = False
            else:
                self.assertIsNone(r["transition"])

    def test_gap_up_trigger(self) -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol="603663",
            live_last=10.30,
            quote_ts="2026-09-23 09:31:00",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        self.assertEqual(r["transition"], "BUY")
        self.assertEqual(r["book"]["entry_price"], 10.0)
        self.assertAlmostEqual(float(r["book"]["single_return_pct"]), 3.0, places=2)

    def test_late_spot_entry_restates_to_buy_and_marks_return(self) -> None:
        """已突破后才看到的票：入场价改回买点，单笔和累计不再停在 0。"""
        book = sim.empty_book(strategy_id="strategy16", symbol="603042")
        book["state"] = "LONG"
        book["entry_price"] = 16.12
        book["entry_time"] = "2026-10-13 14:14:57"
        book["virtual_shares"] = 5800.0
        book["virtual_cash"] = 100000.0 - 16.12 * 5800.0
        book["single_return_pct"] = 0.0
        book["cumulative_return_pct"] = 0.0
        r = _eval(
            strategy_id="strategy16",
            symbol="603042",
            live_last=16.12,
            quote_ts="2026-10-13 14:19:06",
            buy_level=14.64,
            sell_level=13.5,
            allow_entry=True,
            now=datetime(2026, 10, 13, 14, 19, 6),
            force_book=book,
        )
        self.assertIsNone(r["transition"])
        self.assertEqual(r["book"]["state"], "LONG")
        self.assertAlmostEqual(float(r["book"]["entry_price"]), 14.64, places=2)
        self.assertAlmostEqual(
            float(r["book"]["single_return_pct"]),
            (16.12 / 14.64 - 1.0) * 100.0,
            places=2,
        )
        self.assertGreater(float(r["book"]["cumulative_return_pct"]), 0.0)

    def test_stripped_quote_row_does_not_lift_symbol_buy(self) -> None:
        """快照丢掉 `_entry_pct` 后，快刷必须用阈值% 保持个股买点，不能改记默认 2.5%。"""
        from watch_snapshot import _row_entry_pct, patch_row_live_quote

        self.assertAlmostEqual(_row_entry_pct({"阈值%": "+2.0/-2.5"}), 0.02)
        self.assertIsNone(_row_entry_pct({}))
        _eval(
            strategy_id="strategy16",
            symbol="603042",
            live_last=16.12,
            quote_ts="2026-10-13 14:40:00",
            buy_level=14.64,
            sell_level=13.99,
            allow_entry=True,
            day_open=14.35,
            entry_pct=0.02,
            tick=0.01,
            now=datetime(2026, 10, 13, 14, 40, 0),
        )
        row = {
            "代码": "603042",
            "交易日": "2026-10-13",
            "开盘": 14.35,
            "买点": 14.64,
            "止损": 13.99,
            "阈值%": "+2.0/-2.5",
            "开盘复核OK": True,
            "过门OK": True,
            "已触买": "是",
            "现价": 16.10,
        }
        patch_row_live_quote(
            row,
            {"last": 16.12, "open": 14.35, "last_ts": "2026-10-13 14:42:09"},
            strategy_id="strategy16",
        )
        book = sim.get_book("strategy16", "603042")
        self.assertEqual(book["state"], "LONG")
        self.assertAlmostEqual(float(book["entry_price"]), 14.64, places=2)
        bare = {
            "代码": "603042",
            "交易日": "2026-10-13",
            "开盘": 14.35,
            "买点": 14.64,
            "止损": 13.99,
            "开盘复核OK": True,
            "过门OK": True,
            "已触买": "是",
            "现价": 16.12,
        }
        patch_row_live_quote(
            bare,
            {"last": 16.13, "open": 14.35, "last_ts": "2026-10-13 14:43:00"},
            strategy_id="strategy16",
        )
        book = sim.get_book("strategy16", "603042")
        self.assertAlmostEqual(float(book["entry_price"]), 14.64, places=2)

    def test_stripped_fresh_row_without_entry_pct_uses_strategy16_fallback(self) -> None:
        """全新策略16快照行缺阈值时，回表失败也用默认 2.5% 新开模拟仓。"""
        from watch_snapshot import patch_row_live_quote

        row = {
            "代码": "603042",
            "交易日": "2026-10-13",
            "开盘": 14.35,
            "买点": 14.64,
            "止损": 13.99,
            "开盘复核OK": True,
            "过门OK": True,
            "已触买": "是",
            "现价": 16.10,
        }
        with (
            mock.patch("watch_config.is_signal_window", return_value=True),
            mock.patch("watch_config.load_strategy16_thr_map", return_value={}),
            mock.patch("strategy_simulator.is_quote_stale", return_value=False),
        ):
            patch_row_live_quote(
                row,
                {
                    "last": 16.12,
                    "open": 14.35,
                    "last_ts": "2026-10-13 14:42:09",
                },
                strategy_id="strategy16",
            )
        book = sim.get_book("strategy16", "603042")
        self.assertEqual(book["state"], "LONG")
        self.assertAlmostEqual(float(book["entry_price"]), 14.71, places=2)
        self.assertAlmostEqual(float(row["entryPct"]), 0.025, places=4)
        raw = json.loads(self._events.read_text(encoding="utf-8"))
        self.assertAlmostEqual(float(raw["events"][0]["entry_pct"]), 0.025, places=4)

    def test_buy_event_aligns_when_book_entry_is_symbol_buy(self) -> None:
        """重记后事件价仍是旧现价时，下一次评估把事件改成核定买点，并留下原价。"""
        sim._AUDITED_FILLS.clear()
        _eval(
            strategy_id="strategy16",
            symbol="603042",
            live_last=16.12,
            quote_ts="2026-10-13 14:40:00",
            buy_level=14.64,
            sell_level=13.99,
            allow_entry=True,
            day_open=14.35,
            entry_pct=0.02,
            tick=0.01,
            now=datetime(2026, 10, 13, 14, 40, 0),
        )
        raw = json.loads(self._events.read_text(encoding="utf-8"))
        raw["events"][0]["trigger_price"] = 14.71
        raw["events"][0]["buy_level"] = 14.71
        self._events.write_text(json.dumps(raw), encoding="utf-8")
        sim._AUDITED_FILLS.clear()
        _eval(
            strategy_id="strategy16",
            symbol="603042",
            live_last=16.12,
            quote_ts="2026-10-13 14:42:09",
            buy_level=14.64,
            sell_level=13.99,
            allow_entry=True,
            day_open=14.35,
            entry_pct=0.02,
            tick=0.01,
            now=datetime(2026, 10, 13, 14, 42, 9),
        )
        ev = json.loads(self._events.read_text(encoding="utf-8"))["events"][0]
        self.assertAlmostEqual(float(ev["trigger_price"]), 14.64, places=2)
        self.assertAlmostEqual(float(ev["previous_trigger_price"]), 14.71, places=2)
        self.assertEqual(ev.get("audit_note"), "fill_aligned_to_symbol_buy")

    def test_gap_down_trigger(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="603663",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:00",
            buy_level=10.0,
            sell_level=9.80,
            allow_entry=True,
        )
        r = _eval(
            strategy_id="strategy16",
            symbol="603663",
            live_last=9.60,
            quote_ts="2026-09-24 09:35:00",
            buy_level=10.0,
            sell_level=9.80,
            allow_entry=False,
        )
        self.assertEqual(r["transition"], "SELL")

    def test_stale_quote_no_trigger(self) -> None:
        old = (_TEST_NOW - timedelta(seconds=60)).strftime("%Y-%m-%d %H:%M:%S")
        r = _eval(
            strategy_id="strategy16",
            symbol="000002",
            live_last=10.5,
            quote_ts=old,
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
            stale_after=15.0,
        )
        self.assertEqual(r["skipped"], "stale_quote")
        self.assertIsNone(r["transition"])
        self.assertEqual(sim.get_book("strategy16", "000002")["state"], "FLAT")

    def test_quote_timestamp(self) -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol="000002",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        self.assertEqual(r["telemetry"]["quote_time"], "2026-09-23 09:31:05")
        self.assertIsNotNone(r["telemetry"]["evaluation_time"])
        self.assertEqual(r["event"]["quote_timestamp"], "2026-09-23 09:31:05")


class TestT1AndNoSameDayReentry(_TmpSim):
    """与 open_break / 日线 bootstrap 同口径：买入当日不卖；卖出当日不再买回。"""

    def _buy(self, code: str, ts: str = "2026-09-23 09:33:22") -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol=code,
            live_last=14.04,
            quote_ts=ts,
            buy_level=14.04,
            sell_level=13.5,
            allow_entry=True,
        )
        self.assertEqual(r["transition"], "BUY")

    def test_same_day_sell_blocked_keeps_long(self) -> None:
        self._buy("600100")
        r = _eval(
            strategy_id="strategy16",
            symbol="600100",
            live_last=13.72,
            quote_ts="2026-09-23 09:38:42",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=True,
        )
        self.assertIsNone(r["transition"])
        self.assertEqual(r["skipped"], "t1_locked")
        self.assertEqual(r["book"]["state"], "LONG")
        self.assertEqual(int(r["book"]["trades"]), 0)
        self.assertLess(float(r["book"]["cumulative_return_pct"]), 0.0)

    def test_next_day_sell_allowed(self) -> None:
        self._buy("600101")
        r = _eval(
            strategy_id="strategy16",
            symbol="600101",
            live_last=13.72,
            quote_ts="2026-09-24 09:31:00",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=False,
        )
        self.assertEqual(r["transition"], "SELL")

    def test_t0_symbol_can_sell_same_day(self) -> None:
        self._buy("510300")
        r = _eval(
            strategy_id="strategy16",
            symbol="510300",
            live_last=13.72,
            quote_ts="2026-09-23 09:38:42",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=False,
            t0=True,
        )
        self.assertEqual(r["transition"], "SELL")

    def test_no_rebuy_on_exit_day(self) -> None:
        self._buy("600102")
        _eval(
            strategy_id="strategy16",
            symbol="600102",
            live_last=13.4,
            quote_ts="2026-09-24 09:40:00",
            buy_level=14.0,
            sell_level=13.5,
            allow_entry=False,
        )
        r = _eval(
            strategy_id="strategy16",
            symbol="600102",
            live_last=14.2,
            quote_ts="2026-09-24 10:30:00",
            buy_level=14.0,
            sell_level=13.5,
            allow_entry=True,
        )
        self.assertIsNone(r["transition"])
        self.assertEqual(r["skipped"], "exited_today")
        r2 = _eval(
            strategy_id="strategy16",
            symbol="600102",
            live_last=14.2,
            quote_ts="2026-09-25 09:31:00",
            buy_level=14.0,
            sell_level=13.5,
            allow_entry=True,
        )
        self.assertEqual(r2["transition"], "BUY")

    def test_strategy16_gap_rebuy_after_open_protect(self) -> None:
        """隔夜仓 + 次日竞价低开按开盘价卖出后，盘中过门允许回买。"""
        self._buy("600104")
        sold = _eval(
            strategy_id="strategy16",
            symbol="600104",
            live_last=13.40,
            quote_ts="2026-09-24 09:30:01",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=False,
            day_open=13.40,
        )
        self.assertEqual(sold["transition"], "SELL")
        self.assertTrue(sold["book"].get("gap_rebuy_ok"))
        self.assertEqual(sold["book"]["exit_time"], "2026-09-24 09:30:00")
        rebuy = _eval(
            strategy_id="strategy16",
            symbol="600104",
            live_last=14.20,
            quote_ts="2026-09-24 10:30:00",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=True,
        )
        self.assertEqual(rebuy["transition"], "BUY")
        self.assertFalse(rebuy["book"].get("gap_rebuy_ok"))
        self.assertEqual(rebuy["book"]["state"], "LONG")

    def test_strategy16_midday_sell_still_bans_rebuy(self) -> None:
        self._buy("600105")
        sold = _eval(
            strategy_id="strategy16",
            symbol="600105",
            live_last=13.40,
            quote_ts="2026-09-24 10:12:00",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=False,
            day_open=14.10,
        )
        self.assertEqual(sold["transition"], "SELL")
        self.assertFalse(sold["book"].get("gap_rebuy_ok"))
        blocked = _eval(
            strategy_id="strategy16",
            symbol="600105",
            live_last=14.20,
            quote_ts="2026-09-24 10:40:00",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=True,
        )
        self.assertIsNone(blocked["transition"])
        self.assertEqual(blocked["skipped"], "exited_today")

    def test_strategy1_open_protect_still_bans_rebuy(self) -> None:
        r = _eval(
            strategy_id="strategy1",
            symbol="600106",
            live_last=14.04,
            quote_ts="2026-09-23 09:33:22",
            buy_level=14.04,
            sell_level=13.5,
            allow_entry=True,
        )
        self.assertEqual(r["transition"], "BUY")
        sold = _eval(
            strategy_id="strategy1",
            symbol="600106",
            live_last=13.40,
            quote_ts="2026-09-24 09:30:01",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=False,
            day_open=13.40,
        )
        self.assertEqual(sold["transition"], "SELL")
        self.assertFalse(sold["book"].get("gap_rebuy_ok"))
        blocked = _eval(
            strategy_id="strategy1",
            symbol="600106",
            live_last=14.20,
            quote_ts="2026-09-24 10:30:00",
            buy_level=14.04,
            sell_level=13.93,
            allow_entry=True,
        )
        self.assertIsNone(blocked["transition"])
        self.assertEqual(blocked["skipped"], "exited_today")

    def test_crossed_levels_do_not_flip_flop(self) -> None:
        """买点≤现价≤卖点（交叉）时逐 tick 评估：当日只允许一次 BUY。"""
        n_events = 0
        for sec in range(30):
            r = _eval(
                strategy_id="strategy16",
                symbol="600103",
                live_last=55.03,
                quote_ts=f"2026-09-23 14:25:{sec:02d}",
                buy_level=55.0,
                sell_level=55.04,
                allow_entry=True,
            )
            if r["transition"]:
                n_events += 1
        self.assertEqual(n_events, 1)
        self.assertEqual(sim.get_book("strategy16", "600103")["state"], "LONG")


class TestRestartPreserve(_TmpSim):
    def test_live_buy_restart_preserve(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="603328",
            live_last=15.2,
            quote_ts="2026-09-23 09:31:05",
            buy_level=14.0,
            sell_level=13.0,
            allow_entry=True,
        )
        entry = sim.get_book("strategy16", "603328")["entry_price"]
        et = sim.get_book("strategy16", "603328")["entry_time"]
        cum = sim.get_book("strategy16", "603328")["cumulative_return_pct"]
        sim.reset_memory_for_tests()
        book = sim.get_book("strategy16", "603328")
        self.assertEqual(book["state"], "LONG")
        self.assertEqual(book["entry_price"], entry)
        self.assertEqual(book["entry_time"], et)
        self.assertEqual(book["cumulative_return_pct"], cum)

    def test_live_sell_restart_preserve(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="603328",
            live_last=15.2,
            quote_ts="2026-09-23 09:31:05",
            buy_level=14.0,
            sell_level=13.0,
            allow_entry=True,
        )
        _eval(
            strategy_id="strategy16",
            symbol="603328",
            live_last=12.5,
            quote_ts="2026-09-24 10:00:00",
            buy_level=14.0,
            sell_level=13.0,
            allow_entry=False,
        )
        cum = sim.get_book("strategy16", "603328")["cumulative_return_pct"]
        sim.reset_memory_for_tests()
        book = sim.get_book("strategy16", "603328")
        self.assertEqual(book["state"], "FLAT")
        self.assertEqual(book["cumulative_return_pct"], cum)
        self.assertEqual(float(book["virtual_shares"]), 0.0)

    def test_no_duplicate_event_after_restart(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        sim.reset_memory_for_tests()
        before = json.loads(self._events.read_text(encoding="utf-8"))
        n0 = len(before.get("events") or [])
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        after = json.loads(self._events.read_text(encoding="utf-8"))
        self.assertEqual(len(after.get("events") or []), n0)
        self.assertEqual(sim.get_book("strategy16", "600330")["state"], "LONG")


class TestSessionGatesPaperUntouched(_TmpSim):
    def test_auction_observe_simulator_buy_blocked(self) -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol="601208",
            live_last=12.0,
            quote_ts="2026-09-23 09:20:00",
            buy_level=11.5,
            sell_level=11.0,
            allow_entry=True,
        )
        self.assertIsNone(r["transition"])
        self.assertEqual(r["skipped"], "wait_auction")
        self.assertEqual(sim.get_book("strategy16", "601208")["state"], "FLAT")

    def test_auction_observe_simulator_sell_blocked(self) -> None:
        """9:30 前不得模拟卖出；等到开盘铃按开盘价。"""
        _eval(
            strategy_id="strategy16",
            symbol="000009",
            live_last=6.72,
            quote_ts="2026-09-29 09:31:00",
            buy_level=6.72,
            sell_level=6.50,
            allow_entry=True,
        )
        blocked = _eval(
            strategy_id="strategy16",
            symbol="000009",
            live_last=6.88,
            quote_ts="2026-09-30 09:25:38",
            buy_level=7.06,
            sell_level=6.98,
            allow_entry=False,
            day_open=6.88,
        )
        self.assertIsNone(blocked["transition"])
        self.assertEqual(blocked["skipped"], "wait_auction")
        self.assertEqual(sim.get_book("strategy16", "000009")["state"], "LONG")
        filled = _eval(
            strategy_id="strategy16",
            symbol="000009",
            live_last=6.88,
            quote_ts="2026-09-30 09:30:01",
            buy_level=7.06,
            sell_level=6.98,
            allow_entry=False,
            day_open=6.88,
        )
        self.assertEqual(filled["transition"], "SELL")
        book = sim.get_book("strategy16", "000009")
        self.assertEqual(book["state"], "FLAT")
        self.assertAlmostEqual(float(book["exit_price"]), 6.88, places=2)
        self.assertEqual(book["exit_time"], "2026-09-30 09:30:00")

    def test_stale_buy_level_below_open_is_rebased(self) -> None:
        """昨收垫买点 16.93、今开 17.82：须按 18.27 过门，17.82 现价不得买。"""
        blocked = _eval(
            strategy_id="strategy16",
            symbol="002866",
            live_last=17.82,
            quote_ts="2026-10-12 09:31:00",
            buy_level=16.93,
            sell_level=16.50,
            allow_entry=True,
            day_open=17.82,
            now=datetime(2026, 10, 12, 9, 31),
        )
        self.assertIsNone(blocked["transition"])
        filled = _eval(
            strategy_id="strategy16",
            symbol="002866",
            live_last=18.30,
            quote_ts="2026-10-12 09:35:00",
            buy_level=16.93,
            sell_level=16.50,
            allow_entry=True,
            day_open=17.82,
            now=datetime(2026, 10, 12, 9, 35),
        )
        self.assertEqual(filled["transition"], "BUY")
        self.assertAlmostEqual(float(filled["book"]["entry_price"]), 18.27, places=2)
        self.assertGreater(float(filled["book"]["single_return_pct"]), 0.0)

    def test_open_print_below_official_buy_is_not_a_hit(self) -> None:
        """五方：过期买点 14.82 / 今开 14.83，开盘现价不得当成突破。"""
        blocked = _eval(
            strategy_id="strategy16",
            symbol="002962",
            live_last=14.83,
            quote_ts="2026-10-12 09:30:05",
            buy_level=14.82,
            sell_level=14.40,
            allow_entry=True,
            day_open=14.83,
            now=datetime(2026, 10, 12, 9, 30, 5),
        )
        self.assertIsNone(blocked["transition"])
        filled = _eval(
            strategy_id="strategy16",
            symbol="002962",
            live_last=15.25,
            quote_ts="2026-10-12 09:41:00",
            buy_level=14.82,
            sell_level=14.40,
            allow_entry=True,
            day_open=14.83,
            now=datetime(2026, 10, 12, 9, 41),
        )
        self.assertEqual(filled["transition"], "BUY")

    def test_today_long_below_official_buy_is_voided(self) -> None:
        """策略16列表：今开附近假买入（入场 < 核定买点）须自愈打回空仓。"""
        book = sim.empty_book(strategy_id="strategy16", symbol="000049")
        book["state"] = "LONG"
        book["entry_price"] = 22.94
        book["entry_time"] = "2026-10-12 09:30:00"
        book["virtual_shares"] = 4000.0
        book["virtual_cash"] = 100000.0 - 22.94 * 4000.0
        voided = _eval(
            strategy_id="strategy16",
            symbol="000049",
            live_last=22.39,
            quote_ts="2026-10-12 10:50:00",
            buy_level=22.94,
            sell_level=21.80,
            allow_entry=True,
            day_open=22.43,
            now=datetime(2026, 10, 12, 10, 50),
            force_book=book,
        )
        self.assertEqual(voided.get("skipped"), "unprinted_buy_void")
        self.assertIsNone(voided["transition"])
        self.assertEqual(voided["book"]["state"], "FLAT")
        self.assertAlmostEqual(float(voided["book"]["virtual_cash"]), 100000.0, places=1)

    def test_official_buy_uses_symbol_entry_pct(self) -> None:
        """个股 3% 阈值不能被默认 2.5% 审查放过。"""
        blocked = _eval(
            strategy_id="strategy16",
            symbol="002580",
            live_last=19.50,
            quote_ts="2026-10-13 09:31:00",
            buy_level=18.35,
            sell_level=18.00,
            allow_entry=True,
            day_open=19.00,
            entry_pct=0.03,
            tick=0.01,
            now=datetime(2026, 10, 13, 9, 31),
        )
        self.assertIsNone(blocked["transition"])
        filled = _eval(
            strategy_id="strategy16",
            symbol="002580",
            live_last=19.57,
            quote_ts="2026-10-13 09:32:00",
            buy_level=18.35,
            sell_level=18.00,
            allow_entry=True,
            day_open=19.00,
            entry_pct=0.03,
            tick=0.01,
            now=datetime(2026, 10, 13, 9, 32),
        )
        self.assertEqual(filled["transition"], "BUY")

    def test_weekend_now_blocks_even_if_weekday_quote(self) -> None:
        r = _eval(
            strategy_id="strategy16",
            symbol="601208",
            live_last=12.0,
            quote_ts="2026-10-09 10:00:00",
            buy_level=11.5,
            sell_level=11.0,
            allow_entry=True,
            now=datetime(2026, 10, 10, 10, 0),
        )
        self.assertIsNone(r["transition"])
        self.assertEqual(r["skipped"], "closed_session")
        self.assertEqual(sim.get_book("strategy16", "601208")["state"], "FLAT")

    def test_no_symbol_hardcode_in_simulator(self) -> None:
        text = Path(sim.__file__).read_text(encoding="utf-8")
        for token in ("000002", "万科", "603328"):
            self.assertNotIn(token, text)


class TestApplyRow(_TmpSim):
    def test_apply_book_to_row_semantics(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        row: dict = {"持仓": 0, "持仓状态": "空仓"}
        sim.apply_book_to_row(row, sim.get_book("strategy16", "600330"))
        self.assertEqual(row["策略状态"], "策略持有")
        self.assertEqual(row["策略模拟状态"], "LONG")
        self.assertEqual(row["策略收益语义"], "strategy_simulator_ledger")
        self.assertTrue(row["策略累计持有"])
        self.assertEqual(row["持仓"], 0)
        self.assertEqual(row["持仓状态"], "空仓")
        self.assertEqual(row["策略收益成本额"], 100000.0)
        self.assertAlmostEqual(float(row["策略收益"]), 4750.0, places=2)
        self.assertEqual(row["综合策略收益"], row["策略收益"])
        self.assertEqual(row["综合策略收益%"], row["策略收益%"])

    def test_reset_strategy_books_zeroes_and_stamps_bootstrap(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        self.assertEqual(sim.get_book("strategy16", "600330")["state"], "LONG")
        n = sim.reset_strategy_books("strategy16")
        self.assertGreaterEqual(n, 1)
        book = sim.get_book("strategy16", "600330")
        self.assertEqual(book["state"], "FLAT")
        self.assertEqual(float(book["trades"]), 0)
        self.assertAlmostEqual(float(book["cumulative_return_pct"]), 0.0)
        self.assertTrue(book["bootstrapped"])
        self.assertEqual(book["bootstrap_source"], "pnl_start_reset")

    def test_apply_book_does_not_clobber_paper_signal_time(self) -> None:
        _eval(
            strategy_id="strategy16",
            symbol="600330",
            live_last=10.5,
            quote_ts="2026-09-23 09:31:05",
            buy_level=10.0,
            sell_level=9.5,
            allow_entry=True,
        )
        row: dict = {"持仓": 0, "持仓状态": "今日平仓", "信号时间": "09:30:00"}
        sim.apply_book_to_row(row, sim.get_book("strategy16", "600330"))
        self.assertEqual(row["信号时间"], "09:30:00")

    def test_async_flush_does_not_deadlock_concurrent_sync_save(self) -> None:
        import threading
        import runtime_documents

        entered = threading.Event()
        release = threading.Event()
        writes: list[tuple[int, str, str]] = []
        rev = 0

        def fake_write_document(doc_key: str, payload: dict, expected_rev: int) -> int:
            nonlocal rev
            if doc_key == "strategy_simulator_state" and len(writes) == 0:
                entered.set()
                release.wait(timeout=2.0)
            rev += 1
            if doc_key == "strategy_simulator_state":
                pos = (payload.get("positions") or {}).get("strategy16:600330") or {}
                writes.append((rev, str(pos.get("state") or ""), str(doc_key)))
            return rev

        with (
            mock.patch.object(sim, "_database", return_value=True),
            mock.patch.object(runtime_documents, "write_document", side_effect=fake_write_document),
            mock.patch.object(runtime_documents, "read_document", return_value=(0, {})),
        ):
            # 1) Non-transition eval schedules background flush (_flush_state_worker holds _WRITE_LOCK)
            _eval(
                strategy_id="strategy16",
                symbol="600330",
                live_last=9.9,
                quote_ts="2026-09-23 09:31:00",
                buy_level=10.5,
                sell_level=9.5,
                allow_entry=True,
            )
            self.assertTrue(entered.wait(timeout=2.0))

            # 2) Concurrent BUY (sync=True -> acquires _LOCK then waits on _WRITE_LOCK) must NOT deadlock
            buy_done = threading.Event()
            buy_exc: list[BaseException] = []

            def run_sync_buy() -> None:
                try:
                    _eval(
                        strategy_id="strategy16",
                        symbol="600330",
                        live_last=10.6,
                        quote_ts="2026-09-23 09:32:00",
                        buy_level=10.5,
                        sell_level=9.5,
                        allow_entry=True,
                    )
                except BaseException as exc:  # noqa: BLE001
                    buy_exc.append(exc)
                finally:
                    buy_done.set()

            t_buy = threading.Thread(target=run_sync_buy)
            t_buy.start()
            # Give BUY thread time to enter _LOCK and wait on _WRITE_LOCK, then release worker write #1
            buy_done.wait(timeout=0.05)
            release.set()

            t_buy.join(timeout=2.0)
            self.assertFalse(t_buy.is_alive(), "AB-BA deadlock between _LOCK and _WRITE_LOCK")
            self.assertEqual(buy_exc, [])

            # 3) Stale quote path stays async (no extra blocking sync write_document while flushing)
            before_stale = len(writes)
            res_stale = sim.evaluate_live_transition(
                strategy_id="strategy16",
                symbol="600330",
                live_last=10.6,
                quote_ts="2026-09-23 09:32:00",
                now=datetime(2026, 9, 23, 9, 50, 0),
                stale_after=5.0,
                buy_level=10.5,
                sell_level=9.5,
                allow_entry=True,
            )
            self.assertEqual(res_stale["skipped"], "stale_quote")

            flusher = sim._STATE_FLUSHER
            if flusher is not None:
                flusher.join(timeout=2.0)
                self.assertFalse(flusher.is_alive())

            self.assertGreaterEqual(len(writes), before_stale)
            self.assertEqual(writes[-1][1], "LONG")


if __name__ == "__main__":
    unittest.main()
