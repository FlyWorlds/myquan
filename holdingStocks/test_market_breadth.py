"""单元测试：全市场广度缓存刷新判定与盘中实时横截面广度计算。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import backtest.research_cash_factor as rcf


class _DummyResponse:
    def __init__(self, body: str) -> None:
        self._raw = body.encode("gbk")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _DummyResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestMarketBreadth(unittest.TestCase):
    def test_breadth_cache_needs_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "breadth.parquet"

            # 1. Missing file -> True
            self.assertTrue(rcf._breadth_cache_needs_refresh(str(p), "2026-11-27"))

            # 2. Stale date -> True
            pd.DataFrame([
                {
                    "date": "2026-11-24",
                    "total_stocks": 1000,
                    "stocks_above_ma20": 200,
                    "breadth_ma20": 0.2,
                    "tech_breadth_ma20": 0.15,
                }
            ]).to_parquet(p)
            self.assertTrue(rcf._breadth_cache_needs_refresh(str(p), "2026-11-27"))

            # 3. Missing tech_breadth_ma20 -> True
            pd.DataFrame([
                {
                    "date": "2026-11-27",
                    "total_stocks": 1000,
                    "stocks_above_ma20": 200,
                    "breadth_ma20": 0.2,
                }
            ]).to_parquet(p)
            self.assertTrue(rcf._breadth_cache_needs_refresh(str(p), "2026-11-27"))

            # 4. Patched mismatch (> 1e-4) -> True
            pd.DataFrame([
                {
                    "date": "2026-11-27",
                    "total_stocks": 864,
                    "stocks_above_ma20": 176,
                    "breadth_ma20": 0.2043,
                    "tech_breadth_ma20": 0.15,
                }
            ]).to_parquet(p)
            self.assertTrue(rcf._breadth_cache_needs_refresh(str(p), "2026-11-27"))

            # 5. Up-to-date and exact -> False
            pd.DataFrame([
                {
                    "date": "2026-11-27",
                    "total_stocks": 1000,
                    "stocks_above_ma20": 200,
                    "breadth_ma20": 0.2,
                    "tech_breadth_ma20": 0.15,
                }
            ]).to_parquet(p)
            self.assertFalse(rcf._breadth_cache_needs_refresh(str(p), "2026-11-27"))

    def test_compute_intraday_breadth(self) -> None:
        rows = []
        quote_lines = []
        # 150 non-tech + 100 tech stocks (first 50 tech above MA20/MA60; all non-tech below MA20)
        for i in range(150):
            sym = f"sh600{i:03d}"
            rows.append({
                "symbol": sym,
                "is_tech": False,
                "last_date": "2026-11-27",
                "sum19": 190.0,
                "sum59": 590.0,
                "min_low19": 9.0,
            })
            # close = 9.5 -> ma20 = (190+9.5)/20 = 9.975 (below), ma60 = 9.9917 (below), low=9.5 (>9.0)
            fields = [""] * 36
            fields[3] = "9.50"
            fields[34] = "9.40"
            quote_lines.append(f'v_{sym}="{"~".join(fields)}"')

        for i in range(100):
            sym = f"sh688{i:03d}"
            rows.append({
                "symbol": sym,
                "is_tech": True,
                "last_date": "2026-11-27",
                "sum19": 190.0,
                "sum59": 590.0,
                "min_low19": 9.0,
            })
            fields = [""] * 36
            if i < 50:
                # close = 11.0 -> ma20 = 10.05 (above), ma60 = 10.0167 (above)
                fields[3] = "11.00"
                fields[34] = "10.50"
            else:
                # close = 8.0, low = 8.0 -> new low!
                fields[3] = "8.00"
                fields[34] = "8.00"
            quote_lines.append(f'v_{sym}="{"~".join(fields)}"')

        bdf = pd.DataFrame(rows)
        payload = ";".join(quote_lines)

        def _fake_fetch_qt_lines(symbols_csv: str, timeout=4.5) -> str:
            syms = symbols_csv.split(",")
            wanted = {f"v_{s}=" for s in syms}
            subset = ";".join(
                line for line in quote_lines
                if any(line.startswith(prefix) for prefix in wanted)
            )
            return subset or payload

        with patch.dict(rcf._BREADTH_BASELINE_CACHE, {"date": "2026-11-27", "df": bdf}):
            with patch("holdingStocks.market_http.fetch_qt_lines", side_effect=_fake_fetch_qt_lines):
                res = rcf.compute_intraday_breadth("2026-11-30")

        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["total_stocks"], 250)
        self.assertEqual(res["tech_total_stocks"], 100)
        self.assertAlmostEqual(res["breadth_ma20"], 50 / 250, places=6)
        self.assertAlmostEqual(res["breadth_ma60"], 50 / 250, places=6)
        self.assertAlmostEqual(res["new_low_ratio"], 50 / 250, places=6)
        self.assertAlmostEqual(res["tech_breadth_ma20"], 0.5, places=6)
        self.assertAlmostEqual(res["tech_new_low_ratio"], 0.5, places=6)


if __name__ == "__main__":
    unittest.main()
