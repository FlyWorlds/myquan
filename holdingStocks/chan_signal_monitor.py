"""Monitor Chan2 ETF watchlist (30m + daily) and push new buy/sell signals to WeChat."""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable

DEFAULT_CHAN_ETF_POOL: list[dict[str, str]] = [
    {"symbol": "sh510300", "code": "510300", "name": "沪深300ETF"},
    {"symbol": "sh510500", "code": "510500", "name": "中证500ETF"},
    {"symbol": "sz159915", "code": "159915", "name": "创业板ETF"},
    {"symbol": "sh588000", "code": "588000", "name": "科创50ETF"},
    {"symbol": "sh512480", "code": "512480", "name": "半导体ETF"},
    {"symbol": "sh512880", "code": "512880", "name": "证券ETF"},
    {"symbol": "sh512010", "code": "512010", "name": "医药ETF"},
    {"symbol": "sh518880", "code": "518880", "name": "黄金ETF"},
    {"symbol": "sh513130", "code": "513130", "name": "恒生科技ETF"},
    {"symbol": "sh513100", "code": "513100", "name": "纳指ETF"},
]

ALL_MONITOR_PERIODS: tuple[str, ...] = ("intraday", "30m", "daily")
MONITOR_PERIODS: tuple[str, str] = ("30m", "daily")
ALL_SIGNAL_TYPES: tuple[str, ...] = ("buy1", "buy2", "buy3", "sell1", "sell2", "sell3")
POOL_DOC_KEY = "chan_etf_pool"
STATE_DOC_KEY = "chan_signal_alert_state"
CONFIG_DOC_KEY = "chan_signal_push_config"
_MAX_NOTIFIED_HISTORY = 500
_MAX_RECENT_ALERTS = 30

_STATE_LOCK = threading.RLock()
_POOL_CACHE: list[dict[str, str]] | None = None
_STATE_CACHE: dict[str, Any] | None = None
_CONFIG_CACHE: dict[str, list[str]] | None = None


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _database_documents() -> bool:
    return os.environ.get("HOLDINGS_STORAGE", "database") == "database"


def _period_label(period: str) -> str:
    return "日线" if period == "daily" else "30分钟" if period == "30m" else "5分钟"


def normalize_chan_pool(items: Any) -> list[dict[str, Any]]:
    """Normalize user ETF pool entries, keeping order, monitored flag, and deduplicating by symbol."""
    from strategy2_watch import parse_chan_symbol

    if not isinstance(items, list):
        return [{**item, "monitored": True} for item in DEFAULT_CHAN_ETF_POOL]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        if isinstance(raw, dict):
            query = str(raw.get("symbol") or raw.get("code") or raw.get("name") or "").strip()
            name_hint = str(raw.get("name") or "").strip()
            monitored = True if raw.get("monitored") is None else bool(raw.get("monitored"))
        else:
            query = str(raw or "").strip()
            name_hint = ""
            monitored = True
        if not query:
            continue
        symbol, _market, code = parse_chan_symbol(query)
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        out.append({"symbol": symbol, "code": code, "name": name_hint or code, "monitored": monitored})
    return out


def load_chan_pool() -> tuple[list[dict[str, Any]], bool]:
    """Return (pool, from_default) from runtime_documents or in-memory fallback."""
    global _POOL_CACHE
    with _STATE_LOCK:
        if _database_documents():
            try:
                from runtime_documents import read_document

                rev, payload = read_document(POOL_DOC_KEY)
                if rev > 0 and isinstance(payload, dict) and isinstance(payload.get("items"), list):
                    normalized = normalize_chan_pool(payload["items"])
                    if normalized:
                        _POOL_CACHE = normalized
                        return [dict(x) for x in normalized], False
            except Exception:
                pass
        if _POOL_CACHE:
            return [dict(x) for x in _POOL_CACHE], False
        return [{**item, "monitored": True} for item in DEFAULT_CHAN_ETF_POOL], True


