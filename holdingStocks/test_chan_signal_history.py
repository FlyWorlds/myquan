"""Tests for preserving invalidated Chan2 buy/sell signals as translucent history."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_HOLD = Path(__file__).resolve().parent
for _p in (str(_ROOT), str(_HOLD)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _has_pandas_and_czsc() -> bool:
    try:
        import czsc  # noqa: F401
        import pandas  # noqa: F401

        return True
    except ImportError:
        return False


class ChanInvalidatedSignalUiTests(unittest.TestCase):
    def test_workbench_renders_invalidated_markers_translucently_and_guards_alerts(self) -> None:
        vue_text = (_HOLD / "watch-ui" / "components" / "ChanAnalysisWorkbench.vue").read_text(encoding="utf-8")
        self.assertIn("isInvalidated", vue_text)
        self.assertIn("opacity: 0.68", vue_text)
        self.assertIn("已失效", vue_text)
        self.assertIn("失效原因", vue_text)
        self.assertIn("marker.invalidated || marker.status === 'invalidated'", vue_text)

    def test_a_share_red_up_green_down_and_green_stoploss_scheme(self) -> None:
        vue_text = (_HOLD / "watch-ui" / "components" / "ChanAnalysisWorkbench.vue").read_text(encoding="utf-8")
        hover_block = vue_text.split("<!-- 鼠标悬停止损线浮层", 1)[1].split("<!-- K线图内右下方", 1)[0]
        self.assertIn("rgba(34, 197, 94, 0.5)", hover_block)
        self.assertIn("w-[204px]", hover_block)
        self.assertIn("#22c55e", hover_block)
        self.assertIn("text-down", hover_block)
        self.assertNotIn("止损参考", hover_block)
        self.assertNotIn("盈亏比评估", hover_block)
        self.assertNotIn("第一目标位", hover_block)
        self.assertIn("{ label: '多头红', value: '#ef4444' }", vue_text)
        self.assertIn("{ label: '空头绿', value: '#10b981' }", vue_text)
        self.assertIn("isBuy ? '#ef4444' : '#10b981'", vue_text)
        self.assertIn("symbolRotate: isBuy ? 180 : 0", vue_text)
        self.assertIn("symbolOffset: isBuy ? [0, 3] : [0, -3]", vue_text)
        self.assertIn("offset: isBuy ? [0, 3] : [0, -3]", vue_text)

        returns_text = (_HOLD / "watch-ui" / "pages" / "returns.vue").read_text(encoding="utf-8")
        self.assertIn("#ef4444", returns_text)
        self.assertIn("#22c55e", returns_text)
        self.assertNotIn("#6c8cdb", returns_text)
        self.assertNotIn("#f46b60", returns_text)

        for folder in ("pages", "components", "composables", "assets"):
            for path in (_HOLD / "watch-ui" / folder).rglob("*"):
                if path.is_file():
                    self.assertNotIn("text-ui-success", path.read_text(encoding="utf-8"), msg=str(path))

        s2_text = (_HOLD / "strategy2_watch.py").read_text(encoding="utf-8")
        for needle in (
            '"type": "buy1",\n                            "label": "1买",\n                            "color": "#ef4444"',
            '"type": "buy2",\n                        "label": "2买",\n                        "color": "#dc2626"',
            '"type": "buy3",\n                        "label": "3买",\n                        "color": "#f87171"',
            '"type": "sell1",\n                            "label": "1卖",\n                            "color": "#10b981"',
            '"type": "sell2",\n                        "label": "2卖",\n                        "color": "#059669"',
            '"type": "sell3",\n                        "label": "3卖",\n                        "color": "#34d399"',
        ):
            self.assertIn(needle, s2_text)


@unittest.skipUnless(_has_pandas_and_czsc(), "requires pandas and czsc in project virtualenv")
class ChanSignalHistoryBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.hist_file = Path(self._tmp.name) / "chan_signal_history.json"
        import strategy2_watch as s2

        self._saved_cache = s2._SIGNAL_HISTORY_CACHE
        s2._SIGNAL_HISTORY_CACHE = None

    def tearDown(self) -> None:
        import strategy2_watch as s2

        s2._SIGNAL_HISTORY_CACHE = self._saved_cache
        self._tmp.cleanup()

    def test_observed_buy2_survives_after_afternoon_breakdown_as_invalidated_only(self) -> None:
        import pandas as pd
        from czsc import Freq
        import strategy2_watch as s2

        dates = [
            "2026-11-30 14:30",
            "2026-11-30 14:35",
            "2026-12-01 09:35",
            "2026-12-01 10:00",
            "2026-12-01 10:05",
            "2026-12-01 14:00",
        ]
        df_morning = pd.DataFrame({
            "date": dates[:5],
            "open": [1.05, 1.04, 1.03, 1.02, 1.025],
            "close": [1.04, 1.03, 1.02, 1.025, 1.035],
            "high": [1.055, 1.045, 1.035, 1.03, 1.04],
            "low": [1.035, 1.025, 1.015, 1.01, 1.02],
            "vol": [1000] * 5,
            "amount": [1000.0] * 5,
        })
        morning_buy2 = {
            "date": "2026-12-01 10:00",
            "price": 1.010,
            "type": "buy2",
            "label": "2买",
            "color": "#059669",
            "position": "bottom",
            "desc": "2买(底分型+三笔结构): 低点1.010未破前低1.000",
        }
        with mock.patch.dict("os.environ", {"HOLDINGS_STORAGE": "json"}), \
             mock.patch.object(s2, "_SIGNAL_HISTORY_FILE", self.hist_file):
            combined_m, active_m = s2._reconcile_chan_signal_history(
                symbol="sh588170",
                period="intraday",
                df=df_morning,
                freq=Freq.F5,
                fmt="%Y-%m-%d %H:%M",
                digits=3,
                active_markers=[morning_buy2],
                now_str="2026-12-01 10:05:00",
            )
            self.assertEqual(len(active_m), 1)
            self.assertFalse(combined_m[0]["invalidated"])

            # 下午 14:00 跌破 1.010 至 0.990，结构消失，active_markers 为空
            df_afternoon = pd.concat([
                df_morning,
                pd.DataFrame({
                    "date": [dates[5]],
                    "open": [1.020],
                    "close": [0.992],
                    "high": [1.022],
                    "low": [0.990],
                    "vol": [1500],
                    "amount": [1500.0],
                }),
            ], ignore_index=True)

            s2._SIGNAL_HISTORY_CACHE = None  # 验证跨重启从持久化读取
            combined_a, active_a = s2._reconcile_chan_signal_history(
                symbol="sh588170",
                period="intraday",
                df=df_afternoon,
                freq=Freq.F5,
                fmt="%Y-%m-%d %H:%M",
                digits=3,
                active_markers=[],
                now_str="2026-12-01 14:05:00",
            )

        self.assertEqual(active_a, [])
        self.assertEqual(len(combined_a), 1)
        kept = combined_a[0]
        self.assertTrue(kept["invalidated"])
        self.assertEqual(kept["status"], "invalidated")
        self.assertEqual(kept["date"], "2026-12-01 10:00")
        self.assertEqual(kept["type"], "buy2")
        self.assertIn("1.010", kept["invalidated_reason"])
        self.assertIn("0.990", kept["invalidated_reason"])

        persisted = json.loads(self.hist_file.read_text(encoding="utf-8"))
        self.assertIn("sh588170|intraday", persisted["buckets"])

    def test_backfill_recovers_recent_signals_across_daily_30m_and_5m(self) -> None:
        import pandas as pd
        from czsc import Freq
        import strategy2_watch as s2

        for period, freq, fmt, dates, sig_date in (
            (
                "daily",
                Freq.D,
                "%Y-%m-%d",
                [f"2026-11-{d:02d}" for d in range(1, 21)],
                "2026-11-18",
            ),
            (
                "30m",
                Freq.F30,
                "%Y-%m-%d %H:%M",
                [f"2026-11-{10 + (i // 8):02d} {9 + i % 8:02d}:30" for i in range(20)],
                "2026-11-12 11:30",
            ),
            (
                "intraday",
                Freq.F5,
                "%Y-%m-%d %H:%M",
                [f"2026-12-01 {9 + (30 + i * 5) // 60:02d}:{(30 + i * 5) % 60:02d}" for i in range(20)],
                "2026-12-01 10:50",
            ),
        ):
            bars_data = [
                {
                    "date": d,
                    "open": 1.05 - idx * 0.002,
                    "close": 1.048 - idx * 0.002,
                    "high": 1.055 - idx * 0.002,
                    "low": 1.04 - idx * 0.002,
                    "vol": 1000,
                    "amount": 1000.0,
                }
                for idx, d in enumerate(dates)
            ]
            df = pd.DataFrame(bars_data)
            marker = {
                "date": sig_date,
                "price": 1.018,
                "type": "buy2",
                "label": "2买",
                "color": "#059669",
                "position": "bottom",
                "desc": "2买(底分型+三笔结构): 低点1.018未破前低1.010",
            }
            calls = {"n": 0}

            def _fake_observed(**kwargs):
                calls["n"] += 1
                return [marker]

            with mock.patch.dict("os.environ", {"HOLDINGS_STORAGE": "json"}), \
                 mock.patch.object(s2, "_SIGNAL_HISTORY_FILE", self.hist_file), \
                 mock.patch.object(s2, "_collect_recent_observed_markers", side_effect=_fake_observed):
                combined, active = s2._reconcile_chan_signal_history(
                    symbol="sh588170",
                    period=period,
                    df=df,
                    freq=freq,
                    fmt=fmt,
                    digits=3,
                    active_markers=[],
                    now_str="2026-12-01 21:15:00",
                )
                # 再次刷新不重复执行近期回溯补扫
                s2._reconcile_chan_signal_history(
                    symbol="sh588170",
                    period=period,
                    df=df,
                    freq=freq,
                    fmt=fmt,
                    digits=3,
                    active_markers=[],
                    now_str="2026-12-01 21:15:05",
                )

            self.assertEqual(calls["n"], 1, msg=period)
            self.assertEqual(active, [], msg=period)
            self.assertEqual(len(combined), 1, msg=period)
            self.assertTrue(combined[0]["invalidated"], msg=period)
            self.assertEqual(combined[0]["date"], sig_date, msg=period)


if __name__ == "__main__":
    unittest.main()
