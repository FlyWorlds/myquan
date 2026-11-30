"""单元测试：缠论2微信推送周期（5m/30m/日K）与买卖点类型多选配置及过滤逻辑。"""

from __future__ import annotations

import os
import sys
import threading
import types
import unittest
from unittest.mock import patch

import holdingStocks.chan_signal_monitor as csm


def _stub_parse_chan_symbol(query: str):
    q = str(query or "").strip().lower()
    digits = "".join(ch for ch in q if ch.isdigit())
    code = digits[-6:] if len(digits) >= 6 else q
    market = "sh" if code.startswith(("5", "6")) else "sz"
    return (q if q.startswith(("sh", "sz", "bj")) else f"{market}{code}"), market, code


class TestChanSignalMonitorConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_storage = os.environ.get("HOLDINGS_STORAGE")
        os.environ["HOLDINGS_STORAGE"] = "file"
        csm._POOL_CACHE = [{"symbol": "sh510300", "code": "510300", "name": "沪深300ETF"}]
        csm._STATE_CACHE = csm._default_alert_state()
        csm._CONFIG_CACHE = None

    def tearDown(self) -> None:
        if self._orig_storage is None:
            os.environ.pop("HOLDINGS_STORAGE", None)
        else:
            os.environ["HOLDINGS_STORAGE"] = self._orig_storage
        csm._POOL_CACHE = None
        csm._STATE_CACHE = None
        csm._CONFIG_CACHE = None

    def test_normalize_and_save_multi_select_config(self) -> None:
        cfg = csm.save_monitor_config({"periods": ["5分钟", "日K"], "signal_types": ["buy1", "3卖"]})
        self.assertEqual(cfg["periods"], ["intraday", "daily"])
        self.assertEqual(cfg["signal_types"], ["buy1", "sell3"])

        loaded = csm.load_monitor_config()
        self.assertEqual(loaded["periods"], ["intraday", "daily"])
        self.assertEqual(loaded["signal_types"], ["buy1", "sell3"])

        with self.assertRaises(ValueError):
            csm.save_monitor_config({"periods": [], "signal_types": ["buy1"]})

    def test_scan_filters_by_selected_periods_and_signal_types(self) -> None:
        csm.save_monitor_config({"periods": ["intraday", "daily"], "signal_types": ["buy1", "buy2"]})

        phase = {"step": 1}
        fetched_calls: list[tuple[str, str]] = []
        sent_messages: list[dict] = []

        def _fake_fetch(symbol: str, period: str):
            fetched_calls.append((symbol, period))
            if phase["step"] == 1:
                marker = {"type": "buy3", "label": "3买", "date": "2026-11-30 10:00", "desc": "init"}
            else:
                if period == "intraday":
                    marker = {"type": "buy1", "label": "1买", "date": "2026-11-30 13:15", "desc": "5m底背驰"}
                else:
                    marker = {"type": "sell1", "label": "1卖", "date": "2026-11-30", "desc": "日K顶背驰"}
            return {
                "code": "510300",
                "name": "沪深300ETF",
                "digits": 3,
                "last_price": 4.100,
                "change_pct": 1.2,
                "latest_marker": marker,
            }

        def _fake_notify(**kwargs):
            sent_messages.append(kwargs)
            return True

        with patch.object(csm, "in_chan_monitor_window", return_value=True):
            mon = csm.ChanSignalMonitor(stop=threading.Event(), fetch_fn=_fake_fetch, notify_fn=_fake_notify)
            mon.scan_once(allow_notify=False)
            self.assertEqual(sorted(p for _, p in fetched_calls), ["daily", "intraday"])
            self.assertEqual(len(sent_messages), 0)

            fetched_calls.clear()
            phase["step"] = 2
            res = mon.scan_once(allow_notify=True)

            # Only 5m(intraday) buy1 should trigger WeChat push; daily sell1 is filtered out.
            self.assertEqual(len(sent_messages), 1)
            self.assertIn("5分钟", sent_messages[0]["summary"])
            self.assertIn("1买", sent_messages[0]["summary"])
            self.assertEqual(len(res["triggered"]), 1)

            # Even if user later enables sell1, the already-seen sell1 baseline must not backfill-push.
            csm.save_monitor_config({"periods": ["intraday", "daily"], "signal_types": ["buy1", "buy2", "sell1"]})
            res2 = mon.scan_once(allow_notify=True)
            self.assertEqual(len(res2["triggered"]), 0)
            self.assertEqual(len(sent_messages), 1)

    def test_send_test_push_supports_5m_intraday(self) -> None:
        sent: list[dict] = []
        mon = csm.ChanSignalMonitor(
            stop=threading.Event(),
            fetch_fn=lambda s, p: {"code": "510300", "name": "沪深300ETF", "digits": 3, "last_price": 4.1, "change_pct": 0.5, "latest_marker": None},
            notify_fn=lambda **kw: sent.append(kw) or True,
        )
        ok, _ = mon.send_test_push("sh510300", "intraday")
        self.assertTrue(ok)
        self.assertIn("5分钟", sent[0]["summary"])

    def test_per_symbol_monitored_flag_skips_unmonitored_symbols(self) -> None:
        stub_mod = types.ModuleType("strategy2_watch")
        stub_mod.parse_chan_symbol = _stub_parse_chan_symbol
        with patch.dict(sys.modules, {"strategy2_watch": stub_mod}):
            csm.save_chan_pool([
                {"symbol": "sh510300", "code": "510300", "name": "沪深300ETF", "monitored": True},
                {"symbol": "sh512480", "code": "512480", "name": "半导体ETF", "monitored": False},
            ])
            csm.save_monitor_config({"periods": ["daily"], "signal_types": ["buy1"]})

            fetched: list[str] = []
            sent: list[dict] = []
            step = {"n": 1}

            def _fake_fetch(symbol: str, period: str):
                fetched.append(symbol)
                marker = (
                    {"type": "buy3", "label": "3买", "date": "2026-11-27", "desc": "init"}
                    if step["n"] == 1
                    else {"type": "buy1", "label": "1买", "date": "2026-11-30", "desc": "new"}
                )
                return {
                    "code": symbol[2:],
                    "name": symbol,
                    "digits": 3,
                    "last_price": 4.1,
                    "change_pct": 1.0,
                    "latest_marker": marker,
                }

            with patch.object(csm, "in_chan_monitor_window", return_value=True):
                mon = csm.ChanSignalMonitor(
                    stop=threading.Event(),
                    fetch_fn=_fake_fetch,
                    notify_fn=lambda **kw: sent.append(kw) or True,
                )
                mon.scan_once(allow_notify=False)
                self.assertEqual(fetched, ["sh510300"])

                fetched.clear()
                step["n"] = 2
                res = mon.scan_once(allow_notify=True)
                self.assertEqual(fetched, ["sh510300"])
                self.assertEqual(len(sent), 1)
                self.assertEqual(res["pool_size"], 2)
                self.assertEqual(mon.status()["monitored_count"], 1)

                # Re-enable sh512480: next scan seeds fresh baseline instead of backfilling
                fetched.clear()
                csm.save_chan_pool([
                    {"symbol": "sh510300", "code": "510300", "name": "沪深300ETF", "monitored": True},
                    {"symbol": "sh512480", "code": "512480", "name": "半导体ETF", "monitored": True},
                ])
                mon.scan_once(allow_notify=True)
                self.assertEqual(sorted(fetched), ["sh510300", "sh512480"])
                self.assertEqual(len(sent), 1)


if __name__ == "__main__":
    unittest.main()