def save_chan_pool(items: Any) -> list[dict[str, Any]]:
    """Persist normalized ETF pool and wake the background monitor."""
    global _POOL_CACHE
    prev_pool, _ = load_chan_pool()
    prev_monitored = {x["symbol"]: bool(x.get("monitored", True)) for x in prev_pool}
    normalized = normalize_chan_pool(items)
    if not normalized:
        raise ValueError("关注持仓池不能为空")
    with _STATE_LOCK:
        _POOL_CACHE = normalized
        re_enabled = [
            x["symbol"]
            for x in normalized
            if bool(x.get("monitored", True)) and prev_monitored.get(x["symbol"]) is False
        ]
        if re_enabled:
            state = _load_alert_state()
            baselines = state.get("baselines") or {}
            dirty = False
            for sym in re_enabled:
                for p in ALL_MONITOR_PERIODS:
                    if baselines.pop(f"{sym}|{p}", None) is not None:
                        dirty = True
            if dirty:
                _save_alert_state(state)
        if _database_documents():
            from runtime_documents import write_merging

            write_merging(POOL_DOC_KEY, {"items": normalized, "updated_at": _now_str()})
    if _MONITOR_SINGLETON is not None:
        _MONITOR_SINGLETON.wake()
    return [dict(x) for x in normalized]


def _default_alert_state() -> dict[str, Any]:
    return {"baselines": {}, "notified": {}, "recent_alerts": []}


def _load_alert_state() -> dict[str, Any]:
    global _STATE_CACHE
    with _STATE_LOCK:
        if _STATE_CACHE is not None:
            return _STATE_CACHE
        if _database_documents():
            try:
                from runtime_documents import read_document

                rev, payload = read_document(STATE_DOC_KEY)
                if rev > 0 and isinstance(payload, dict):
                    state = {
                        "baselines": dict(payload.get("baselines") or {}),
                        "notified": dict(payload.get("notified") or {}),
                        "recent_alerts": list(payload.get("recent_alerts") or [])[-_MAX_RECENT_ALERTS:],
                    }
                    _STATE_CACHE = state
                    return state
            except Exception:
                pass
        _STATE_CACHE = _default_alert_state()
        return _STATE_CACHE


def _save_alert_state(state: dict[str, Any]) -> None:
    global _STATE_CACHE
    with _STATE_LOCK:
        notified = state.get("notified") or {}
        if len(notified) > _MAX_NOTIFIED_HISTORY:
            trimmed = dict(sorted(notified.items(), key=lambda kv: str(kv[1]))[-_MAX_NOTIFIED_HISTORY:])
            state["notified"] = trimmed
        state["recent_alerts"] = list(state.get("recent_alerts") or [])[-_MAX_RECENT_ALERTS:]
        _STATE_CACHE = state
        if _database_documents():
            try:
                from runtime_documents import write_merging

                write_merging(STATE_DOC_KEY, state)
            except Exception as exc:
                print(f"[{_now_str()}] [CHAN_MONITOR] 保存状态失败: {exc}")


_PERIOD_ALIASES = {
    "intraday": "intraday",
    "5m": "intraday",
    "m5": "intraday",
    "5分钟": "intraday",
    "30m": "30m",
    "m30": "30m",
    "30分钟": "30m",
    "daily": "daily",
    "1d": "daily",
    "day": "daily",
    "日k": "daily",
    "日线": "daily",
}

_SIGNAL_ALIASES: dict[str, tuple[str, ...]] = {
    "buy1": ("buy1",),
    "1买": ("buy1",),
    "买1": ("buy1",),
    "buy2": ("buy2",),
    "2买": ("buy2",),
    "买2": ("buy2",),
    "buy3": ("buy3",),
    "3买": ("buy3",),
    "买3": ("buy3",),
    "sell1": ("sell1",),
    "1卖": ("sell1",),
    "卖1": ("sell1",),
    "sell2": ("sell2",),
    "2卖": ("sell2",),
    "卖2": ("sell2",),
    "sell3": ("sell3",),
    "3卖": ("sell3",),
    "卖3": ("sell3",),
    "buy": ("buy1", "buy2", "buy3"),
    "买点": ("buy1", "buy2", "buy3"),
    "sell": ("sell1", "sell2", "sell3"),
    "卖点": ("sell1", "sell2", "sell3"),
}


