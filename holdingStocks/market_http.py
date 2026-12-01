"""统一抗 501 / WAF 熔断与多源自动切换的行情网关 (market_http.py)。

解决腾讯/东财等行情接口偶发返回 HTTP 501 / 403 / WAF HTML 页面导致的拉取失败：
1. WAF/状态码识别：同时拦截 HTTP 403/429/501/502/503 与 HTTP 200 下返回的 HTML/WAF 挑战页。
2. 域名级熔断冷却：任一域名触发 501/WAF 后立即进入冷却窗口（默认 10 分钟），后续并发请求 0ms 跳过该故障域直连备用源，避免雪崩超时。
3. 线程级 Keep-Alive Session + 拟真请求头：减少频繁新建 TLS 连接触发风控的概率。
4. K线与快照自动多源级联：
   - 日K: proxy.finance.qq.com -> push2his.eastmoney.com -> akshare
   - 分钟K (30m/5m): proxy.finance.qq.com -> ifzq.gtimg.cn -> push2his.eastmoney.com
   - 批量快照: web.sqt.gtimg.cn -> qt.gtimg.cn -> http://qt.gtimg.cn
"""

from __future__ import annotations

import json
import sys
import threading
import time
from typing import Any
from urllib.parse import urlparse

import requests

_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()

_HARD_BLOCKED_STATUSES = {403, 501}
_TRANSIENT_STATUSES = {429, 500, 502, 503, 504}
_BLOCKED_STATUSES = _HARD_BLOCKED_STATUSES | _TRANSIENT_STATUSES
_WAF_MARKERS = (
    "waf.tencent.com",
    "501page.html",
    "<script>var i=location.href",
    "<!doctype html",
    "<html",
)
_DEFAULT_COOLDOWN_SEC = 600.0
_TRANSIENT_COOLDOWN_SEC = 60.0
_NETWORK_ERR_COOLDOWN_SEC = 120.0
_NETWORK_ERR_THRESHOLD = 2

_HOST_COOLDOWN_UNTIL: dict[str, float] = {}
_HOST_STATS: dict[str, dict[str, Any]] = {}

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "close",
}


def _session() -> requests.Session:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update(_DEFAULT_HEADERS)
        if sys.platform == "darwin":
            try:
                from urllib.request import getproxies_macosx_sysconf

                sysconf = {
                    k: v
                    for k, v in getproxies_macosx_sysconf().items()
                    if k in ("http", "https") and v
                }
                if sysconf:
                    sess.proxies.update(sysconf)
                else:
                    # Avoid stale/unrelated shell *_PROXY env vars hijacking HTTPS handshakes on macOS.
                    sess.trust_env = False
            except Exception:
                pass
        _THREAD_LOCAL.session = sess
    return sess


def _is_waf_payload(text: str) -> bool:
    head = (text or "")[:320].strip().lower()
    return any(marker in head for marker in _WAF_MARKERS)


def _is_host_tripped(host: str) -> bool:
    now = time.monotonic()
    with _LOCK:
        until = _HOST_COOLDOWN_UNTIL.get(host, 0.0)
        return now < until


def _record_success(host: str) -> None:
    with _LOCK:
        st = _HOST_STATS.setdefault(host, {"ok": 0, "fail": 0, "consec_fail": 0, "last_error": "", "tripped": False})
        st["ok"] += 1
        st["consec_fail"] = 0
        st["tripped"] = False


def trip_host(host: str, reason: str, cooldown_sec: float = _DEFAULT_COOLDOWN_SEC) -> None:
    """Mark host in cooldown and emit a single concise warning per cooldown window."""
    now = time.monotonic()
    should_log = False
    with _LOCK:
        prev_until = _HOST_COOLDOWN_UNTIL.get(host, 0.0)
        if now >= prev_until:
            should_log = True
        _HOST_COOLDOWN_UNTIL[host] = now + cooldown_sec
        st = _HOST_STATS.setdefault(host, {"ok": 0, "fail": 0, "consec_fail": 0, "last_error": "", "tripped": False})
        st["fail"] += 1
        st["consec_fail"] = st.get("consec_fail", 0) + 1
        st["last_error"] = reason
        st["tripped"] = True
    if should_log:
        print(f"[MARKET_HTTP] {host} 触发熔断 ({reason})，冷却 {int(cooldown_sec)}s 并自动切换备用源", flush=True)


