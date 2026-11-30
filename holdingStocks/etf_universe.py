"""ETF 专项标的池与行情服务 (ETF Universe & Market Quotes).

提供全面的 A 股 ETF 核心标的池定义，涵盖宽基指数、核心行业、红利策略、跨境海外与大宗固收等。
支持 T+0 / T+1 交易制度标注、费率说明及批量拉取实时快照。
"""

from __future__ import annotations

import json
import re
import urllib.request
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any


def is_etf_code(code_or_symbol: str, name: str = "") -> bool:
    """全局判定是否为 ETF / LOF 基金（A股报价变动单位 0.001，保留 3 位小数）。"""
    s = str(code_or_symbol or "").strip()
    n = str(name or "").strip()
    if "etf" in s.lower() or "etf" in n.lower() or "lof" in s.lower() or "lof" in n.lower() or "基金" in n:
        return True
    m = re.search(r"\d{6}", s)
    if m:
        c = m.group(0)
        if c.startswith(("51", "56", "58", "50", "15", "16")):
            return True
    return False


def price_digits_of(code_or_symbol: str = "", name: str = "", tick: float | None = None) -> int:
    """标的价格小数位数：ETF/LOF 统一 3 位，普通股票 2 位。"""
    if is_etf_code(code_or_symbol, name):
        return 3
    if tick is not None and tick > 0 and tick < 0.01:
        return 3
    return 2


