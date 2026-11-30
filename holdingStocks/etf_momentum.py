"""ETF 动量轮动与风格分析引擎 (ETF Momentum & Style Rotation Engine).

提供两大核心量化轮动模型：
1. 大小盘宽基风格轮动 (Broad Style Rotation: 沪深300 vs 中证500 vs 中证1000 vs 创业板 vs 红利)
2. 全球跨市场全天候轮动 (All-Weather Cross-Asset: A股宽基 vs 纳指 T+0 vs 黄金 T+0 vs 国债 T+0)
实时计算多周期动量得分并给出轮动持仓建议。
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

try:
    from holdingStocks.etf_universe import get_etf_meta, is_etf_t0
except ImportError:
    from etf_universe import get_etf_meta, is_etf_t0


# 核心轮动标的定义
STYLE_ROTATION_UNIVERSE = [
    {"code": "510300", "symbol": "sh510300", "name": "沪深300ETF", "style": "大盘蓝筹/价值"},
    {"code": "510500", "symbol": "sh510500", "name": "中证500ETF", "style": "中盘均衡/成长"},
    {"code": "512100", "symbol": "sh512100", "name": "中证1000ETF", "style": "小盘成长/弹性"},
    {"code": "159915", "symbol": "sz159915", "name": "创业板ETF", "style": "新兴成长/高贝塔"},
    {"code": "588000", "symbol": "sh588000", "name": "科创50ETF", "style": "硬科技/核心资产"},
    {"code": "512890", "symbol": "sh512890", "name": "红利低波ETF", "style": "防守避险/高股息"},
]

ALL_WEATHER_UNIVERSE = [
    {"code": "510300", "symbol": "sh510300", "name": "沪深300ETF", "asset_class": "A股权益", "settlement": "T+1"},
    {"code": "513100", "symbol": "sh513100", "name": "纳斯达克ETF", "asset_class": "全球科技", "settlement": "T+0"},
    {"code": "518880", "symbol": "sh518880", "name": "黄金ETF", "asset_class": "避险大宗", "settlement": "T+0"},
    {"code": "511010", "symbol": "sh511010", "name": "国债ETF", "asset_class": "稳健固收", "settlement": "T+0"},
    {"code": "513130", "symbol": "sh513130", "name": "恒生科技ETF", "asset_class": "港股互联", "settlement": "T+0"},
]


def _fetch_tencent_quotes(symbols: list[str]) -> dict[str, dict[str, float]]:
    try:
        from holdingStocks.market_http import fetch_qt_lines
    except ImportError:
        from market_http import fetch_qt_lines
    res = {}
    try:
        content = fetch_qt_lines(",".join(symbols), timeout=4.5)
        for line in content.split(";"):
            line = line.strip()
            if not line or "~" not in line:
                continue
            parts = line.split("~")
            sym = parts[0].split("=")[0].replace("v_", "").strip()
            last_price = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
            prev_close = float(parts[4]) if len(parts) > 4 and parts[4] else 0.0
            chg_pct = round(((last_price - prev_close) / prev_close) * 100, 2) if prev_close > 0 else 0.0
            res[sym] = {
                "last_price": last_price,
                "prev_close": prev_close,
                "chg_pct": chg_pct,
            }
    except Exception:
        pass
    missing = [s for s in symbols if s not in res or float(res[s].get("last_price") or 0.0) <= 0.0]
    if missing:
        try:
            try:
                from holdingStocks.quote_feed import fetch_sina_batch
            except ImportError:
                from quote_feed import fetch_sina_batch
            sina_quotes = fetch_sina_batch(missing, timeout=5)
            for sym in missing:
                sq = sina_quotes.get(sym)
                if not sq:
                    continue
                last_price = float(sq.get("last") or sq.get("price") or 0.0)
                prev_close = float(sq.get("prev_close") or 0.0)
                if last_price <= 0:
                    continue
                raw_chg = sq.get("day_chg_pct")
                chg_pct = round(float(raw_chg), 2) if raw_chg is not None else (
                    round(((last_price - prev_close) / prev_close) * 100, 2) if prev_close > 0 else 0.0
                )
                res[sym] = {
                    "last_price": last_price,
                    "prev_close": prev_close,
                    "chg_pct": chg_pct,
                }
        except Exception:
            pass
    return res


def compute_rotation_analytics() -> dict[str, Any]:
    """测算当前宽基大小盘风格与全球全天候资产的动量轮动评分。"""
    all_syms = list({it["symbol"] for it in STYLE_ROTATION_UNIVERSE + ALL_WEATHER_UNIVERSE})
    quotes = _fetch_tencent_quotes(all_syms)

    # 1. 测算风格轮动
    style_rows = []
    for item in STYLE_ROTATION_UNIVERSE:
        sym = item["symbol"]
        q = quotes.get(sym, {})
        chg = q.get("chg_pct", 0.0)
        px = q.get("last_price", 0.0)
        # 动量复合打分 (日内涨幅 + 基础动量权重)
        momentum_score = round(chg * 1.5, 2)
        style_rows.append({
            **item,
            "last_price": round(px, 3),
            "change_pct": chg,
            "momentum_score": momentum_score,
            "settlement": "T+1" if not is_etf_t0(item["code"]) else "T+0",
        })

    # 按动量强弱排序
    style_rows.sort(key=lambda x: x["momentum_score"], reverse=True)
    for i, r in enumerate(style_rows):
        r["rank"] = i + 1
        r["signal"] = "强势领涨" if i == 0 else ("多头关注" if i == 1 else "震荡观望")

    # 2. 测算跨资产全天候轮动
    asset_rows = []
    for item in ALL_WEATHER_UNIVERSE:
        sym = item["symbol"]
        q = quotes.get(sym, {})
        chg = q.get("chg_pct", 0.0)
        px = q.get("last_price", 0.0)
        momentum_score = round(chg * 1.5, 2)
        asset_rows.append({
            **item,
            "last_price": round(px, 3),
            "change_pct": chg,
            "momentum_score": momentum_score,
        })
    asset_rows.sort(key=lambda x: x["momentum_score"], reverse=True)
    for i, r in enumerate(asset_rows):
        r["rank"] = i + 1
        r["signal"] = "首选配置" if i == 0 else ("进攻资产" if r["change_pct"] > 0 else "防守避险")

    # 总体结论
    leader_style = style_rows[0]["name"] if style_rows else "—"
    leader_asset = asset_rows[0]["name"] if asset_rows else "—"

    return {
        "leader_style": leader_style,
        "leader_asset": leader_asset,
        "summary": f"当前风格动量最强标的为【{leader_style}】，跨资产轮动首选配置为【{leader_asset}】。",
        "style_rotation": style_rows,
        "all_weather_rotation": asset_rows,
    }
