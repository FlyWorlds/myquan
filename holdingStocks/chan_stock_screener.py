"""缠论个股多因子选股与自选管理服务 (chan_stock_screener.py)。

支持：
1. 指数成分股范围：沪深300 (000300)、中证500 (000905)、中证1000 (000852)、中证2000 (932000) 多选去重；
2. 量价区间初筛：换手率 (%)、较前一日放量倍数 (如 1x~5x)、20日年化波动率 (%)；
3. 缠论结构精筛：5分钟 (intraday)、30分钟 (30m)、日K (daily) × 1买/2买/3买；
4. 个股自选池持久化（runtime_documents + 内存缓存）。
"""
from __future__ import annotations

import io
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"
SCREEN_LAST_CACHE = CACHE_DIR / "chan_stock_screen_last.json"

STOCK_POOL_DOC_KEY = "chan_stock_pool"

INDEX_UNIVERSE_META: dict[str, dict[str, str]] = {
    "hs300": {"key": "hs300", "code": "000300", "label": "沪深300"},
    "zz500": {"key": "zz500", "code": "000905", "label": "中证500"},
    "zz1000": {"key": "zz1000", "code": "000852", "label": "中证1000"},
    "zz2000": {"key": "zz2000", "code": "932000", "label": "中证2000"},
}

ZZ2000_PRESET: list[dict[str, str]] = [
    {"code": "002117", "name": "东港股份"},
    {"code": "002229", "name": "鸿博股份"},
    {"code": "002315", "name": "焦点科技"},
    {"code": "002362", "name": "汉王科技"},
    {"code": "002402", "name": "和而泰"},
    {"code": "002655", "name": "共达电声"},
    {"code": "300042", "name": "朗科科技"},
    {"code": "300229", "name": "拓尔思"},
    {"code": "300369", "name": "绿盟科技"},
    {"code": "300474", "name": "景嘉微"},
    {"code": "300579", "name": "数字认证"},
    {"code": "600536", "name": "中国软件"},
    {"code": "600728", "name": "佳都科技"},
    {"code": "603019", "name": "中科曙光"},
    {"code": "603881", "name": "数据港"},
]

DEFAULT_CHAN_STOCK_POOL: list[dict[str, Any]] = [
    {"symbol": "sh600519", "code": "600519", "name": "贵州茅台"},
    {"symbol": "sz300750", "code": "300750", "name": "宁德时代"},
    {"symbol": "sz002594", "code": "002594", "name": "比亚迪"},
    {"symbol": "sh688012", "code": "688012", "name": "中微公司"},
    {"symbol": "sh600036", "code": "600036", "name": "招商银行"},
    {"symbol": "sz002371", "code": "002371", "name": "北方华创"},
    {"symbol": "sh601899", "code": "601899", "name": "紫金矿业"},
    {"symbol": "sz002475", "code": "002475", "name": "立讯精密"},
]

VALID_PERIODS: tuple[str, ...] = ("intraday", "30m", "daily")
VALID_BUY_TYPES: tuple[str, ...] = ("buy1", "buy2", "buy3")

_POOL_LOCK = threading.RLock()
_STOCK_POOL_CACHE: list[dict[str, Any]] | None = None
_INDEX_TTL_SEC = 24 * 3600.0
_CSINDEX_URL = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/{code}cons.xls"


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _database_documents() -> bool:
    return os.environ.get("HOLDINGS_STORAGE", "database") == "database"


def _to_symbol(code: str) -> str:
    c = str(code or "").strip().lower()
    if c.startswith(("sh", "sz", "bj")):
        return c
    c6 = c.zfill(6)
    if c6.startswith(("6", "5", "9")):
        return f"sh{c6}"
    if c6.startswith(("4", "8")):
        return f"bj{c6}"
    return f"sz{c6}"


def _period_label(period: str) -> str:
    return "日K" if period == "daily" else "30分钟" if period == "30m" else "5分钟"