# 权威核心 ETF 基础池定义（包含 T+0 / T+1 结算规则、费率及跟踪指数）
ETF_CATALOG = [
    # 1. 宽基指数 (T+1)
    {"code": "510300", "symbol": "sh510300", "name": "沪深300ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "沪深300指数", "expense": "0.15%"},
    {"code": "510500", "symbol": "sh510500", "name": "中证500ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "中证500指数", "expense": "0.15%"},
    {"code": "512100", "symbol": "sh512100", "name": "中证1000ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "中证1000指数", "expense": "0.50%"},
    {"code": "563000", "symbol": "sh563000", "name": "中证2000ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "中证2000指数", "expense": "0.50%"},
    {"code": "159915", "symbol": "sz159915", "name": "创业板ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "创业板指", "expense": "0.15%"},
    {"code": "588000", "symbol": "sh588000", "name": "科创50ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "科创50指数", "expense": "0.50%"},
    {"code": "588080", "symbol": "sh588080", "name": "科创板100ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "科创100指数", "expense": "0.50%"},
    {"code": "159781", "symbol": "sz159781", "name": "双创50ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "科创创业50", "expense": "0.50%"},
    {"code": "510050", "symbol": "sh510050", "name": "上证50ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "上证50指数", "expense": "0.15%"},
    {"code": "159338", "symbol": "sz159338", "name": "中证A500ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "中证A500指数", "expense": "0.15%"},
    {"code": "588880", "symbol": "sh588880", "name": "北证50成份ETF", "category": "宽基指数", "settlement": "T+1", "index_name": "北证50指数", "expense": "0.50%"},

    # 2. 行业与主题 (T+1)
    {"code": "512480", "symbol": "sh512480", "name": "半导体ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中华半导体", "expense": "0.50%"},
    {"code": "159995", "symbol": "sz159995", "name": "芯片ETF", "category": "行业主题", "settlement": "T+1", "index_name": "国证芯片", "expense": "0.50%"},
    {"code": "512880", "symbol": "sh512880", "name": "证券ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证全指证券公司", "expense": "0.50%"},
    {"code": "512800", "symbol": "sh512800", "name": "银行ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证银行指数", "expense": "0.50%"},
    {"code": "512010", "symbol": "sh512010", "name": "医药ETF", "category": "行业主题", "settlement": "T+1", "index_name": "沪深300医药卫生", "expense": "0.50%"},
    {"code": "512170", "symbol": "sh512170", "name": "医疗ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证医疗指数", "expense": "0.50%"},
    {"code": "515030", "symbol": "sh515030", "name": "新能源车ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证新能源汽车", "expense": "0.50%"},
    {"code": "515790", "symbol": "sh515790", "name": "光伏ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证光伏产业", "expense": "0.50%"},
    {"code": "512660", "symbol": "sh512660", "name": "军工ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证军工指数", "expense": "0.50%"},
    {"code": "512720", "symbol": "sh512720", "name": "计算机ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证计算机主题", "expense": "0.50%"},
    {"code": "515070", "symbol": "sh515070", "name": "AI智能ETF", "category": "行业主题", "settlement": "T+1", "index_name": "CS人工智", "expense": "0.50%"},
    {"code": "562500", "symbol": "sh562500", "name": "机器人ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证机器人指数", "expense": "0.50%"},
    {"code": "512980", "symbol": "sh512980", "name": "传媒ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证传媒指数", "expense": "0.50%"},
    {"code": "159869", "symbol": "sz159869", "name": "游戏ETF", "category": "行业主题", "settlement": "T+1", "index_name": "国证游戏动漫", "expense": "0.50%"},
    {"code": "159928", "symbol": "sz159928", "name": "主要消费ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证主要消费", "expense": "0.50%"},
    {"code": "512400", "symbol": "sh512400", "name": "有色金属ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证有色金属", "expense": "0.50%"},
    {"code": "515220", "symbol": "sh515220", "name": "煤炭ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证煤炭指数", "expense": "0.50%"},
    {"code": "515210", "symbol": "sh515210", "name": "钢铁ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证钢铁指数", "expense": "0.50%"},
    {"code": "512690", "symbol": "sh512690", "name": "酒ETF", "category": "行业主题", "settlement": "T+1", "index_name": "中证酒指数", "expense": "0.50%"},

    # 3. 红利低波与央企策略 (T+1)
    {"code": "512890", "symbol": "sh512890", "name": "红利低波ETF", "category": "红利策略", "settlement": "T+1", "index_name": "中证红利低波动", "expense": "0.20%"},
    {"code": "510880", "symbol": "sh510880", "name": "红利ETF", "category": "红利策略", "settlement": "T+1", "index_name": "上证红利指数", "expense": "0.50%"},
    {"code": "561580", "symbol": "sh561580", "name": "央企红利ETF", "category": "红利策略", "settlement": "T+1", "index_name": "中证央企红利", "expense": "0.15%"},
    {"code": "515080", "symbol": "sh515080", "name": "中证红利ETF", "category": "红利策略", "settlement": "T+1", "index_name": "中证红利指数", "expense": "0.20%"},
    {"code": "515180", "symbol": "sh515180", "name": "红利低波100ETF", "category": "红利策略", "settlement": "T+1", "index_name": "红利低波100", "expense": "0.20%"},

    # 4. 跨境海外（全部支持 T+0 回转交易）
    {"code": "513130", "symbol": "sh513130", "name": "恒生科技ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "恒生科技指数", "expense": "0.20%"},
    {"code": "513330", "symbol": "sh513330", "name": "恒生互联网ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "恒生互联网科技", "expense": "0.20%"},
    {"code": "513050", "symbol": "sh513050", "name": "中概互联ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "中证海外中国互联网50", "expense": "0.50%"},
    {"code": "513060", "symbol": "sh513060", "name": "恒生医疗ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "恒生医疗保健", "expense": "0.20%"},
    {"code": "513100", "symbol": "sh513100", "name": "纳斯达克ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "纳斯达克100", "expense": "0.50%"},
    {"code": "513500", "symbol": "sh513500", "name": "标普500ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "标普500指数", "expense": "0.50%"},
    {"code": "513520", "symbol": "sh513520", "name": "日经225ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "日经225指数", "expense": "0.25%"},
    {"code": "513030", "symbol": "sh513030", "name": "德国ETF", "category": "跨境海外", "settlement": "T+0", "index_name": "德国DAX30", "expense": "0.80%"},

    # 5. 大宗商品与固收（全部支持 T+0 回转交易）
    {"code": "518880", "symbol": "sh518880", "name": "黄金ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "上海金现货", "expense": "0.15%"},
    {"code": "159934", "symbol": "sz159934", "name": "黄金基金ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "上海黄金现货", "expense": "0.30%"},
    {"code": "159985", "symbol": "sz159985", "name": "豆粕ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "大商所豆粕期货", "expense": "0.60%"},
    {"code": "159930", "symbol": "sz159930", "name": "能源化工ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "易盛能化指数", "expense": "0.60%"},
    {"code": "511010", "symbol": "sh511010", "name": "国债ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "上证5年期国债", "expense": "0.30%"},
    {"code": "511380", "symbol": "sh511380", "name": "可转债ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "中证转债及可交换债", "expense": "0.20%"},
    {"code": "511880", "symbol": "sh511880", "name": "银华日利ETF", "category": "大宗固收", "settlement": "T+0", "index_name": "场内货币市场基金", "expense": "0.15%"},
]

# 索引映射表，方便 O(1) 检索
_ETF_MAP: dict[str, dict[str, Any]] = {}
for _item in ETF_CATALOG:
    _ETF_MAP[_item["code"]] = _item
    _ETF_MAP[_item["symbol"]] = _item


def get_etf_meta(code_or_symbol: str) -> dict[str, Any] | None:
    """获取指定 ETF 标的的元数据（分类、结算方式、跟踪指数、管理费率）。"""
    raw = str(code_or_symbol or "").strip().lower()
    c = "".join(ch for ch in raw if ch.isdigit()).zfill(6)[-6:]
    return _ETF_MAP.get(c) or _ETF_MAP.get(raw)


def is_etf_t0(code_or_symbol: str) -> bool:
    """判定指定标的是否为 T+0 回转交易标的（跨境/黄金大宗/国债/货币均为 T+0）。"""
    meta = get_etf_meta(code_or_symbol)
    if meta:
        return meta.get("settlement") == "T+0"
    raw = str(code_or_symbol or "").strip().lower()
    # 常用 T+0 代码前缀经验规则
    c = "".join(ch for ch in raw if ch.isdigit()).zfill(6)[-6:]
    if c.startswith(("513", "15998", "518", "15993", "511")):
        return True
    return False


_QUOTE_LOCK = threading.Lock()
_QUOTE_CACHE: list[dict[str, Any]] = []
_QUOTE_CACHE_AT = 0.0
_QUOTE_CACHE_TTL = 5.0


def fetch_etf_batch_quotes() -> list[dict[str, Any]]:
    """短时复用完整报价；同一时刻只刷新一次，不将失败报价缓存为零。"""
    global _QUOTE_CACHE, _QUOTE_CACHE_AT
    with _QUOTE_LOCK:
        if _QUOTE_CACHE and time.monotonic() - _QUOTE_CACHE_AT < _QUOTE_CACHE_TTL:
            return [dict(row) for row in _QUOTE_CACHE]
        rows = _fetch_etf_batch_quotes()
        if rows and all(row["last_price"] > 0 for row in rows):
            _QUOTE_CACHE = [dict(row) for row in rows]
            _QUOTE_CACHE_AT = time.monotonic()
        return rows


def _fetch_etf_batch_quotes() -> list[dict[str, Any]]:
    """批量从腾讯行情源拉取 ETF 最新报价（带 501/WAF 熔断与多域名备选）。"""
    try:
        from holdingStocks.market_http import fetch_qt_lines
    except ImportError:
        from market_http import fetch_qt_lines
    symbols = [it["symbol"] for it in ETF_CATALOG]
    batch_size = 30
    quote_map: dict[str, dict[str, Any]] = {}

    def fetch_chunk(chunk: list[str]) -> str:
        try:
            return fetch_qt_lines(",".join(chunk), timeout=4.5)
        except Exception:
            return ""

    chunks = [symbols[i : i + batch_size] for i in range(0, len(symbols), batch_size)]
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="etf-quotes") as executor:
        contents = list(executor.map(fetch_chunk, chunks))
    for content in contents:
        try:
            for line in content.split(";"):
                line = line.strip()
                if not line or "~" not in line:
                    continue
                parts = line.split("~")
                sym = parts[0].split("=")[0].replace("v_", "").strip()
                name = parts[1] if len(parts) > 1 else sym
                code = parts[2] if len(parts) > 2 else sym[2:]
                last_price = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
                prev_close = float(parts[4]) if len(parts) > 4 and parts[4] else 0.0
                open_px = float(parts[5]) if len(parts) > 5 and parts[5] else 0.0
                vol_lots = float(parts[6]) if len(parts) > 6 and parts[6] else 0.0
                high_px = float(parts[33]) if len(parts) > 33 and parts[33] else max(last_price, open_px)
                low_px = float(parts[34]) if len(parts) > 34 and parts[34] else (min(last_price, open_px) if open_px > 0 else last_price)
                amount_wan = float(parts[37]) if len(parts) > 37 and parts[37] else 0.0
                turnover_pct = float(parts[38]) if len(parts) > 38 and parts[38] else 0.0

                chg_pct = round(((last_price - prev_close) / prev_close) * 100, 2) if prev_close > 0 else 0.0

                quote_map[sym] = {
                    "name": name,
                    "code": code,
                    "last_price": round(last_price, 3),
                    "prev_close": round(prev_close, 3),
                    "open": round(open_px, 3),
                    "high": round(high_px, 3),
                    "low": round(low_px, 3),
                    "change_pct": chg_pct,
                    "amount_wan": round(amount_wan, 1),
                    "turnover_pct": turnover_pct,
                }
        except Exception:
            pass

    missing_syms = [s for s in symbols if s not in quote_map or float(quote_map[s].get("last_price") or 0) <= 0]
    if missing_syms:
        try:
            try:
                from holdingStocks.quote_feed import fetch_sina_batch
            except ImportError:
                from quote_feed import fetch_sina_batch
            sina_quotes = fetch_sina_batch(missing_syms, timeout=5)
            for sym in missing_syms:
                sq = sina_quotes.get(sym)
                if not sq:
                    continue
                last_price = float(sq.get("last") or sq.get("price") or 0.0)
                prev_close = float(sq.get("prev_close") or 0.0)
                open_px = float(sq.get("open") or 0.0)
                if last_price <= 0:
                    continue
                raw_chg = sq.get("day_chg_pct")
                chg_pct = round(float(raw_chg), 2) if raw_chg is not None else (
                    round(((last_price - prev_close) / prev_close) * 100, 2) if prev_close > 0 else 0.0
                )
                quote_map[sym] = {
                    "name": str(sq.get("name") or sym),
                    "code": sym[2:],
                    "last_price": round(last_price, 3),
                    "prev_close": round(prev_close, 3),
                    "open": round(open_px, 3),
                    "high": round(float(sq.get("high") or max(last_price, open_px)), 3),
                    "low": round(float(sq.get("low") or (min(last_price, open_px) if open_px > 0 else last_price)), 3),
                    "change_pct": chg_pct,
                    "amount_wan": round(float(sq.get("amount") or 0.0) / 10000.0, 1),
                    "turnover_pct": 0.0,
                }
        except Exception:
            pass

    # 合并基础信息与最新报价
    results = []
    for base in ETF_CATALOG:
        sym = base["symbol"]
        q = quote_map.get(sym, {})
        merged = {
            **base,
            "name": q.get("name") or base["name"],
            "last_price": q.get("last_price", 0.0),
            "prev_close": q.get("prev_close", 0.0),
            "open": q.get("open", 0.0),
            "high": q.get("high", 0.0),
            "low": q.get("low", 0.0),
            "change_pct": q.get("change_pct", 0.0),
            "amount_wan": q.get("amount_wan", 0.0),
            "turnover_pct": q.get("turnover_pct", 0.0),
        }
        results.append(merged)

    return results