def normalize_monitor_config(cfg: Any) -> dict[str, list[str]]:
    """Normalize multi-select period and signal_type WeChat push settings."""
    raw = cfg if isinstance(cfg, dict) else {}
    raw_periods = raw.get("periods")
    period_set: set[str] = set()
    if isinstance(raw_periods, list):
        for item in raw_periods:
            mapped = _PERIOD_ALIASES.get(str(item or "").strip().lower())
            if mapped:
                period_set.add(mapped)
    periods = [p for p in ALL_MONITOR_PERIODS if p in period_set]
    if not periods:
        periods = list(MONITOR_PERIODS)

    raw_types = raw.get("signal_types")
    if isinstance(raw_types, list):
        type_set: set[str] = set()
        for item in raw_types:
            for sig in _SIGNAL_ALIASES.get(str(item or "").strip().lower(), ()):
                type_set.add(sig)
        signal_types = [s for s in ALL_SIGNAL_TYPES if s in type_set]
    else:
        signal_types = list(ALL_SIGNAL_TYPES)

    return {"periods": periods, "signal_types": signal_types}


def load_monitor_config() -> dict[str, list[str]]:
    """Load persisted multi-select push config from runtime_documents or cache."""
    global _CONFIG_CACHE
    with _STATE_LOCK:
        if _database_documents():
            try:
                from runtime_documents import read_document

                rev, payload = read_document(CONFIG_DOC_KEY)
                if rev > 0 and isinstance(payload, dict):
                    norm = normalize_monitor_config(payload)
                    _CONFIG_CACHE = norm
                    return {"periods": list(norm["periods"]), "signal_types": list(norm["signal_types"])}
            except Exception:
                pass
        if _CONFIG_CACHE is not None:
            return {"periods": list(_CONFIG_CACHE["periods"]), "signal_types": list(_CONFIG_CACHE["signal_types"])}
        return {"periods": list(MONITOR_PERIODS), "signal_types": list(ALL_SIGNAL_TYPES)}


def save_monitor_config(cfg: Any) -> dict[str, list[str]]:
    """Validate and persist multi-select push config, then wake background monitor."""
    global _CONFIG_CACHE
    raw = cfg if isinstance(cfg, dict) else {}
    raw_periods = raw.get("periods")
    if isinstance(raw_periods, list) and not raw_periods:
        raise ValueError("至少选择一个推送周期（5分钟 / 30分钟 / 日K）")
    norm = normalize_monitor_config(raw)
    if isinstance(raw_periods, list):
        mapped_valid = any(_PERIOD_ALIASES.get(str(x or "").strip().lower()) for x in raw_periods)
        if not mapped_valid:
            raise ValueError("推送周期无效，仅支持 5分钟(intraday)、30分钟(30m)、日K(daily)")
    with _STATE_LOCK:
        _CONFIG_CACHE = norm
        if _database_documents():
            from runtime_documents import write_merging

            write_merging(CONFIG_DOC_KEY, {**norm, "updated_at": _now_str()})
    if _MONITOR_SINGLETON is not None:
        _MONITOR_SINGLETON.wake()
    return {"periods": list(norm["periods"]), "signal_types": list(norm["signal_types"])}


def marker_signature(marker: dict[str, Any] | None) -> str:
    if not isinstance(marker, dict):
        return "none"
    m_type = str(marker.get("type") or "").strip()
    m_date = str(marker.get("date") or "").strip()
    if not m_type or not m_date:
        return "none"
    return f"{m_type}|{m_date}"


def in_chan_monitor_window(now: datetime | None = None) -> bool:
    """Return True during A-share continuous trading hours (09:30-11:31, 13:00-15:02)."""
    from trading_calendar import is_trading_day

    ts = now or datetime.now()
    if not is_trading_day(ts):
        return False
    hm = ts.hour * 60 + ts.minute
    return (9 * 60 + 30 <= hm <= 11 * 60 + 31) or (13 * 60 <= hm <= 15 * 60 + 2)