def reset_host_breakers() -> None:
    """Clear circuit-breaker state (primarily for tests)."""
    with _LOCK:
        _HOST_COOLDOWN_UNTIL.clear()
        _HOST_STATS.clear()


def get_host_health() -> dict[str, Any]:
    now = time.monotonic()
    with _LOCK:
        hosts: dict[str, Any] = {}
        for host, st in _HOST_STATS.items():
            rem = max(0.0, _HOST_COOLDOWN_UNTIL.get(host, 0.0) - now)
            hosts[host] = {
                "ok": st["ok"],
                "fail": st["fail"],
                "tripped": rem > 0,
                "cooldown_remaining_sec": round(rem, 1),
                "last_error": st["last_error"],
            }
        return {"hosts": hosts}


def http_get_text(
    url: str,
    *,
    timeout: float = 7.0,
    encoding: str | None = None,
    headers: dict[str, str] | None = None,
    cooldown_sec: float = _DEFAULT_COOLDOWN_SEC,
) -> str | None:
    """Resilient HTTP GET returning decoded text, tripping host breaker on 501/403/WAF."""
    host = urlparse(url).netloc
    if _is_host_tripped(host):
        return None
    try:
        resp = _session().get(url, headers=headers, timeout=timeout)
        if resp.status_code in _HARD_BLOCKED_STATUSES:
            trip_host(host, f"HTTP {resp.status_code}", cooldown_sec=cooldown_sec)
            return None
        if resp.status_code in _TRANSIENT_STATUSES:
            trip_host(host, f"HTTP {resp.status_code}", cooldown_sec=min(cooldown_sec, _TRANSIENT_COOLDOWN_SEC))
            return None
        if encoding:
            text = resp.content.decode(encoding, errors="ignore")
        else:
            text = resp.text
        if _is_waf_payload(text):
            trip_host(host, "WAF/HTML challenge body", cooldown_sec=cooldown_sec)
            return None
        _record_success(host)
        return text
    except Exception as exc:
        should_trip = False
        err_msg = str(exc)[:120]
        with _LOCK:
            st = _HOST_STATS.setdefault(host, {"ok": 0, "fail": 0, "consec_fail": 0, "last_error": "", "tripped": False})
            st["fail"] += 1
            st["consec_fail"] = st.get("consec_fail", 0) + 1
            st["last_error"] = err_msg
            should_trip = st["consec_fail"] >= _NETWORK_ERR_THRESHOLD
        if should_trip:
            trip_host(host, f"network error: {err_msg[:80]}", cooldown_sec=min(cooldown_sec, _NETWORK_ERR_COOLDOWN_SEC))
        return None


def http_get_json(
    url: str,
    *,
    timeout: float = 7.0,
    headers: dict[str, str] | None = None,
    cooldown_sec: float = _DEFAULT_COOLDOWN_SEC,
) -> dict[str, Any] | None:
    text = http_get_text(url, timeout=timeout, headers=headers, cooldown_sec=cooldown_sec)
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        host = urlparse(url).netloc
        trip_host(host, "invalid JSON payload", cooldown_sec=min(cooldown_sec, 120.0))
        return None


def fetch_qt_lines(symbols_csv: str, timeout: float = 4.5) -> str:
    """Fetch Tencent batch spot quotes across multiple healthy endpoints."""
    for base in (
        "https://qt.gtimg.cn",
        "https://web.sqt.gtimg.cn",
        "http://qt.gtimg.cn",
        "http://web.sqt.gtimg.cn",
    ):
        text = http_get_text(f"{base}/q={symbols_csv}", timeout=timeout, encoding="gbk")
        if text and "~" in text:
            return text
    return ""


def _em_secid(symbol: str) -> str:
    s = symbol.strip().lower()
    code = s[2:] if s.startswith(("sh", "sz", "bj")) else s
    if s.startswith("sh"):
        return f"1.{code}"
    return f"0.{code}"


