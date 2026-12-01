"""盯盘 HTTP Handler 工厂（逻辑自 index.cmd_watch 内嵌 _Handler 原样迁出）。"""

from __future__ import annotations

import json
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from transport.websocket import ws_accept_key, ws_pack_text


def build_watch_request_handler(
    *,
    root: Path,
    watch_meta_file: Path,
    watch_ui_dist: Path,
    ws_hub: Any,
    snap_lock: Any,
    get_last_snapshot: Callable[[], Any],
    get_strategies_api: Callable[[], Any],
    get_factors_api: Callable[[], Any],
    handle_strategy16b_api: Callable[[str], tuple[int, Any]] | None = None,
    handle_sectors_api: Callable[[str], tuple[int, Any]],
    watch_ui_dist_ready: Callable[[], bool],
    on_paper_reset: Callable[[], Any] | None = None,
    on_front_rendered: Callable[[], bool] | None = None,
    on_selection_load: Callable[[dict], Any] | None = None,
    self_watchlist: Any = None,
) -> type[SimpleHTTPRequestHandler]:
    """返回绑定依赖后的 RequestHandler 类（供 ThreadingHTTPServer 使用）。"""

    class WatchRequestHandler(SimpleHTTPRequestHandler):
        def __init__(self, *a: Any, **kw: Any) -> None:
            super().__init__(*a, directory=str(root), **kw)

        def log_message(self, fmt: str, *log_args: Any) -> None:
            path = getattr(self, "path", "") or ""
            if watch_meta_file.name in path or path.startswith("/api/"):
                return
            if path.split("?", 1)[0] == "/ws":
                return
            super().log_message(fmt, *log_args)

        def _send_cors_if_dev(self) -> None:
            origin = self.headers.get("Origin", "")
            if origin in ("http://127.0.0.1:3000", "http://localhost:3000"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")

        def do_OPTIONS(self) -> None:
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/") or path == f"/{watch_meta_file.name}":
                self.send_response(204)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self._send_cors_if_dev()
                self.end_headers()
                return
            self.send_error(404)

        def end_headers(self) -> None:
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/") or path == f"/{watch_meta_file.name}":
                self._send_cors_if_dev()
            if path in (
                f"/{watch_meta_file.name}",
                "/api/snapshot",
                "/api/shadow/status",
            ):
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Pragma", "no-cache")
            super().end_headers()

        def _send_json(self, data: Any, *, status: int = 200, cache_control: str = "no-store") -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache_control)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                return

        def _wechat_login(self, *, start: bool = False, test: bool = False) -> None:
            # Authentication QR data is only available to our local UI.
            allowed_hosts = {"127.0.0.1", "localhost", "::1"}
            host = urlparse("http://" + self.headers.get("Host", "")).hostname
            origin = self.headers.get("Origin")
            expected = {f"http://{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
            expected.update({"http://127.0.0.1:3000", "http://localhost:3000"})
            if (self.client_address[0] not in allowed_hosts or host not in allowed_hosts
                    or (origin and origin not in expected)
                    or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                self._send_json({"error": "local origin required"}, status=403)
                return
            from wechat_login import login, secondary_login
            slot = (parse_qs(urlparse(self.path).query).get('slot') or ['primary'])[0]
            if slot not in ('primary', 'secondary'):
                self._send_json({'error': '未知微信连接'}, status=400)
                return
            login = secondary_login if slot == 'secondary' else login
            refresh = (parse_qs(urlparse(self.path).query).get('refresh') or ['0'])[0] == '1'
            self._send_json(login.send_test() if test else (login.start(force=True) if refresh else login.start()) if start else login.status())

        def _self_watchlist(self, action="list") -> None:
            origin = self.headers.get('Origin')
            host = urlparse('http://' + self.headers.get('Host', '')).hostname
            allowed = {f'http://{h}:{self.server.server_port}' for h in ('localhost', '127.0.0.1')}
            allowed.update({'http://localhost:3000', 'http://127.0.0.1:3000'})
            if (self.client_address[0] not in ('127.0.0.1', '::1') or host not in ('localhost', '127.0.0.1', '::1')
                    or (origin and origin not in allowed) or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
                self._send_json({'error': '仅允许从本机页面管理自选池'}, status=403)
                return
            if self_watchlist is None:
                self._send_json({'error': '自选池管理暂不可用'}, status=503)
                return
            try:
                if action == 'list':
                    result = self_watchlist.snapshot()
                else:
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= 4096:
                        raise ValueError('请求内容无效')
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body, dict):
                        raise ValueError('请求内容无效')
                    if action == 'preview':
                        result = self_watchlist.preview(body.get('code'))
                    elif action == 'confirm':
                        result = self_watchlist.confirm(body.get('token'))
                    else:
                        result = self_watchlist.remove(body.get('code'))
                self._send_json(result)
            except (ValueError, TypeError, KeyError) as exc:
                self._send_json({'error': str(exc)}, status=400)
            except Exception:
                self._send_json({'error': '行情或数据库暂不可用，请刷新后重试'}, status=503)

        @staticmethod
        def _content_type(path: Path) -> str:
            ext = path.suffix.lower()
            return {
                ".html": "text/html; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml",
                ".json": "application/json; charset=utf-8",
                ".ico": "image/x-icon",
                ".png": "image/png",
                ".woff2": "font/woff2",
            }.get(ext, "application/octet-stream")

        def _serve_path(self, file_path: Path) -> None:
            if not file_path.is_file():
                self.send_error(404, "Not Found")
                return
            data = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", self._content_type(file_path))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _resolve_ui_file(self, path: str) -> Path | None:
            if not watch_ui_dist_ready():
                return None
            rel = path.split("?", 1)[0].lstrip("/") or "index.html"
            candidate = (watch_ui_dist / rel).resolve()
            try:
                candidate.relative_to(watch_ui_dist.resolve())
            except ValueError:
                return None
            if candidate.is_file():
                return candidate
            if candidate.is_dir() and (candidate / "index.html").is_file():
                return candidate / "index.html"
            return None

        def do_HEAD(self) -> None:  # noqa: N802
            self.do_GET()

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split('?', 1)[0] == '/api/self-watchlist':
                self._self_watchlist()
                return
            path = self.path.split("?", 1)[0]
            if path == "/api/review-journal":
                from review_journal import entries
                try:
                    self._send_json({"items": entries()})
                except RuntimeError:
                    self._send_json({"error": "数据库暂不可用，请稍后重试"}, status=503)
                return
            if path == "/api/trading-plans":
                self._send_json({"items": []})
                return
            if path == "/api/project-todos":
                self._send_json({"items": []})
                return
            if path == '/api/strategy3/scan':
                self._send_json({"error": "策略3已下线"}, status=404)
                return
            if path == "/api/wechat/login":
                self._wechat_login()
                return
            if path in ("/api/condition-buy/report", "/api/condition-buy/report.csv"):
                from condition_order_report import comparison_report, comparison_csv

                with snap_lock:
                    report = comparison_report(get_last_snapshot())
                if path.endswith(".csv"):
                    if not report["ready"]:
                        self._send_json(report, status=503)
                        return
                    body = comparison_csv(report)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="strategy16-{report["session"]}.csv"')
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self._send_json(report)
                return
            if path == "/ws":
                self._handle_ws_upgrade()
                return
            if path == "/api/shadow/status":
                try:
                    from transport.shadow_status import shadow_status_payload

                    self._send_json(shadow_status_payload())
                except Exception as exc:  # noqa: BLE001
                    self._send_json(
                        {"error": "shadow status unavailable", "detail": type(exc).__name__},
                        status=500,
                    )
                return
            if path == "/api/stock/profile":
                qs = parse_qs(urlparse(self.path).query)
                raw = (qs.get("code") or [""])[0]
                try:
                    from stock_profile import _has_valuation, get_stock_profile, normalize_stock_code

                    code = normalize_stock_code(raw)
                    if not code:
                        self._send_json({"error": "invalid code"}, status=400)
                        return
                    profile_data = get_stock_profile(code)
                    cc = (
                        "private, max-age=60"
                        if _has_valuation(profile_data)
                        else "no-cache, no-store, must-revalidate"
                    )
                    self._send_json(
                        profile_data,
                        cache_control=cc,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._send_json(
                        {"error": "profile unavailable", "detail": type(exc).__name__},
                        status=500,
                    )
                return
            if path == "/api/etf/list":
                try:
                    from etf_universe import fetch_etf_batch_quotes

                    self._send_json(fetch_etf_batch_quotes())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "etf list unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/etf/momentum":
                try:
                    from etf_momentum import compute_rotation_analytics

                    self._send_json(compute_rotation_analytics())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "etf momentum unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/etf/phased-buy/plans":
                try:
                    from etf_phased_buy import get_phased_buy_manager

                    self._send_json(get_phased_buy_manager().get_all_plans())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "phased buy plans unavailable", "detail": str(exc)}, status=500)
                return
            if path.startswith("/api/sectors/"):
                self._send_json({"error": "板块轮动模块已下线"}, status=404)
                return
            if path == "/api/strategy16b/select" and handle_strategy16b_api is not None:
                status, data = handle_strategy16b_api(self.path)
                self._send_json(data, status=status)
                return
            if path == "/api/holdings/monthly-index":
                try:
                    from monthly_index import monthly_index
                    params = parse_qs(urlparse(self.path).query)
                    self._send_json(monthly_index(params['year'][0], params['month'][0]))
                except Exception:
                    self._send_json({"error": "上证指数读取失败"}, status=503)
                return
            if path == "/api/holdings/returns-calendar":
                # ETF 专项新阶段：收益日历清空
                self._send_json([])
                return
            if path.startswith("/api/strategy16b/groups") or path.startswith("/api/strategy16b/replay/"):
                try:
                    from selection_groups import backend, replay_status
                    if path.startswith("/api/strategy16b/replay/"):
                        data = replay_status(path.rsplit("/", 1)[-1])
                    else:
                        endpoint = "selection-groups" + path[len("/api/strategy16b/groups"):]
                        query = urlparse(self.path).query
                        data = backend(endpoint + ("?" + query if query else ""))
                    self._send_json(data)
                except Exception:
                    self._send_json({"error": "数据库读取失败"}, status=503)
                return
            if path == "/api/strategies":
                self._send_json(get_strategies_api())
                return
            if path == "/api/factors":
                self._send_json(get_factors_api())
                return
            if path == "/api/strategy1/selection":
                from holdingStocks.strategy1_selection import status
                self._send_json(status())
                return
            if path == "/api/strategy1/backtest":
                try:
                    from strategy1_backtest_service import Strategy1BacktestManager

                    self._send_json(Strategy1BacktestManager.get_status())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "backtest status unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/strategy35/timing-state":
                try:
                    from strategy35_watch import get_strategy35_timing_payload

                    self._send_json(get_strategy35_timing_payload(
                        force_refresh=(parse_qs(urlparse(self.path).query).get("refresh") == ["1"])))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "timing state unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/strategy36/timing-state":
                try:
                    from strategy36_watch import get_strategy36_timing_payload

                    self._send_json(get_strategy36_timing_payload(
                        force_refresh=(parse_qs(urlparse(self.path).query).get("refresh") == ["1"])))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "tech timing state unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/strategy37/payload":
                try:
                    from strategy37_watch import get_strategy37_watch_payload

                    self._send_json(get_strategy37_watch_payload())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy37 payload unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/strategy2/payload":
                try:
                    from strategy2_watch import get_strategy2_watch_payload

                    self._send_json(get_strategy2_watch_payload())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy2 payload unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/national-team/etf-holdings":
                try:
                    from national_team_etf import get_national_team_etf_payload

                    force = parse_qs(urlparse(self.path).query).get("refresh") == ["1"]
                    self._send_json(get_national_team_etf_payload(force_refresh=force))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "national team etf payload unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/market-sources/health":
                try:
                    from holdingStocks.market_http import get_host_health
                except ImportError:
                    from market_http import get_host_health
                self._send_json(get_host_health())
                return

            if path == "/api/strategy2/scan":
                try:
                    from strategy2_watch import MANAGER

                    self._send_json(MANAGER.get_status())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy2 scan status unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chart":
                try:
                    from strategy2_watch import get_strategy2_chart_data

                    query = parse_qs(urlparse(self.path).query)
                    code = str(query.get("code", [""])[0])
                    name = str(query.get("name", [""])[0])
                    is_sector = str(query.get("is_sector", ["false"])[0]).lower() in ("true", "1")
                    self._send_json(get_strategy2_chart_data(code, name, is_sector))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy2 chart unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/sectors":
                try:
                    from strategy2_watch import CORE_SECTORS

                    self._send_json({"sectors": CORE_SECTORS})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy2 sectors unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chan-analysis":
                try:
                    from strategy2_watch import get_chan_analysis_chart_data

                    query = parse_qs(urlparse(self.path).query)
                    symbol = str(query.get("symbol", [""])[0] or query.get("code", [""])[0])
                    period = str(query.get("period", ["daily"])[0])
                    self._send_json(get_chan_analysis_chart_data(symbol, period))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "chan analysis unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/stock-quote":
                try:
                    from strategy2_watch import fetch_tx_quote_summary, parse_chan_symbol

                    query = parse_qs(urlparse(self.path).query)
                    q = str(query.get("query", [""])[0] or query.get("code", [""])[0])
                    symbol, market, code = parse_chan_symbol(q)
                    quote = fetch_tx_quote_summary(symbol)
                    self._send_json({"status": "ok", **quote})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "stock quote unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chan-pool":
                try:
                    from chan_signal_monitor import load_chan_pool

                    pool, from_default = load_chan_pool()
                    self._send_json({"status": "ok", "pool": pool, "from_default": from_default})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "chan pool unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chan-monitor/status":
                try:
                    from chan_signal_monitor import (
                        ALL_MONITOR_PERIODS,
                        ALL_SIGNAL_TYPES,
                        get_chan_signal_monitor,
                        load_monitor_config,
                    )

                    mon = get_chan_signal_monitor()
                    if mon is None:
                        cfg = load_monitor_config()
                        self._send_json({
                            "status": "ok",
                            "running": False,
                            "periods": cfg["periods"],
                            "signal_types": cfg["signal_types"],
                            "available_periods": list(ALL_MONITOR_PERIODS),
                            "available_signal_types": list(ALL_SIGNAL_TYPES),
                        })
                    else:
                        self._send_json({"status": "ok", **mon.status()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "chan monitor status unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chan-monitor/config":
                try:
                    from chan_signal_monitor import load_monitor_config

                    self._send_json({"status": "ok", **load_monitor_config()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "chan monitor config unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chan-stock/pool":
                try:
                    from chan_stock_screener import load_chan_stock_pool

                    pool, from_default = load_chan_stock_pool()
                    self._send_json({"status": "ok", "pool": pool, "from_default": from_default})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "chan stock pool unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/chan-stock/screen":
                try:
                    from chan_stock_screener import ChanStockScreenManager

                    self._send_json(ChanStockScreenManager.get_status())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "chan stock screen unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy38/payload":
                try:
                    from strategy38_watch import get_strategy38_watch_payload

                    self._send_json(get_strategy38_watch_payload())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 payload unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy38/scan":
                try:
                    from strategy.strategies.strategy38.scanner import Strategy38ScanManager

                    self._send_json(Strategy38ScanManager.get_status())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 scan status unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy3/backtest":
                try:
                    from strategy3_backtest_service import Strategy3BacktestManager

                    self._send_json(Strategy3BacktestManager.get_status())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy3 backtest status unavailable", "detail": str(exc)}, status=500)
                return

            if path in ("/api/strategy38/backtest", "/api/strategy38/backtest/status"):
                try:
                    from strategy38_backtest_service import Strategy38BacktestManager

                    self._send_json(Strategy38BacktestManager.get_status())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 backtest status unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy38/screen-today":
                try:
                    from strategy38_backtest_service import Strategy38BacktestManager

                    query = parse_qs(urlparse(self.path).query)
                    opts = {k: v[0] for k, v in query.items()}
                    self._send_json(Strategy38BacktestManager.screen_today(opts))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 screen today unavailable", "detail": str(exc)}, status=500)
                return

            if path == "/api/trades":
                from trade_ledger import api_trades_payload
                try:
                    status, payload = api_trades_payload(self.path)
                    self._send_json(payload, status=status)
                except Exception:
                    self._send_json({"error": "database trade ledger unavailable"}, status=503)
                return
            if path == "/api/market-radar":
                from market_radar import SERVICE
                self._send_json(SERVICE.get(force=(parse_qs(urlparse(self.path).query).get('refresh') == ['1'])))
                return
            if path == "/api/limit-down/backtest":
                try:
                    from limit_down_service import get_limit_down_backtest_report
                    query = parse_qs(urlparse(self.path).query)
                    timeframe = (query.get("timeframe") or ["since_2023"])[0]
                    self._send_json(get_limit_down_backtest_report(timeframe=timeframe))
                except Exception as exc:
                    self._send_json({"error": "limit down backtest unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/limit-down/stock-history":
                try:
                    from limit_down_service import get_single_stock_history_backtest
                    query = parse_qs(urlparse(self.path).query)
                    code = (query.get("code") or query.get("symbol") or [""])[0]
                    self._send_json(get_single_stock_history_backtest(code))
                except Exception as exc:
                    self._send_json({"error": "stock limit down history unavailable", "detail": str(exc)}, status=500)
                return
            if path == "/api/holdings/state":
                try:
                    from database_holdings import request_state
                    self._send_json(request_state())
                except Exception:
                    self._send_json({"error": "database holdings unavailable"}, status=503)
                return
            if path in ("/api/holdings/history", "/api/holdings/closed"):
                try:
                    import os
                    from urllib.request import urlopen
                    base=os.environ.get("PAPER_BACKEND_URL","http://127.0.0.1:8080").rstrip("/")
                    endpoint="account-snapshots" if path.endswith("history") else "closed"
                    query=urlparse(self.path).query
                    with urlopen(base+"/api/paper/"+endpoint+("?"+query if query else ""),timeout=5) as response:
                        self._send_json(json.load(response))
                except Exception:
                    self._send_json({"error":"account history unavailable"},status=503)
                return
            if path == "/api/accounts":
                try:
                    from account_manager import list_accounts_summary, get_active_account_id
                    # 持仓盯盘只保留单一账户
                    accounts = list_accounts_summary()[:1]
                    self._send_json({
                        "accounts": accounts,
                        "active_account_id": get_active_account_id(),
                    })
                except Exception as exc:
                    self._send_json({"error": f"获取账户列表失败: {exc}"}, status=500)
                return
            if path in ("/api/snapshot", f"/{watch_meta_file.name}"):
                with snap_lock:
                    snap = get_last_snapshot()
                if snap is None:
                    try:
                        from database_holdings import database_enabled

                        if database_enabled():
                            from runtime_documents import read_document

                            _rev, snap = read_document("watch_snapshot")
                        elif watch_meta_file.is_file():
                            snap = json.loads(watch_meta_file.read_text(encoding="utf-8"))
                    except (OSError, TypeError, ValueError, json.JSONDecodeError, RuntimeError):
                        snap = None
                if snap is None:
                    self._send_json({"error": "snapshot unavailable"}, status=503)
                    return

                try:
                    from account_manager import (
                        list_accounts_summary,
                        get_active_account_id,
                        get_account_holdings_data,
                        DEFAULT_ACCOUNT_ID,
                    )
                    query = parse_qs(urlparse(self.path).query)
                    req_aid = (query.get("account_id") or [""])[0] or get_active_account_id()
                    accounts_summary = list_accounts_summary()
                    snap = dict(snap)
                    snap["accounts"] = accounts_summary
                    snap["active_account_id"] = req_aid

                    # 如果请求的是非默认子账户，装载其专属持仓与资产视图
                    if req_aid != DEFAULT_ACCOUNT_ID:
                        sub_h = get_account_holdings_data(req_aid)
                        curr_acc = next((a for a in accounts_summary if a["id"] == req_aid), None)
                        init_cap = float((curr_acc or {}).get("initial_capital", 100000.0))
                        sub_cash = float(sub_h.get("account_cash", init_cap))

                        # 将子账户 positions 转换为前端展示格式
                        sub_holdings_list = []
                        total_mv = 0.0
                        total_day_pnl = 0.0
                        total_float_pnl = 0.0
                        for code, pos in (sub_h.get("positions") or {}).items():
                            if not isinstance(pos, dict):
                                continue
                            qty = int(pos.get("qty") or 0)
                            if qty <= 0:
                                continue
                            cost = float(pos.get("cost") or 0.0)
                            name = pos.get("name") or code
                            # 尝试获取现价
                            price = cost
                            if isinstance(snap.get("holdings"), list):
                                for def_h in snap["holdings"]:
                                    if def_h.get("代码") == code and def_h.get("现价"):
                                        price = float(def_h["现价"])
                                        break
                            mv = qty * price
                            fpnl = (price - cost) * qty
                            fpnl_pct = round(((price - cost) / cost * 100), 2) if cost > 0 else 0.0
                            total_mv += mv
                            total_float_pnl += fpnl
                            sub_holdings_list.append({
                                "代码": code,
                                "名称": name,
                                "市场": pos.get("market") or "深证" if code.startswith(("0", "3")) else "上证",
                                "持仓": qty,
                                "可用": int(pos.get("available") or qty),
                                "成本": cost,
                                "现价": price,
                                "市值": mv,
                                "浮盈": fpnl,
                                "浮盈%": fpnl_pct,
                                "当日盈亏": fpnl,
                                "当日盈亏%": fpnl_pct,
                                "买入时间": pos.get("buy_time") or "-",
                                "持仓状态": "已经买入",
                                "已实现": False,
                                "置顶": False,
                                "bgClass": "status-hold",
                            })

                        sub_total = sub_cash + total_mv
                        snap["holdings"] = sub_holdings_list
                        snap["closedHoldings"] = sub_h.get("closed_today") or []
                        snap["account"] = {
                            "accountTotal": round(sub_total, 2),
                            "availableCash": round(sub_cash, 2),
                            "marketValue": round(total_mv, 2),
                            "paperEquityBase": round(init_cap, 2),
                            "totalPnl": round(sub_total - init_cap, 2),
                            "totalPnlPct": round(((sub_total - init_cap) / init_cap * 100), 2) if init_cap > 0 else 0.0,
                            "dayPnl": round(total_day_pnl, 2),
                            "dayPnlPct": 0.0,
                            "positionPct": round((total_mv / sub_total * 100), 1) if sub_total > 0 else 0.0,
                            "mountedStrategies": (curr_acc or {}).get("mounted_strategies", []),
                            "accountType": (curr_acc or {}).get("type", "short_term"),
                            "accountName": (curr_acc or {}).get("name", "子账户"),
                        }
                except Exception as exc:
                    print(f"[HTTP] 组装多账户快照失败: {exc}")

                self._send_json(snap)
                return

            if path.startswith("/api/"):
                self._send_json({"error": "not_found", "message": f"API endpoint not found: {path}"}, status=404)
                return

            ui_file = self._resolve_ui_file(path)
            if ui_file is not None:
                self._serve_path(ui_file)
                return
            if watch_ui_dist_ready() and path != f"/{watch_meta_file.name}":
                self._serve_path(watch_ui_dist / "index.html")
                return
            self.send_error(404, "Not Found")

        def do_POST(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] == "/api/etf/phased-buy/plans":
                try:
                    from etf_phased_buy import get_phased_buy_manager
                    length = int(self.headers.get('Content-Length', '0'))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    res = get_phased_buy_manager().create_or_update_plan(payload)
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=500)
                return
            if self.path.split("?", 1)[0] == "/api/etf/phased-buy/plans/toggle":
                try:
                    from etf_phased_buy import get_phased_buy_manager
                    length = int(self.headers.get('Content-Length', '0'))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    plan_id = payload.get("plan_id")
                    res = get_phased_buy_manager().toggle_status(plan_id)
                    if res:
                        self._send_json(res)
                    else:
                        self._send_json({"error": "plan not found"}, status=404)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=500)
                return
            watch_action = {'/api/self-watchlist/preview': 'preview', '/api/self-watchlist/confirm': 'confirm',
                            '/api/self-watchlist/remove': 'remove'}.get(self.path.split('?', 1)[0])
            if watch_action:
                self._self_watchlist(watch_action)
                return
            if self.path.split("?", 1)[0] == "/api/review-journal":
                if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    self._send_json({'error': '禁止跨站写入'}, status=403)
                    return
                try:
                    from review_journal import save
                    length = int(self.headers.get('Content-Length', '0'))
                    if length <= 0 or length > 65000000:
                        raise ValueError('上传内容过大')
                    self._send_json(save(json.loads(self.rfile.read(length))))
                except RuntimeError:
                    self._send_json({"error": "数据库保存失败或发生并发修改，请重试"}, status=503)
                except (ValueError, TypeError, KeyError) as exc:
                    self._send_json({'error': str(exc)}, status=400)
                return
            if self.path.split("?", 1)[0] == "/api/trading-plans":
                if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    self._send_json({'error': '禁止跨站写入'}, status=403)
                    return
                try:
                    from trading_plans import save_plan
                    length = int(self.headers.get('Content-Length', '0'))
                    if length <= 0 or length > 10000000:
                        raise ValueError('上传内容过大')
                    self._send_json(save_plan(json.loads(self.rfile.read(length))))
                except (ValueError, TypeError, KeyError) as exc:
                    self._send_json({'error': str(exc)}, status=400)
                except Exception as exc:
                    self._send_json({'error': str(exc)}, status=500)
                return
            if self.path.split("?", 1)[0] == "/api/project-todos":
                if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    self._send_json({'error': '禁止跨站写入'}, status=403)
                    return
                try:
                    from project_todos import save_todo
                    length = int(self.headers.get('Content-Length', '0'))
                    if length <= 0 or length > 10000000:
                        raise ValueError('上传内容过大')
                    self._send_json(save_todo(json.loads(self.rfile.read(length))))
                except (ValueError, TypeError, KeyError) as exc:
                    self._send_json({'error': str(exc)}, status=400)
                except Exception as exc:
                    self._send_json({'error': str(exc)}, status=500)
                return
            if self.path.split('?',1)[0]=='/api/strategy3/scan':
                host=urlparse('http://'+self.headers.get('Host','')).hostname
                origin=self.headers.get('Origin')
                allowed={f'http://{h}:{self.server.server_port}' for h in ('localhost','127.0.0.1')}
                allowed.update({'http://localhost:3000','http://127.0.0.1:3000'})
                if self.client_address[0] not in ('127.0.0.1','::1') or host not in ('localhost','127.0.0.1','::1') or (origin and origin not in allowed) or self.headers.get('Sec-Fetch-Site')=='cross-site':
                    self._send_json({'error':'local origin required'},status=403);return
                from strategy.strategies.strategy3.manual_scan import start
                self._send_json(dict(job=start()),status=202)
                return
            if self.path.split("?", 1)[0] == "/api/strategy2/chan-pool":
                if self.headers.get("Sec-Fetch-Site") == "cross-site":
                    self._send_json({"error": "禁止跨站写入"}, status=403)
                    return
                try:
                    from chan_signal_monitor import save_chan_pool

                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 1_000_000:
                        raise ValueError("Invalid payload size")
                    payload = json.loads(self.rfile.read(length))
                    items = payload.get("pool") if isinstance(payload, dict) else payload
                    saved = save_chan_pool(items)
                    self._send_json({"status": "ok", "pool": saved})
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                return

            if self.path.split("?", 1)[0] == "/api/strategy2/chan-monitor/scan":
                try:
                    from chan_signal_monitor import get_chan_signal_monitor

                    mon = get_chan_signal_monitor()
                    if mon is None:
                        self._send_json({"error": "monitor not started"}, status=503)
                    else:
                        self._send_json({"status": "ok", **mon.scan_once(allow_notify=True)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                return

            if self.path.split("?", 1)[0] == "/api/strategy2/chan-monitor/test":
                try:
                    from chan_signal_monitor import get_chan_signal_monitor

                    mon = get_chan_signal_monitor()
                    if mon is None:
                        self._send_json({"error": "monitor not started"}, status=503)
                        return
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    ok, detail = mon.send_test_push(
                        symbol=(payload or {}).get("symbol"),
                        period=str((payload or {}).get("period") or "daily"),
                    )
                    self._send_json({"status": "ok" if ok else "disabled", "ok": ok, "detail": detail})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                return

            if self.path.split("?", 1)[0] == "/api/strategy2/chan-monitor/config":
                if self.headers.get("Sec-Fetch-Site") == "cross-site":
                    self._send_json({"error": "禁止跨站写入"}, status=403)
                    return
                try:
                    from chan_signal_monitor import save_monitor_config

                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 100_000:
                        raise ValueError("Invalid payload size")
                    payload = json.loads(self.rfile.read(length))
                    saved = save_monitor_config(payload)
                    self._send_json({"status": "ok", **saved})
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                return

            if self.path.split("?", 1)[0] == "/api/strategy2/chan-stock/pool":
                if self.headers.get("Sec-Fetch-Site") == "cross-site":
                    self._send_json({"error": "禁止跨站写入"}, status=403)
                    return
                try:
                    from chan_stock_screener import save_chan_stock_pool

                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 1_000_000:
                        raise ValueError("Invalid payload size")
                    payload = json.loads(self.rfile.read(length))
                    items = payload.get("pool") if isinstance(payload, dict) else payload
                    saved = save_chan_stock_pool(items)
                    self._send_json({"status": "ok", "pool": saved})
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                return

            if self.path.split("?", 1)[0] == "/api/strategy2/chan-stock/screen":
                if self.headers.get("Sec-Fetch-Site") == "cross-site":
                    self._send_json({"error": "禁止跨站写入"}, status=403)
                    return
                try:
                    from chan_stock_screener import ChanStockScreenManager

                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    self._send_json(ChanStockScreenManager.start_screen(payload), status=202)
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": str(exc)}, status=500)
                return

            if self.path.split("?", 1)[0] == "/api/wechat/test":
                self._wechat_login(test=True)
                return
            if self.path.split("?", 1)[0] == "/api/wechat/login":
                self._wechat_login(start=True)
                return
            if self.path.split("?", 1)[0] == "/api/front-rendered":
                ready = bool(on_front_rendered and on_front_rendered())
                self._send_json({"ready": ready}, status=200 if ready else 503)
                return
            path = self.path.split("?", 1)[0]
            if path in ("/api/strategy16b/groups", "/api/strategy16b/replay", "/api/strategy16b/activate", "/api/strategy16b/groups/default"):
                try:
                    from selection_groups import backend, start_replay
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 1000000:
                        self._send_json({"error": "Invalid request size"}, status=400)
                        return
                    body = json.loads(self.rfile.read(length))
                    if path.endswith("groups/default"):
                        data = backend("selection-groups/default", body)
                    elif path.endswith("activate"):
                        group_id = str(__import__('uuid').UUID(body["groupId"]))
                        data = json.loads(backend("selection-groups/" + group_id)["payload"])
                        if on_selection_load is None:
                            raise ValueError("选股载入不可用")
                        loaded = on_selection_load(data)
                        if isinstance(loaded, dict):
                            data = loaded
                    else:
                        data = backend("selection-groups", body) if path.endswith("groups") else start_replay(str(__import__('uuid').UUID(body["groupId"])))
                    self._send_json(data)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                except Exception:
                    self._send_json({"error": "数据库保存或回测启动失败"}, status=503)
                return
            if path in ("/api/strategy1/selection/run", "/api/strategy1/selection/save"):
                if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    self._send_json({'error': '禁止跨站写入'}, status=403)
                    return
                try:
                    from holdingStocks.strategy1_selection import start, save
                    length = int(self.headers.get('Content-Length', '0'))
                    if length <= 0 or length > 4096:
                        raise ValueError('请求内容无效')
                    body = json.loads(self.rfile.read(length))
                    self._send_json(start(body.get('indices')) if path.endswith('/run') else save(body.get('draft_id')))
                except (ValueError, TypeError, AttributeError) as exc:
                    self._send_json({'error': str(exc)}, status=400)
                except Exception:
                    self._send_json({'error': '选股操作失败，请重试'}, status=500)
                return
            if path == "/api/strategy1/backtest":
                try:
                    from strategy1_backtest_service import Strategy1BacktestManager

                    self._send_json(Strategy1BacktestManager.trigger_backtest())
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "backtest trigger failed", "detail": str(exc)}, status=500)
                return
            if path == "/api/strategy3/backtest":
                try:
                    from strategy3_backtest_service import Strategy3BacktestManager

                    length = int(self.headers.get("content-length", 0))
                    body = json.loads(self.rfile.read(length)) if length > 0 else {}
                    self._send_json(Strategy3BacktestManager.trigger_backtest(body))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy3 backtest trigger failed", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/scan":
                try:
                    from strategy2_watch import MANAGER

                    length = int(self.headers.get("content-length", 0))
                    body = json.loads(self.rfile.read(length)) if length > 0 else {}
                    scope = str(body.get("scope", "sectors"))
                    target_concept = str(body.get("target_concept", ""))
                    subset = body.get("symbol_subset")
                    MANAGER.run_scan_async(scope=scope, target_concept=target_concept, symbol_subset=subset)
                    self._send_json({"status": "scanning", "scope": scope, "target_concept": target_concept})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy2 scan trigger failed", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy2/backtest":
                try:
                    from strategy2_watch import run_strategy2_backtest

                    length = int(self.headers.get("content-length", 0))
                    body = json.loads(self.rfile.read(length)) if length > 0 else {}
                    self._send_json(run_strategy2_backtest(body))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy2 backtest failed", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy38/backtest":
                try:
                    from strategy38_backtest_service import Strategy38BacktestManager

                    length = int(self.headers.get("content-length", 0))
                    body = json.loads(self.rfile.read(length)) if length > 0 else {}
                    self._send_json(Strategy38BacktestManager.trigger_backtest(body))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 backtest trigger failed", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy38/screen-today":
                try:
                    from strategy38_backtest_service import Strategy38BacktestManager

                    length = int(self.headers.get("content-length", 0))
                    body = json.loads(self.rfile.read(length)) if length > 0 else {}
                    self._send_json(Strategy38BacktestManager.screen_today(body))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 screen today failed", "detail": str(exc)}, status=500)
                return

            if path == "/api/strategy38/scan":
                try:
                    from strategy.strategies.strategy38.scanner import Strategy38ScanManager

                    length = int(self.headers.get("content-length", 0))
                    body = json.loads(self.rfile.read(length)) if length > 0 else {}
                    self._send_json(Strategy38ScanManager.trigger_scan(body))
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"error": "strategy38 scan trigger failed", "detail": str(exc)}, status=500)
                return
            if path == "/api/holdings/reset":
                if on_paper_reset is None:
                    self._send_json({"error": "reset unavailable"}, status=503)
                    return
                try:
                    self._send_json(on_paper_reset() or {"ok": True})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(
                        {"error": "reset failed", "detail": type(exc).__name__},
                        status=500,
                    )
                return
            if path == "/api/accounts":
                self._send_json({"error": "持仓盯盘只保留单一主账户，已禁用新建添加账户功能"}, status=403)
                return
            if path == "/api/accounts/switch":
                try:
                    from account_manager import set_active_account_id
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    aid = payload.get("account_id") or ""
                    res = set_active_account_id(aid)
                    self._send_json({"status": "success", "active_account_id": res})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return
            if path == "/api/accounts/update":
                try:
                    from account_manager import update_account
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    aid = payload.get("account_id") or ""
                    res = update_account(aid, payload)
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return
            if path == "/api/accounts/delete":
                try:
                    from account_manager import delete_account
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    aid = payload.get("account_id") or ""
                    res = delete_account(aid)
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return
            self.send_error(404, "Not Found")

        def do_DELETE(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/etf/phased-buy/plans/"):
                try:
                    from etf_phased_buy import get_phased_buy_manager

                    plan_id = path.replace("/api/etf/phased-buy/plans/", "").strip()
                    ok = get_phased_buy_manager().delete_plan(plan_id)
                    self._send_json({"ok": ok})
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=500)
                return
            if path.startswith("/api/accounts/"):
                aid = path.replace("/api/accounts/", "").strip()
                try:
                    from account_manager import delete_account
                    res = delete_account(aid)
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return
            self.send_error(404, "Not Found")

        def _handle_ws_upgrade(self) -> None:
            key = self.headers.get("Sec-WebSocket-Key")
            if not key:
                self.send_error(400, "Missing Sec-WebSocket-Key")
                return
            if (self.headers.get("Upgrade") or "").lower() != "websocket":
                self.send_error(400, "Expected Upgrade: websocket")
                return
            accept = ws_accept_key(key)
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            try:
                self.wfile.flush()
            except Exception:  # noqa: BLE001
                pass
            snap = None
            with snap_lock:
                snap = get_last_snapshot()
            if snap is not None:
                try:
                    self.connection.sendall(
                        ws_pack_text(json.dumps(snap, ensure_ascii=False))
                    )
                except OSError:
                    pass
            self.close_connection = True
            ws_hub.serve_client(self.connection)

    return WatchRequestHandler