def normalize_chan_stock_pool(items: Any) -> list[dict[str, Any]]:
    """规范化自选个股列表并按 symbol 去重。"""
    if not isinstance(items, list):
        return [dict(item) for item in DEFAULT_CHAN_STOCK_POOL]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        if isinstance(raw, dict):
            query = str(raw.get("symbol") or raw.get("code") or "").strip()
            name = str(raw.get("name") or "").strip()
        else:
            query = str(raw or "").strip()
            name = ""
        if not query:
            continue
        sym = _to_symbol(query)
        code = sym[2:] if len(sym) > 2 else sym
        if sym in seen:
            continue
        seen.add(sym)
        out.append({"symbol": sym, "code": code, "name": name or code})
    return out


def load_chan_stock_pool() -> tuple[list[dict[str, Any]], bool]:
    """读取缠论个股自选池（返回 `(pool, from_default)`）。"""
    global _STOCK_POOL_CACHE
    with _POOL_LOCK:
        if _database_documents():
            try:
                from runtime_documents import read_document

                rev, payload = read_document(STOCK_POOL_DOC_KEY)
                if rev > 0 and isinstance(payload, dict) and isinstance(payload.get("items"), list):
                    norm = normalize_chan_stock_pool(payload["items"])
                    if norm:
                        _STOCK_POOL_CACHE = norm
                        return [dict(x) for x in norm], False
            except Exception:
                pass
        if _STOCK_POOL_CACHE:
            return [dict(x) for x in _STOCK_POOL_CACHE], False
        return [dict(x) for x in DEFAULT_CHAN_STOCK_POOL], True


def save_chan_stock_pool(items: Any) -> list[dict[str, Any]]:
    """保存缠论个股自选池。"""
    global _STOCK_POOL_CACHE
    norm = normalize_chan_stock_pool(items)
    if not norm:
        raise ValueError("自选股列表不能为空")
    with _POOL_LOCK:
        _STOCK_POOL_CACHE = norm
        if _database_documents():
            try:
                from runtime_documents import write_merging

                write_merging(STOCK_POOL_DOC_KEY, {"items": norm, "updated_at": _now_str()})
            except Exception:
                pass
    return [dict(x) for x in norm]


def _preset_for_universe(key: str) -> list[dict[str, str]]:
    from strategy2_watch import HS300_PRESET, ZZ500_PRESET, ZZ1000_PRESET

    mapping = {
        "hs300": HS300_PRESET,
        "zz500": ZZ500_PRESET,
        "zz1000": ZZ1000_PRESET,
        "zz2000": ZZ2000_PRESET,
    }
    raw = mapping.get(key, HS300_PRESET)
    return [{"code": str(x["code"]).zfill(6), "name": str(x["name"]), "symbol": _to_symbol(x["code"])} for x in raw]