def format_chan_signal_message(
    data: dict[str, Any],
    period: str,
    *,
    occurred_at: str | None = None,
    is_test: bool = False,
) -> str:
    digits = int(data.get("digits") or 3)
    code = str(data.get("code") or data.get("symbol") or "").strip()
    name = str(data.get("name") or code).strip()
    marker = data.get("latest_marker") or {}
    label = str(marker.get("label") or "信号").strip()
    m_date = str(marker.get("date") or "").strip()
    desc = str(marker.get("desc") or "").strip()
    last_px = float(data.get("last_price") or 0.0)
    chg_pct = float(data.get("change_pct") or 0.0)
    t1 = float(data.get("target1") or 0.0)
    t2 = float(data.get("target2") or 0.0)
    sl = float(data.get("stop_loss") or 0.0)
    header = "【缠论2·ETF信号测试】" if is_test else "【缠论2·ETF买卖点信号】"
    lines = [
        header,
        f"标的：{code} {name}",
        f"周期：{_period_label(period)}",
        f"信号：{label}" + (f"（{m_date}）" if m_date else ""),
    ]
    if desc:
        lines.append(f"说明：{desc}")
    lines.append(f"现价：{last_px:.{digits}f}（{chg_pct:+.2f}%）")
    if t1 > 0 and sl > 0:
        lines.append(f"目标1：{t1:.{digits}f} | 目标2：{t2:.{digits}f} | 止损：{sl:.{digits}f}")
    lines.append(f"时间：{occurred_at or _now_str()}")
    return "\n".join(lines)


def _default_enqueue_wechat(
    *,
    message: str,
    dedupe_key: str,
    code: str,
    alert_type: str,
    summary: str,
) -> bool:
    from wechat_notify import enqueue_notification, watch_wechat_enabled

    if not watch_wechat_enabled():
        return False
    return enqueue_notification(
        message=message,
        dedupe_key=dedupe_key,
        code=code,
        alert_type=alert_type,
        is_fill=False,
        summary=summary,
        bypass_storm=True,
    )


