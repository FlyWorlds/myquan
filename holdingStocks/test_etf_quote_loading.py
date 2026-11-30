"""行情加载并发、缓存与策略分发回归测试，无网络或账本副作用。"""
import ast
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock, patch

from holdingStocks import etf_universe as etf


class QuoteLoadingTests(unittest.TestCase):
    def setUp(self):
        etf._QUOTE_CACHE = []
        etf._QUOTE_CACHE_AT = 0

    def test_batches_run_concurrently(self):
        barrier = threading.Barrier(2)

        def fetch(symbols, timeout):
            barrier.wait(timeout=2)
            lines = []
            for symbol in symbols.split(','):
                fields = ['0'] * 50
                fields[1:7] = ['ETF', symbol[2:], '1.25', '1', '1.1', '100']
                lines.append('v_' + symbol + '="' + '~'.join(fields) + '";')
            return ''.join(lines)

        with patch('holdingStocks.market_http.fetch_qt_lines', side_effect=fetch) as mock:
            rows = etf.fetch_etf_batch_quotes()
        self.assertEqual(mock.call_count, 2)
        self.assertEqual(len(rows), len(etf.ETF_CATALOG))
        self.assertTrue(all(row['last_price'] == 1.25 for row in rows))

    def test_cache_expires_and_cannot_be_mutated_by_caller(self):
        with patch.object(etf, '_fetch_etf_batch_quotes', return_value=[{'last_price': 1}]) as fetch:
            with patch.object(etf.time, 'monotonic', return_value=10):
                etf.fetch_etf_batch_quotes()[0]['last_price'] = 99
                self.assertEqual(etf.fetch_etf_batch_quotes()[0]['last_price'], 1)
                self.assertEqual(fetch.call_count, 1)
            with patch.object(etf.time, 'monotonic', return_value=16):
                etf.fetch_etf_batch_quotes()
                self.assertEqual(fetch.call_count, 2)

    def test_failed_quotes_are_not_cached(self):
        with patch.object(etf, '_fetch_etf_batch_quotes', return_value=[{'last_price': 0}]) as fetch:
            etf.fetch_etf_batch_quotes()
            etf.fetch_etf_batch_quotes()
            self.assertEqual(fetch.call_count, 2)

    def test_factor_specific_argument_dispatch(self):
        # Load only the adapter to avoid importing the live trading process.
        tree = ast.parse(Path(__file__).with_name('index.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'strategy_signal')
        from strategy.open_break import strategy_signal
        env = {'Any': object, 'FACTOR_ID': 'chan_factor', '_signal_f1': strategy_signal, '_signal_f26': Mock()}
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<adapter>', 'exec'), env)
        args = dict(open_px=10, high_px=11, low_px=10, last_px=11, session='2026-11-30',
                    buy_trigger=10.5, stop_px=9.5, qty=0, buy_time=None, vs_open_pts=1,
                    hit_buy=True, hit_stop=False, allow_attack=False, cost_px=10,
                    peak_high=11, giveback_ratio=0.5, pullback_pct=0.025, tick=0.01, stop_kind=None)
        self.assertIsInstance(env['strategy_signal'](**args), dict)
        env['FACTOR_ID'] = 'factor26'
        env['strategy_signal'](**args)
        env['_signal_f26'].assert_called_once_with(**args)