def load_index_constituents(universe_key: str) -> tuple[list[dict[str, str]], str]:
    """加载指定指数成分股（中证官网 Excel 缓存 -> akshare -> 内置兜底列表）。"""
    meta = INDEX_UNIVERSE_META.get(universe_key)
    if not meta:
        return [], "unknown"
    code = meta["code"]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"index_cons_{code}.json"

    if cache_file.is_file() and (time.time() - cache_file.stat().st_mtime) < _INDEX_TTL_SEC:
        try:
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            rows = payload.get("items") or []
            if len(rows) >= 20:
                return rows, "cache"
        except Exception:
            pass

    rows: list[dict[str, str]] = []
    source = "preset"
    try:
        import pandas as pd
        import requests

        resp = requests.get(_CSINDEX_URL.format(code=code), timeout=15)
        resp.raise_for_status()
        df = pd.read_excel(io.BytesIO(resp.content))
        code_col = next(c for c in df.columns if "成份券代码" in str(c) or "Constituent Code" in str(c))
        name_col = next(
            c
            for c in df.columns
            if ("成份券名称" in str(c) or "Constituent Name" in str(c)) and "Eng" not in str(c)
        )
        seen: set[str] = set()
        for _, row in df.iterrows():
            c6 = str(row[code_col]).strip().split(".")[0].zfill(6)
            if not c6.isdigit() or c6.startswith(("8", "4")):
                continue
            name = str(row[name_col]).strip()
            if "ST" in name.upper():
                continue
            sym = _to_symbol(c6)
            if sym in seen:
                continue
            seen.add(sym)
            rows.append({"code": c6, "name": name, "symbol": sym})
        if rows:
            source = "csindex"
    except Exception:
        rows = []

    if not rows:
        try:
            import akshare as ak

            df_ak = ak.index_stock_cons_csindex(symbol=code)
            if df_ak is not None and not df_ak.empty:
                c_col = next(c for c in df_ak.columns if "代码" in str(c))
                n_col = next(c for c in df_ak.columns if "名称" in str(c))
                seen = set()
                for _, row in df_ak.iterrows():
                    c6 = str(row[c_col]).strip().split(".")[0].zfill(6)
                    if not c6.isdigit() or c6.startswith(("8", "4")):
                        continue
                    name = str(row[n_col]).strip()
                    if "ST" in name.upper():
                        continue
                    sym = _to_symbol(c6)
                    if sym in seen:
                        continue
                    seen.add(sym)
                    rows.append({"code": c6, "name": name, "symbol": sym})
                if rows:
                    source = "akshare"
        except Exception:
            rows = []

    if len(rows) >= 20:
        try:
            cache_file.write_text(
                json.dumps({"code": code, "updated_at": _now_str(), "items": rows}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        return rows, source

    if cache_file.is_file():
        try:
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
            cached_rows = payload.get("items") or []
            if cached_rows:
                return cached_rows, "stale_cache"
        except Exception:
            pass

    return _preset_for_universe(universe_key), "preset"


def build_universe_pool(universes: list[str]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """合并多个指数成分股并打上所属指数标签。"""
    merged: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}
    for key in universes:
        meta = INDEX_UNIVERSE_META.get(key)
        if not meta:
            continue
        items, src = load_index_constituents(key)
        sources[key] = src
        for item in items:
            sym = item["symbol"]
            if sym not in merged:
                merged[sym] = {
                    "symbol": sym,
                    "code": item["code"],
                    "name": item["name"],
                    "universes": [meta["label"]],
                }
            elif meta["label"] not in merged[sym]["universes"]:
                merged[sym]["universes"].append(meta["label"])
    return list(merged.values()), sources


def _optional_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _ordered_range(low: float | None, high: float | None) -> tuple[float | None, float | None]:
    if low is not None and high is not None and low > high:
        return high, low
    return low, high


def normalize_screen_params(raw: Any) -> dict[str, Any]:
    """标准化选股筛选参数。"""
    data = raw if isinstance(raw, dict) else {}
    raw_universes = data.get("universes")
    universes: list[str] = []
    if isinstance(raw_universes, list):
        for u in raw_universes:
            key = str(u or "").strip().lower()
            if key in INDEX_UNIVERSE_META and key not in universes:
                universes.append(key)
    if not universes:
        universes = ["zz1000"]

    period_alias = {"5m": "intraday", "5分钟": "intraday", "intraday": "intraday", "30m": "30m", "30分钟": "30m", "daily": "daily", "日": "daily", "日k": "daily"}
    periods: list[str] = []
    raw_periods = data.get("periods")
    if isinstance(raw_periods, list):
        for p in raw_periods:
            mapped = period_alias.get(str(p or "").strip().lower())
            if mapped and mapped in VALID_PERIODS and mapped not in periods:
                periods.append(mapped)
    if not periods:
        periods = ["30m"]

    sig_alias = {"1买": "buy1", "一买": "buy1", "buy1": "buy1", "2买": "buy2", "二买": "buy2", "buy2": "buy2", "3买": "buy3", "三买": "buy3", "buy3": "buy3"}
    buy_types: list[str] = []
    raw_signals = data.get("buy_types") or data.get("signal_types")
    if isinstance(raw_signals, list):
        for s in raw_signals:
            mapped = sig_alias.get(str(s or "").strip().lower())
            if mapped and mapped in VALID_BUY_TYPES and mapped not in buy_types:
                buy_types.append(mapped)
    if not buy_types:
        buy_types = ["buy2"]

    vr_min, vr_max = _ordered_range(_optional_float(data.get("vol_ratio_min")), _optional_float(data.get("vol_ratio_max")))
    to_min, to_max = _ordered_range(_optional_float(data.get("turnover_min")), _optional_float(data.get("turnover_max")))
    vl_min, vl_max = _ordered_range(_optional_float(data.get("volatility_min")), _optional_float(data.get("volatility_max")))

    if "signal_days" not in data:
        signal_days: int | None = 5
    else:
        raw_sd = _optional_float(data.get("signal_days"))
        signal_days = max(1, min(60, int(round(raw_sd)))) if (raw_sd is not None and raw_sd > 0) else None

    return {
        "universes": universes,
        "periods": periods,
        "buy_types": buy_types,
        "vol_ratio_min": vr_min,
        "vol_ratio_max": vr_max,
        "turnover_min": to_min,
        "turnover_max": to_max,
        "volatility_min": vl_min,
        "volatility_max": vl_max,
        "signal_days": signal_days,
    }


def in_optional_range(value: float | None, low: float | None, high: float | None) -> bool:
    if value is None or not math.isfinite(value):
        return low is None and high is None
    if low is not None and value < low:
        return False
    if high is not None and value > high:
        return False
    return True


def compute_daily_quant_metrics(
    rows: list[dict[str, Any]],
    snapshot: dict[str, Any] | None = None,
) -> dict[str, float] | None:
    """从日K序列计算较前一日放量倍数 (vol_ratio) 与近20日年化波动率 (volatility_pct)。"""
    if not rows:
        return None
    work = [dict(r) for r in rows if float(r.get("close") or 0.0) > 0]
    if snapshot and snapshot.get("session"):
        sess = str(snapshot["session"])[:10]
        latest_dt = str(work[-1].get("date") or "")[:10] if work else ""
        snap_vol = float(snapshot.get("vol_lots") or 0.0)
        if sess > latest_dt and snap_vol > 0 and float(snapshot.get("last_price") or 0.0) > 0:
            work.append({
                "date": sess,
                "open": float(snapshot.get("open") or snapshot["last_price"]),
                "close": float(snapshot["last_price"]),
                "high": float(snapshot.get("high") or snapshot["last_price"]),
                "low": float(snapshot.get("low") or snapshot["last_price"]),
                "vol": snap_vol,
                "volume": snap_vol,
            })
    if len(work) < 6:
        return None

    vol_latest = float(work[-1].get("vol") or work[-1].get("volume") or 0.0)
    vol_prev = float(work[-2].get("vol") or work[-2].get("volume") or 0.0)
    if vol_prev <= 0:
        return None
    vol_ratio = round(vol_latest / vol_prev, 2)

    closes = [float(r["close"]) for r in work[-21:] if float(r.get("close") or 0.0) > 0]
    if len(closes) < 6:
        return None
    rets = [(closes[idx] - closes[idx - 1]) / closes[idx - 1] for idx in range(1, len(closes)) if closes[idx - 1] > 0]
    if len(rets) < 5:
        return None
    mean_ret = sum(rets) / len(rets)
    var = sum((x - mean_ret) ** 2 for x in rets) / max(len(rets) - 1, 1)
    volatility_pct = round(math.sqrt(max(var, 0.0)) * math.sqrt(252.0) * 100.0, 1)
    return {
        "vol_ratio": vol_ratio,
        "volatility_pct": volatility_pct,
        "latest_vol": vol_latest,
        "prev_vol": vol_prev,
    }


def _fetch_batch_stock_snapshots(symbols: list[str]) -> dict[str, dict[str, Any]]:
    from market_http import fetch_qt_lines

    out: dict[str, dict[str, Any]] = {}
    if not symbols:
        return out
    chunks = [symbols[i : i + 60] for i in range(0, len(symbols), 60)]

    def _run_chunk(chunk: list[str]) -> str:
        return fetch_qt_lines(",".join(chunk), timeout=5.0)

    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="chan-stk-qt") as ex:
        for text in ex.map(_run_chunk, chunks):
            for line in str(text or "").split(";"):
                line = line.strip()
                if "~" not in line:
                    continue
                parts = line.split("~")
                if len(parts) < 39:
                    continue
                sym = parts[0].split("=")[0].replace("v_", "").strip().lower()
                if not sym:
                    continue
                try:
                    last_px = float(parts[3] or 0.0)
                    prev_close = float(parts[4] or 0.0)
                    open_px = float(parts[5] or last_px)
                    vol_lots = float(parts[6] or 0.0)
                    high_px = float(parts[33] or max(last_px, open_px))
                    low_px = float(parts[34] or min(last_px, open_px))
                    amount_wan = float(parts[37] or 0.0)
                    turnover_pct = float(parts[38] or 0.0)
                except (TypeError, ValueError):
                    continue
                if last_px <= 0 or vol_lots <= 0:
                    continue
                name = str(parts[1] or sym).strip()
                if "ST" in name.upper():
                    continue
                raw_stamp = str(parts[30] or "").strip()
                session = (
                    f"{raw_stamp[:4]}-{raw_stamp[4:6]}-{raw_stamp[6:8]}"
                    if len(raw_stamp) >= 8 and raw_stamp[:8].isdigit()
                    else ""
                )
                chg_pct = round((last_px - prev_close) / prev_close * 100.0, 2) if prev_close > 0 else 0.0
                amp_pct = round((high_px - low_px) / prev_close * 100.0, 2) if prev_close > 0 else 0.0
                out[sym] = {
                    "symbol": sym,
                    "name": name,
                    "last_price": round(last_px, 2),
                    "prev_close": round(prev_close, 2),
                    "open": round(open_px, 2),
                    "high": round(high_px, 2),
                    "low": round(low_px, 2),
                    "vol_lots": vol_lots,
                    "amount_yi": round(amount_wan / 10000.0, 2) if amount_wan > 0 else 0.0,
                    "turnover_pct": round(turnover_pct, 2),
                    "change_pct": chg_pct,
                    "amplitude_pct": amp_pct,
                    "session": session,
                }
    return out


def evaluate_signal_recency_days(
    signal_date: str,
    klines: list[dict[str, Any]] | None,
    max_days: int | None,
    *,
    ref_date: Any | None = None,
) -> tuple[bool, int | None]:
    """判定信号是否出现在最近 `max_days` 个交易日内，并返回距最新交易日的天数 (`days_ago`)。"""
    sig_day = str(signal_date or "").strip()[:10]
    if not sig_day or len(sig_day) < 10:
        return (max_days is None), None

    distinct_days = sorted({str(k.get("date") or "").strip()[:10] for k in (klines or []) if k.get("date")})
    if distinct_days:
        days_ago = sum(1 for d in distinct_days if d > sig_day)
        matched = True if max_days is None else (days_ago < max_days)
        return matched, days_ago

    try:
        try:
            from holdingStocks.trading_calendar import last_trading_day_on_or_before, previous_trading_day
        except ImportError:
            from trading_calendar import last_trading_day_on_or_before, previous_trading_day

        sig_d = datetime.strptime(sig_day, "%Y-%m-%d").date()
        end_d = last_trading_day_on_or_before(ref_date or datetime.now().date())
        if sig_d > end_d:
            return True, 0
        days_ago = 0
        cur = end_d
        while cur > sig_d and days_ago < 120:
            cur = previous_trading_day(cur)
            days_ago += 1
        matched = True if max_days is None else (days_ago < max_days)
        return matched, days_ago
    except Exception:
        return (max_days is None), None


def match_chan_period_result(
    analysis: dict[str, Any] | None,
    period: str,
    allowed_buy_types: set[str],
    *,
    max_signal_days: int | None = None,
    ref_date: Any | None = None,
) -> dict[str, Any] | None:
    """检查单周期缠论分析结果是否触发目标买点（以最新结构信号 latest_marker 为准，支持 N 个交易日内限制）。"""
    if not isinstance(analysis, dict) or analysis.get("error"):
        return None
    marker = analysis.get("latest_marker")
    if not isinstance(marker, dict):
        return None
    sig_type = str(marker.get("type") or "").strip()
    if sig_type not in allowed_buy_types:
        return None
    sig_date = str(marker.get("date") or "")
    ok, days_ago = evaluate_signal_recency_days(
        sig_date,
        analysis.get("kline"),
        max_signal_days,
        ref_date=ref_date,
    )
    if not ok:
        return None
    return {
        "period": period,
        "period_label": _period_label(period),
        "signal_type": sig_type,
        "signal_label": str(marker.get("label") or sig_type),
        "signal_date": sig_date,
        "days_ago": days_ago,
        "signal_price": marker.get("price"),
        "desc": str(marker.get("desc") or ""),
        "target1": analysis.get("target1"),
        "stop_loss": analysis.get("stop_loss"),
        "risk_reward": analysis.get("risk_reward"),
    }


def run_chan_stock_screen(
    raw_params: Any,
    progress_cb: Any | None = None,
) -> dict[str, Any]:
    """执行完整多条件个股选股：指数池 -> 换手率初筛 -> 放量/波动率精筛 -> 多周期缠论买点扫描。"""
    from market_http import fetch_kline_rows
    from strategy2_watch import get_chan_analysis_chart_data

    params = normalize_screen_params(raw_params)
    t0 = time.perf_counter()

    def _emit(pct: int, stage: str, **extra: Any) -> None:
        if progress_cb is not None:
            progress_cb(pct, stage, **extra)

    _emit(5, "加载指数成分股…")
    pool, universe_sources = build_universe_pool(params["universes"])
    total_universe = len(pool)

    _emit(15, f"批量拉取 {total_universe} 只股票实时换手率与行情…", total_universe=total_universe)
    snapshots = _fetch_batch_stock_snapshots([x["symbol"] for x in pool])

    stage1_candidates: list[dict[str, Any]] = []
    for item in pool:
        snap = snapshots.get(item["symbol"])
        if not snap:
            continue
        if not in_optional_range(snap.get("turnover_pct"), params["turnover_min"], params["turnover_max"]):
            continue
        stage1_candidates.append({**item, "name": snap.get("name") or item["name"], "snap": snap})

    after_turnover = len(stage1_candidates)
    _emit(
        35,
        f"换手率初筛剩余 {after_turnover}/{total_universe} 只，计算较前一日放量与波动率…",
        after_turnover=after_turnover,
    )

    daily_need = 640 if "daily" in params["periods"] else 40
    stage2_candidates: list[dict[str, Any]] = []

    def _eval_daily(cand: dict[str, Any]) -> dict[str, Any] | None:
        sym = cand["symbol"]
        rows = fetch_kline_rows(sym, "daily", count=daily_need, start_date="2024-01-01")
        metrics = compute_daily_quant_metrics(rows, cand["snap"])
        if not metrics:
            return None
        if not in_optional_range(metrics["vol_ratio"], params["vol_ratio_min"], params["vol_ratio_max"]):
            return None
        if not in_optional_range(metrics["volatility_pct"], params["volatility_min"], params["volatility_max"]):
            return None
        return {**cand, "metrics": metrics, "daily_rows": rows if daily_need >= 640 else None}

    with ThreadPoolExecutor(max_workers=10, thread_name_prefix="chan-stk-day") as ex:
        futs = [ex.submit(_eval_daily, c) for c in stage1_candidates]
        done_cnt = 0
        for fut in as_completed(futs):
            done_cnt += 1
            if done_cnt % 40 == 0:
                pct = 35 + int((done_cnt / max(after_turnover, 1)) * 25)
                _emit(pct, f"量价指标过滤中 ({done_cnt}/{after_turnover})…")
            try:
                res = fut.result()
                if res is not None:
                    stage2_candidates.append(res)
            except Exception:
                pass

    after_vol_filters = len(stage2_candidates)
    _emit(
        62,
        f"放量与波动率过滤后剩 {after_vol_filters} 只，正在扫描缠论多周期买点…",
        after_vol_filters=after_vol_filters,
    )

    allowed_buys = set(params["buy_types"])
    periods = params["periods"]
    matched_results: list[dict[str, Any]] = []

    def _scan_chan(cand: dict[str, Any]) -> dict[str, Any] | None:
        sym = cand["symbol"]
        snap = cand["snap"]
        hits: list[dict[str, Any]] = []
        quote_payload = {
            "symbol": sym,
            "code": cand["code"],
            "name": cand["name"],
            "digits": 2,
            "is_etf": False,
            "session": snap.get("session", ""),
            "last_price": snap["last_price"],
            "change_pct": snap["change_pct"],
            "open": snap["open"],
            "high": snap["high"],
            "low": snap["low"],
            "prev_close": snap["prev_close"],
            "volume": snap["vol_lots"],
        }
        for period in periods:
            analysis = get_chan_analysis_chart_data(
                sym,
                period=period,
                quote=quote_payload,
                intraday_count=1200,
                retain_invalidated=False,
            )
            hit = match_chan_period_result(
                analysis,
                period,
                allowed_buys,
                max_signal_days=params.get("signal_days"),
            )
            if hit:
                hits.append(hit)
        if not hits:
            return None
        primary = hits[0]
        return {
            "symbol": sym,
            "code": cand["code"],
            "name": cand["name"],
            "universes": cand["universes"],
            "last_price": snap["last_price"],
            "prev_close": snap.get("prev_close"),
            "open": snap.get("open"),
            "high": snap.get("high"),
            "low": snap.get("low"),
            "amount_yi": snap.get("amount_yi", 0.0),
            "change_pct": snap["change_pct"],
            "turnover_pct": snap["turnover_pct"],
            "vol_ratio": cand["metrics"]["vol_ratio"],
            "volatility_pct": cand["metrics"]["volatility_pct"],
            "amplitude_pct": snap["amplitude_pct"],
            "matched_signals": hits,
            "primary_period": primary["period"],
            "primary_period_label": primary["period_label"],
            "signal_type": primary["signal_type"],
            "signal_label": primary["signal_label"],
            "signal_date": primary["signal_date"],
            "target1": primary.get("target1"),
            "stop_loss": primary.get("stop_loss"),
            "risk_reward": primary.get("risk_reward"),
            "desc": primary.get("desc"),
        }

    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="chan-stk-scan") as ex:
        futs = [ex.submit(_scan_chan, c) for c in stage2_candidates]
        scanned = 0
        for fut in as_completed(futs):
            scanned += 1
            if scanned % 10 == 0 or scanned == after_vol_filters:
                pct = 62 + int((scanned / max(after_vol_filters, 1)) * 35)
                _emit(pct, f"缠论多周期买点扫描 ({scanned}/{after_vol_filters})，已命中 {len(matched_results)} 只…", scanned_chan=scanned)
            try:
                res = fut.result()
                if res is not None:
                    matched_results.append(res)
            except Exception:
                pass

    matched_results.sort(key=lambda r: (str(r.get("signal_date") or ""), float(r.get("vol_ratio") or 0.0)), reverse=True)
    elapsed_sec = round(time.perf_counter() - t0, 2)
    return {
        "status": "ok",
        "params": params,
        "universe_sources": universe_sources,
        "total_universe": total_universe,
        "after_turnover": after_turnover,
        "after_vol_filters": after_vol_filters,
        "matched_count": len(matched_results),
        "elapsed_sec": elapsed_sec,
        "updated_at": _now_str(),
        "results": matched_results[:200],
    }