class ChanSignalMonitor:
    """Background scanner for Chan2 ETF 30m + daily buy/sell signals."""

    def __init__(
        self,
        *,
        stop: threading.Event,
        interval_sec: float | None = None,
        fetch_fn: Callable[[str, str], dict[str, Any]] | None = None,
        notify_fn: Callable[..., bool] | None = None,
        log: Callable[[str], None] = print,
    ) -> None:
        self.stop = stop
        raw_interval = interval_sec if interval_sec is not None else float(
            os.environ.get("CHAN_MONITOR_INTERVAL_SEC", "20")
        )
        self.interval_sec = max(10.0, float(raw_interval))
        self.fetch_fn = fetch_fn
        self.notify_fn = notify_fn or _default_enqueue_wechat
        self.log = log
        self._wake = threading.Event()
        self._scan_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.last_scan_at: str | None = None
        self.last_scan_ms: float | None = None
        self.last_error: str | None = None
        self.latest_signals: dict[str, dict[str, Any]] = {}

    def wake(self) -> None:
        self._wake.set()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_loop, name="chan-signal-monitor", daemon=True)
        self._thread.start()

    def _fetch_one(self, symbol: str, period: str) -> dict[str, Any]:
        if self.fetch_fn is not None:
            return self.fetch_fn(symbol, period)
        from strategy2_watch import get_chan_analysis_chart_data

        return get_chan_analysis_chart_data(symbol, period)

    def scan_once(self, *, allow_notify: bool = True) -> dict[str, Any]:
        with self._scan_lock:
            t0 = time.perf_counter()
            pool, _ = load_chan_pool()
            cfg = load_monitor_config()
            active_periods = cfg["periods"]
            allowed_types = set(cfg["signal_types"])
            state = _load_alert_state()
            baselines: dict[str, str] = state["baselines"]
            notified: dict[str, str] = state["notified"]
            recent_alerts: list[dict[str, Any]] = state["recent_alerts"]

            monitored_pool = [item for item in pool if bool(item.get("monitored", True))]
            tasks = [(item["symbol"], period, item) for item in monitored_pool for period in active_periods]
            results: dict[tuple[str, str], dict[str, Any]] = {}
            with ThreadPoolExecutor(max_workers=4) as executor:
                futures = {
                    executor.submit(self._fetch_one, sym, period): (sym, period, item)
                    for sym, period, item in tasks
                }
                for fut, (sym, period, _item) in futures.items():
                    try:
                        res = fut.result()
                        if isinstance(res, dict) and not res.get("error"):
                            results[(sym, period)] = res
                    except Exception as exc:
                        self.last_error = f"{sym} {period}: {exc}"

            triggered: list[dict[str, Any]] = []
            state_dirty = False
            now_str = _now_str()
            snapshots: dict[str, dict[str, Any]] = {}

            for item in monitored_pool:
                sym = item["symbol"]
                entry = snapshots.setdefault(
                    sym,
                    {"symbol": sym, "code": item["code"], "name": item["name"], "periods": {}},
                )
                for period in active_periods:
                    data = results.get((sym, period))
                    if not data:
                        continue
                    if data.get("name"):
                        entry["name"] = data["name"]
                    marker = data.get("latest_marker")
                    entry["periods"][period] = {
                        "marker": marker,
                        "last_price": data.get("last_price"),
                        "change_pct": data.get("change_pct"),
                    }

                    key = f"{sym}|{period}"
                    sig = marker_signature(marker)
                    prev_sig = baselines.get(key)
                    if prev_sig is None:
                        baselines[key] = sig
                        state_dirty = True
                        continue
                    if sig == prev_sig:
                        continue

                    baselines[key] = sig
                    state_dirty = True
                    if sig == "none" or not isinstance(marker, dict):
                        continue

                    marker_type = str(marker.get("type") or "").strip()
                    if marker_type not in allowed_types:
                        continue

                    notify_key = f"{sym}|{period}|{sig}"
                    if notify_key in notified:
                        continue

                    if not allow_notify:
                        continue

                    msg = format_chan_signal_message(data, period, occurred_at=now_str)
                    code = str(data.get("code") or item["code"])
                    label = str(marker.get("label") or "信号")
                    dedupe_key = f"signal|chan|{sym}|{period}|{marker.get('type')}|{marker.get('date')}"
                    sent = self.notify_fn(
                        message=msg,
                        dedupe_key=dedupe_key,
                        code=code,
                        alert_type=f"缠论{period}:{label}",
                        summary=f"缠论 {code} {_period_label(period)} {label}",
                    )
                    if sent:
                        notified[notify_key] = now_str
                        alert_rec = {
                            "symbol": sym,
                            "code": code,
                            "name": entry["name"],
                            "period": period,
                            "label": label,
                            "date": marker.get("date"),
                            "desc": marker.get("desc"),
                            "price": data.get("last_price"),
                            "triggered_at": now_str,
                        }
                        recent_alerts.append(alert_rec)
                        triggered.append(alert_rec)
                        self.log(f"[{now_str}] [CHAN_MONITOR] 推送微信: {code} {_period_label(period)} {label} ({marker.get('date')})")

            if state_dirty:
                _save_alert_state(state)

            self.latest_signals = snapshots
            self.last_scan_at = now_str
            self.last_scan_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "scanned": len(results),
                "pool_size": len(pool),
                "triggered": triggered,
                "scan_ms": self.last_scan_ms,
                "last_scan_at": self.last_scan_at,
            }

    def status(self) -> dict[str, Any]:
        pool, from_default = load_chan_pool()
        cfg = load_monitor_config()
        state = _load_alert_state()
        wechat_health = {}
        try:
            from wechat_notify import get_wechat_channel_state, watch_wechat_enabled

            wechat_health = get_wechat_channel_state()
            wechat_enabled = watch_wechat_enabled()
        except Exception:
            wechat_enabled = False
        return {
            "running": self._thread is not None and self._thread.is_alive() and not self.stop.is_set(),
            "periods": list(cfg["periods"]),
            "signal_types": list(cfg["signal_types"]),
            "available_periods": list(ALL_MONITOR_PERIODS),
            "available_signal_types": list(ALL_SIGNAL_TYPES),
            "interval_sec": self.interval_sec,
            "in_trading_window": in_chan_monitor_window(),
            "pool_size": len(pool),
            "monitored_count": sum(1 for item in pool if bool(item.get("monitored", True))),
            "pool": pool,
            "from_default_pool": from_default,
            "last_scan_at": self.last_scan_at,
            "last_scan_ms": self.last_scan_ms,
            "last_error": self.last_error,
            "recent_alerts": list(reversed(state.get("recent_alerts") or [])),
            "latest_signals": self.latest_signals,
            "wechat_enabled": wechat_enabled,
            "wechat_health": wechat_health,
        }

    def send_test_push(self, symbol: str | None = None, period: str = "daily") -> tuple[bool, str]:
        pool, _ = load_chan_pool()
        target = symbol or (pool[0]["symbol"] if pool else "sh512480")
        use_period = period if period in ALL_MONITOR_PERIODS else "daily"
        data = self._fetch_one(target, use_period)
        if not isinstance(data, dict) or data.get("error"):
            return False, str((data or {}).get("error") or "无法获取行情")
        msg = format_chan_signal_message(data, use_period, occurred_at=_now_str(), is_test=True)
        code = str(data.get("code") or target)
        ok = self.notify_fn(
            message=msg,
            dedupe_key=f"signal|chan|test|{target}|{use_period}|{int(time.time())}",
            code=code,
            alert_type=f"缠论{use_period}:测试",
            summary=f"缠论测试 {code} {_period_label(use_period)}",
        )
        return bool(ok), "已加入微信发送队列" if ok else "微信推送未启用（--no-wechat 或配置关闭）"

    def _run_loop(self) -> None:
        cfg = load_monitor_config()
        self.log(
            f"[{_now_str()}] [CHAN_MONITOR] 启动 ETF 缠论监听（周期: {'+'.join(cfg['periods'])}，信号: {len(cfg['signal_types'])}类，间隔: {self.interval_sec:.0f}s）"
        )
        try:
            # 启动先做一次基线播种，避免把历史买卖点当新信号群发
            self.scan_once(allow_notify=False)
        except Exception as exc:
            self.last_error = str(exc)
            self.log(f"[{_now_str()}] [CHAN_MONITOR] 初始基线扫描异常: {exc}")

        woke = False
        while not self.stop.is_set():
            active = in_chan_monitor_window()
            if active:
                try:
                    self.scan_once(allow_notify=True)
                except Exception as exc:
                    self.last_error = str(exc)
                    self.log(f"[{_now_str()}] [CHAN_MONITOR] 扫描异常: {exc}")
                wait_sec = self.interval_sec
            else:
                if woke:
                    try:
                        self.scan_once(allow_notify=False)
                    except Exception as exc:
                        self.last_error = str(exc)
                wait_sec = 30.0
            woke = self._wake.wait(wait_sec)
            self._wake.clear()


_MONITOR_SINGLETON: ChanSignalMonitor | None = None


def start_chan_signal_monitor(*, stop: threading.Event, log: Callable[[str], None] = print) -> ChanSignalMonitor:
    global _MONITOR_SINGLETON
    if _MONITOR_SINGLETON is None or _MONITOR_SINGLETON.stop is not stop:
        _MONITOR_SINGLETON = ChanSignalMonitor(stop=stop, log=log)
    _MONITOR_SINGLETON.start()
    return _MONITOR_SINGLETON


def get_chan_signal_monitor() -> ChanSignalMonitor | None:
    return _MONITOR_SINGLETON
