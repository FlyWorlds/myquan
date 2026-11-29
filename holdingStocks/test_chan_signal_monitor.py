from __future__ import annotations

import os
import threading
import unittest
from datetime import datetime

os.environ["HOLDINGS_STORAGE"] = "local_json"

import chan_signal_monitor as monitor_mod


class ChanSignalMonitorTests(unittest.TestCase):
    def setUp(self) -> None:
        monitor_mod._POOL_CACHE = None
        monitor_mod._STATE_CACHE = None

    def test_normalize_chan_pool_deduplicates_and_formats_symbols(self) -> None:
        pool = monitor_mod.normalize_chan_pool([
            {"symbol": "sh512480", "code": "512480", "name": "半导体ETF"},
            {"code": "588170", "name": "科创半导体ETF华夏"},
            {"symbol": "sh588170", "code": "588170", "name": "duplicate"},
        ])
        self.assertEqual([x["symbol"] for x in pool], ["sh512480", "sh588170"])
        self.assertEqual(pool[1]["name"], "科创半导体ETF华夏")

    def test_baseline_seeds_without_spam_and_new_signal_notifies_once(self) -> None:
        monitor_mod.save_chan_pool([{"symbol": "sh588170", "code": "588170", "name": "科创半导体ETF华夏"}])

        state_map = {
            ("sh588170", "daily"): {
                "symbol": "sh588170",
                "code": "588170",
                "name": "科创半导体ETF华夏",
                "digits": 3,
                "last_price": 0.616,
                "change_pct": -2.38,
                "target1": 0.700,
                "target2": 0.770,
                "stop_loss": 0.590,
                "latest_marker": {"date": "2026-11-12", "price": 0.770, "type": "sell3", "label": "3卖", "desc": "old"},
            },
            ("sh588170", "30m"): {
                "symbol": "sh588170",
                "code": "588170",
                "name": "科创半导体ETF华夏",
                "digits": 3,
                "last_price": 0.616,
                "change_pct": -2.38,
                "target1": 0.660,
                "target2": 0.700,
                "stop_loss": 0.600,
                "latest_marker": None,
            },
        }
        sent: list[dict] = []
        mon = monitor_mod.ChanSignalMonitor(
            stop=threading.Event(),
            fetch_fn=lambda sym, period: dict(state_map[(sym, period)]),
            notify_fn=lambda **kw: sent.append(kw) or True,
            log=lambda _m: None,
        )

        # 1. Initial baseline scan should not push historical marker.
        res1 = mon.scan_once(allow_notify=True)
        self.assertEqual(res1["triggered"], [])
        self.assertEqual(sent, [])

        # 2. Intraday 10:31 forms daily 2买 and 30m 1买 -> both notify once.
        state_map[("sh588170", "daily")]["last_price"] = 0.645
        state_map[("sh588170", "daily")]["change_pct"] = 4.71
        state_map[("sh588170", "daily")]["latest_marker"] = {
            "date": "2026-11-26",
            "price": 0.606,
            "type": "buy2",
            "label": "2买",
            "desc": "类2买确认: 回踩低点0.606未破前低0.571",
        }
        state_map[("sh588170", "30m")]["latest_marker"] = {
            "date": "2026-11-27 10:30",
            "price": 0.606,
            "type": "buy1",
            "label": "1买",
            "desc": "1买底背驰: 绿柱动能萎缩至 42.0%",
        }
        res2 = mon.scan_once(allow_notify=True)
        self.assertEqual(len(res2["triggered"]), 2)
        self.assertEqual(len(sent), 2)
        self.assertIn("周期：30分钟", sent[0]["message"])
        self.assertIn("周期：日线", sent[1]["message"])
        self.assertIn("信号：2买（2026-11-26）", sent[1]["message"])
        self.assertIn("现价：0.645（+4.71%）", sent[1]["message"])

        # 3. Repeat scan or temporary flicker back and forth must not re-send same marker.
        res3 = mon.scan_once(allow_notify=True)
        self.assertEqual(res3["triggered"], [])
        state_map[("sh588170", "daily")]["latest_marker"] = None
        mon.scan_once(allow_notify=True)
        state_map[("sh588170", "daily")]["latest_marker"] = {
            "date": "2026-11-26",
            "price": 0.606,
            "type": "buy2",
            "label": "2买",
            "desc": "类2买确认: 回踩低点0.606未破前低0.571",
        }
        res4 = mon.scan_once(allow_notify=True)
        self.assertEqual(res4["triggered"], [])
        self.assertEqual(len(sent), 2)

    def test_in_chan_monitor_window(self) -> None:
        self.assertTrue(monitor_mod.in_chan_monitor_window(datetime(2026, 11, 27, 10, 31)))
        self.assertTrue(monitor_mod.in_chan_monitor_window(datetime(2026, 11, 27, 14, 59)))
        self.assertFalse(monitor_mod.in_chan_monitor_window(datetime(2026, 11, 27, 12, 0)))
        self.assertFalse(monitor_mod.in_chan_monitor_window(datetime(2026, 11, 29, 10, 31)))


if __name__ == "__main__":
    unittest.main()