def _parse_qq_daily_rows(data: dict[str, Any] | None, symbol: str, start_date: str, vol_multiplier: float) -> list[dict[str, Any]]:
    if not data:
        return []
    body = (data.get("data") or {}).get(symbol) or {}
    raw_bars = body.get("qfqday") or body.get("day") or []
    rows: list[dict[str, Any]] = []
    for b in raw_bars:
        if len(b) < 6:
            continue
        dt = str(b[0])[:10]
        if start_date and dt < start_date:
            continue
        vol = float(b[5]) * vol_multiplier
        rows.append({
            "date": dt,
            "open": float(b[1]),
            "close": float(b[2]),
            "high": float(b[3]),
            "low": float(b[4]),
            "vol": vol,
            "volume": vol,
            "amount": float(b[8]) if len(b) > 8 and b[8] not in ("", None) else 0.0,
        })
    return rows


def _fetch_qq_daily(symbol: str, count: int, start_date: str, vol_multiplier: float) -> list[dict[str, Any]]:
    url = f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={symbol},day,{start_date},,{count},qfq"
    return _parse_qq_daily_rows(http_get_json(url, timeout=8.0), symbol, start_date, vol_multiplier)


def _fetch_qq_daily_legacy(symbol: str, count: int, start_date: str, vol_multiplier: float) -> list[dict[str, Any]]:
    for base in (
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
        "http://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    ):
        url = f"{base}?param={symbol},day,{start_date},,{count},qfq"
        rows = _parse_qq_daily_rows(http_get_json(url, timeout=8.0), symbol, start_date, vol_multiplier)
        if rows:
            return rows
    return []


def _parse_qq_minute_rows(data: dict[str, Any] | None, symbol: str, k_code: str) -> list[dict[str, Any]]:
    if not data:
        return []
    raw_bars = ((data.get("data") or {}).get(symbol) or {}).get(k_code) or []
    rows: list[dict[str, Any]] = []
    for b in raw_bars:
        if len(b) < 6:
            continue
        raw_dt = str(b[0])
        dt_str = (
            f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]} {raw_dt[8:10]}:{raw_dt[10:12]}"
            if len(raw_dt) >= 12
            else raw_dt
        )
        vol = float(b[5])
        rows.append({
            "date": dt_str,
            "open": float(b[1]),
            "close": float(b[2]),
            "high": float(b[3]),
            "low": float(b[4]),
            "vol": vol,
            "volume": vol,
            "amount": 0.0,
        })
    return rows


def _fetch_qq_minute(symbol: str, period: str, count: int) -> list[dict[str, Any]]:
    k_code = "m30" if period == "30m" else "m5"
    for base in (
        "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/kline/mkline",
        "https://ifzq.gtimg.cn/appstock/app/kline/mkline",
    ):
        rows = _parse_qq_minute_rows(http_get_json(f"{base}?param={symbol},{k_code},,{count}", timeout=8.0), symbol, k_code)
        if rows:
            return rows
    return []


def _fetch_qq_minute_fallback(symbol: str, period: str, count: int) -> list[dict[str, Any]]:
    k_code = "m30" if period == "30m" else "m5"
    for base in (
        "https://web.ifzq.gtimg.cn/appstock/app/kline/mkline",
        "http://ifzq.gtimg.cn/appstock/app/kline/mkline",
    ):
        rows = _parse_qq_minute_rows(http_get_json(f"{base}?param={symbol},{k_code},,{count}", timeout=8.0), symbol, k_code)
        if rows:
            return rows
    return []


def _fetch_em_kline(
    symbol: str,
    period: str,
    count: int,
    start_date: str,
    vol_multiplier: float,
) -> list[dict[str, Any]]:
    klt_map = {"daily": "101", "30m": "30", "intraday": "5"}
    klt = klt_map.get(period, "101")
    url = (
        f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={_em_secid(symbol)}"
        f"&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57"
        f"&klt={klt}&fqt=1&end=20500101&lmt={count}"
    )
    data = http_get_json(url, timeout=8.0, headers={"Referer": "https://quote.eastmoney.com/"})
    klines = ((data or {}).get("data") or {}).get("klines") or []
    rows: list[dict[str, Any]] = []
    for line in klines:
        parts = str(line).split(",")
        if len(parts) < 6:
            continue
        dt = parts[0]
        if period == "daily" and start_date and dt < start_date:
            continue
        # Eastmoney klines report volume in lots (手), matching Tencent fqkline unit
        vol = float(parts[5]) * vol_multiplier
        rows.append({
            "date": dt,
            "open": float(parts[1]),
            "close": float(parts[2]),
            "high": float(parts[3]),
            "low": float(parts[4]),
            "vol": vol,
            "volume": vol,
            "amount": float(parts[6]) if len(parts) > 6 else 0.0,
        })
    return rows