class _ChanStockScreenManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = False
        self._percent = 0
        self._stage = "尚未启动筛选"
        self._counts: dict[str, int] = {}
        self._last_payload: dict[str, Any] = self._load_cached()
        self._error = ""

    def _load_cached(self) -> dict[str, Any]:
        if SCREEN_LAST_CACHE.is_file():
            try:
                data = json.loads(SCREEN_LAST_CACHE.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    return data
            except Exception:
                pass
        return {
            "status": "ok",
            "params": normalize_screen_params({}),
            "results": [],
            "matched_count": 0,
            "updated_at": "",
        }

    def start_screen(self, raw_params: Any) -> dict[str, Any]:
        params = normalize_screen_params(raw_params)
        with self._lock:
            if self._running:
                return self.get_status()
            self._running = True
            self._percent = 2
            self._stage = "正在启动个股缠论多因子筛选…"
            self._counts = {}
            self._error = ""

        def _worker() -> None:
            def _progress(pct: int, stage: str, **extra: Any) -> None:
                with self._lock:
                    self._percent = max(0, min(99, int(pct)))
                    self._stage = stage
                    for k, v in extra.items():
                        if isinstance(v, int):
                            self._counts[k] = v

            try:
                payload = run_chan_stock_screen(params, progress_cb=_progress)
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                try:
                    SCREEN_LAST_CACHE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
                with self._lock:
                    self._last_payload = payload
                    self._percent = 100
                    self._stage = f"筛选完成：命中 {payload['matched_count']} 只标的（耗时 {payload['elapsed_sec']}s）"
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._error = str(exc)
                    self._stage = f"筛选失败: {exc}"
            finally:
                with self._lock:
                    self._running = False

        threading.Thread(target=_worker, name="chan-stock-screen", daemon=True).start()
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "ok",
                "running": self._running,
                "percent": self._percent,
                "stage": self._stage,
                "error": self._error,
                **self._counts,
                "payload": self._last_payload,
            }


ChanStockScreenManager = _ChanStockScreenManager()