def _fetch_sina_kline(
    symbol: str,
    period: str,
    count: int,
    start_date: str,
    vol_multiplier: float,
) -> list[dict[str, Any]]:
    scale_map = {"daily": "240", "30m": "30", "intraday": "5"}
    scale = scale_map.get(period, "240")
    # Sina CN_MarketDataService hard-caps datalen at 1023; larger requests can error or fail.
    datalen = min(int(count), 1023) if period != "daily" else int(count)
    url = (
        f"https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
        f"?symbol={symbol}&scale={scale}&ma=no&datalen={datalen}"
    )
    text = http_get_text(url, timeout=8.0, headers={"Referer": "https://finance.sina.com.cn/"})
    if not text:
        return []
    try:
        lidx = text.find("[")
        ridx = text.rfind("]")
        payload = text[lidx : ridx + 1] if lidx >= 0 and ridx > lidx else text
        items = json.loads(payload)
    except Exception:
        return []
    if not isinstance(items, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("day"):
            continue
        raw_dt = str(item["day"]).strip()
        dt = raw_dt[:10] if period == "daily" else raw_dt[:16]
        if period == "daily" and start_date and dt < start_date:
            continue
        vol = float(item.get("volume") or 0.0) / 100.0 * vol_multiplier
        rows.append({
            "date": dt,
            "open": float(item["open"]),
            "close": float(item["close"]),
            "high": float(item["high"]),
            "low": float(item["low"]),
            "vol": vol,
            "volume": vol,
            "amount": float(item.get("amount") or 0.0),
        })
    return rows


def _fetch_strategy_daily_fallback(
    symbol: str,
    start_date: str,
    vol_multiplier: float,
) -> list[dict[str, Any]]:
    try:
        from strategy.data import fetch_daily
    except Exception:
        return []
    try:
        s_date = start_date.replace("-", "") if start_date else "20240101"
        df = fetch_daily(symbol, start_date=s_date)
    except Exception:
        return []
    if df is None or getattr(df, "empty", True):
        return []
    rows: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        dt = str(row.get("date") or "")[:10]
        if not dt or (start_date and dt < start_date):
            continue
        vol = float(row.get("volume") if "volume" in row else row.get("vol") or 0.0) * vol_multiplier
        rows.append({
            "date": dt,
            "open": float(row["open"]),
            "close": float(row["close"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "vol": vol,
            "volume": vol,
            "amount": float(row.get("amount") or 0.0) if "amount" in row else 0.0,
        })
    return rows


def fetch_kline_rows(
    symbol: str,
    period: str = "daily",
    *,
    count: int = 640,
    start_date: str = "",
    vol_multiplier: float = 1.0,
) -> list[dict[str, Any]]:
    """Fetch OHLCV bars with automatic 501/WAF circuit-breaking and multi-source fallback."""
    if period == "daily":
        rows = _fetch_qq_daily(symbol, count, start_date, vol_multiplier)
        if not rows:
            rows = _fetch_em_kline(symbol, "daily", count, start_date, vol_multiplier)
        if not rows:
            rows = _fetch_qq_daily_legacy(symbol, count, start_date, vol_multiplier)
        if not rows:
            rows = _fetch_sina_kline(symbol, "daily", count, start_date, vol_multiplier)
        if not rows:
            rows = _fetch_strategy_daily_fallback(symbol, start_date, vol_multiplier)
        return rows

    if count > 320:
        # Tencent mkline truncates minute bars around ~320; prefer Eastmoney (~3000-5000) and Sina (1023) first.
        rows = _fetch_em_kline(symbol, period, count, start_date, vol_multiplier)
        if not rows:
            rows = _fetch_sina_kline(symbol, period, count, start_date, vol_multiplier)
        if not rows:
            rows = _fetch_qq_minute(symbol, period, count)
        if not rows:
            rows = _fetch_qq_minute_fallback(symbol, period, count)
        return rows

    rows = _fetch_qq_minute(symbol, period, count)
    if not rows:
        rows = _fetch_em_kline(symbol, period, count, start_date, vol_multiplier)
    if not rows:
        rows = _fetch_qq_minute_fallback(symbol, period, count)
    if not rows:
        rows = _fetch_sina_kline(symbol, period, count, start_date, vol_multiplier)
    return rows
