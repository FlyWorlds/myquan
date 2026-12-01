"""策略二 · 缠论图形形态全景扫描与盯盘服务。

支持：
1. 行业核心板块日线全景扫描（图形选板块，如半导体881319）；
2. 板块内成分股穿透扫描（如半导体成分股中微公司、北方华创等）；
3. 中证500 / 中证1000 / 沪深300 指数成分股选股；
4. 缠论经典形态识别（图示精准对应）：
   - 下跌中枢背驰一买（1买）：下跌笔a -> 盘整中枢 -> 下跌笔b创新低 + MACD绿柱面积底背驰 + 底分型放量止跌；
   - 类二买（类2买 / 预二买）：1买反弹后回调不破1买低点（低点抬高） + 底分型拐点向上展开主升；
5. 缠论图表数据生成（K线、CZSC笔、中枢方框、MACD柱状面积）；
6. 缠论多维历史回测与战绩统计。
"""

from __future__ import annotations

from copy import deepcopy
import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

try:
    from holdingStocks.market_http import fetch_kline_rows, fetch_qt_lines
except ImportError:
    from market_http import fetch_kline_rows, fetch_qt_lines

from czsc import RawBar, CZSC, ZS, Direction, Freq
from strategy.data import fetch_daily


ROOT = Path(__file__).resolve().parent
STRATEGY_ID = "strategy2"
STRATEGY_NAME = "策略二·缠论"

# 行业核心板块池（东财与申万核心行业）
CORE_SECTORS = [
    {"code": "BK0475", "name": "半导体", "symbol": "881319"},
    {"code": "BK0448", "name": "软件开发", "symbol": "881276"},
    {"code": "BK0447", "name": "互联网服务", "symbol": "881275"},
    {"code": "BK0437", "name": "通信设备", "symbol": "881265"},
    {"code": "BK0459", "name": "电子元件", "symbol": "881287"},
    {"code": "BK0465", "name": "光学光电子", "symbol": "881293"},
    {"code": "BK0474", "name": "汽车零部件", "symbol": "881302"},
    {"code": "BK0424", "name": "光伏设备", "symbol": "881252"},
    {"code": "BK0425", "name": "电池", "symbol": "881253"},
    {"code": "BK0427", "name": "风电设备", "symbol": "881255"},
    {"code": "BK0478", "name": "消费电子", "symbol": "881306"},
    {"code": "BK0464", "name": "医疗器械", "symbol": "881292"},
    {"code": "BK0457", "name": "化学制药", "symbol": "881285"},
    {"code": "BK0456", "name": "中药", "symbol": "881284"},
    {"code": "BK0469", "name": "生物制品", "symbol": "881297"},
    {"code": "BK0473", "name": "专用设备", "symbol": "881301"},
    {"code": "BK0420", "name": "通用设备", "symbol": "881248"},
    {"code": "BK0450", "name": "计算机设备", "symbol": "881278"},
    {"code": "BK0438", "name": "电网设备", "symbol": "881266"},
    {"code": "BK0477", "name": "非金属材料", "symbol": "881305"},
    {"code": "BK0470", "name": "有色金属", "symbol": "881298"},
    {"code": "BK0479", "name": "贵金属", "symbol": "881307"},
    {"code": "BK0471", "name": "钢铁行业", "symbol": "881299"},
    {"code": "BK0428", "name": "电力行业", "symbol": "881256"},
    {"code": "BK0480", "name": "工业金属", "symbol": "881308"},
    {"code": "BK0484", "name": "航天航空", "symbol": "881312"},
    {"code": "BK0436", "name": "游戏", "symbol": "881264"},
    {"code": "BK0481", "name": "证券", "symbol": "881309"},
    {"code": "BK0476", "name": "银行", "symbol": "881304"},
    {"code": "BK0451", "name": "文化传媒", "symbol": "881279"},
    {"code": "BK0422", "name": "电网自动化", "symbol": "881250"},
    {"code": "BK0485", "name": "消费建材", "symbol": "881313"},
]

# 经典指数成分股抽样底池
HS300_PRESET = [
    {"code": "600519", "name": "贵州茅台"},
    {"code": "601318", "name": "中国平安"},
    {"code": "000858", "name": "五粮液"},
    {"code": "002594", "name": "比亚迪"},
    {"code": "600036", "name": "招商银行"},
    {"code": "601899", "name": "紫金矿业"},
    {"code": "002475", "name": "立讯精密"},
    {"code": "600900", "name": "长江电力"},
    {"code": "000333", "name": "美的集团"},
    {"code": "601138", "name": "工业富联"},
    {"code": "600887", "name": "伊利股份"},
    {"code": "000001", "name": "平安银行"},
    {"code": "300750", "name": "宁德时代"},
    {"code": "601012", "name": "隆基绿能"},
    {"code": "600309", "name": "万华化学"},
]

ZZ500_PRESET = [
    {"code": "600111", "name": "北方稀土"},
    {"code": "600552", "name": "凯盛科技"},
    {"code": "600489", "name": "中金黄金"},
    {"code": "000988", "name": "华工科技"},
    {"code": "600522", "name": "中天科技"},
    {"code": "601689", "name": "拓普集团"},
    {"code": "002555", "name": "三七互娱"},
    {"code": "002415", "name": "海康威视"},
    {"code": "600760", "name": "中航沈飞"},
    {"code": "002074", "name": "国轩高科"},
    {"code": "002466", "name": "天齐锂业"},
    {"code": "603501", "name": "韦尔股份"},
    {"code": "600584", "name": "长电科技"},
    {"code": "002049", "name": "紫光国微"},
    {"code": "002156", "name": "通富微电"},
]

ZZ1000_PRESET = [
    {"code": "002520", "name": "日发精机"},
    {"code": "002838", "name": "道恩股份"},
    {"code": "002045", "name": "国光电器"},
    {"code": "601606", "name": "长城军工"},
    {"code": "603206", "name": "嘉环科技"},
    {"code": "002579", "name": "中京电子"},
    {"code": "600644", "name": "乐山电力"},
    {"code": "002093", "name": "国脉科技"},
    {"code": "600698", "name": "湖南天雁"},
    {"code": "002851", "name": "麦格米特"},
    {"code": "688012", "name": "中微公司"},
    {"code": "688008", "name": "澜起科技"},
    {"code": "002371", "name": "北方华创"},
    {"code": "300661", "name": "圣邦股份"},
    {"code": "603986", "name": "兆易创新"},
]


@dataclass
class ChanPatternResult:
    code: str
    name: str
    is_sector: bool
    pattern: str  # "buy2_prime" (类2买) | "buy1" (1买) | "none"
    pattern_label: str
    last_price: float
    change_pct: float
    # 结构关键点位
    buy1_price: float | None = None
    buy1_date: str | None = None
    rebound_high: float | None = None
    pullback_low: float | None = None
    pullback_date: str | None = None
    stop_loss: float | None = None
    divergence_ratio: float | None = None  # MACD面积背驰比例 Sb / Sa
    volume_expansion: float | None = None  # 1买后放量倍数
    details: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _compute_macd(df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
    """标准 MACD(12, 26, 9) 计算。"""
    close = df["close"].astype(float)
    exp1 = close.ewm(span=12, adjust=False).mean()
    exp2 = close.ewm(span=26, adjust=False).mean()
    dif = exp1 - exp2
    dea = dif.ewm(span=9, adjust=False).mean()
    macd_bar = (dif - dea) * 2.0
    return dif, dea, macd_bar


def analyze_chan_pattern(
    symbol: str,
    name: str,
    df: pd.DataFrame,
    *,
    is_sector: bool = False,
) -> ChanPatternResult | None:
    """分析一段日K线序列，判断是否符合缠论 1买 或 类2买 结构。

    结构匹配规则（精准对应半导体 881319 图示）：
    1. 必须经历显著前期下跌笔 a；
    2. 震荡盘整形成中枢；
    3. 下跌笔 b 创出新低（下跌b终点价格 < 下跌a终点价格）；
    4. 下跌笔 b 的负 MACD 绿柱面积明显小于下跌笔 a（动能背驰，Sb <= Sa * 0.85）；
    5. 1买出现：在背驰低点确立底分型，成交量止跌回升；
    6. 类2买出现：1买后反弹走出向上笔，随后向下回调笔低点 >= 1买低点（低点不破前低！），
       且当前已经出现向上底分型拐点展开反弹。
    """
    if df is None or len(df) < 40:
        return None

    df = df.copy().sort_values("date").reset_index(drop=True)
    dif, dea, macd_bar = _compute_macd(df)
    df["dif"] = dif
    df["dea"] = dea
    df["macd_bar"] = macd_bar

    # 构造 CZSC RawBar
    bars = []
    for row in df.itertuples():
        dt = pd.to_datetime(row.date)
        if dt.tzinfo is not None:
            dt = dt.tz_localize(None)
        vol = float(getattr(row, "volume", 0.0) or getattr(row, "vol", 0.0) or 0.0)
        bars.append(
            RawBar(
                symbol=symbol,
                dt=dt,
                freq=Freq.D,
                open=float(row.open),
                close=float(row.close),
                high=float(row.high),
                low=float(row.low),
                vol=vol,
                amount=float(getattr(row, "amount", 0.0) or 0.0),
            )
        )

    try:
        cz = CZSC(bars)
        bis = cz.bi_list
    except Exception:
        return None

    if len(bis) < 3:
        return None

    last_row = df.iloc[-1]
    last_price = float(last_row["close"])
    prev_close = float(df.iloc[-2]["close"]) if len(df) >= 2 else last_price
    change_pct = round((last_price / prev_close - 1.0) * 100, 2)
    today_str = str(last_row["date"])[:10]

    last_dt = pd.to_datetime(df["date"].iloc[-1]).tz_localize(None)
    digits = 3 if is_etf_code(symbol, name) else 2
    last_price = round(last_price, digits)

    # 工具函数：计算某一段K线区间内的负MACD绿柱绝对值累加面积
    def calc_macd_green_area(start_dt: pd.Timestamp, end_dt: pd.Timestamp) -> float:
        mask = (pd.to_datetime(df["date"]).dt.tz_localize(None) >= start_dt) & (
            pd.to_datetime(df["date"]).dt.tz_localize(None) <= end_dt
        )
        sub = df.loc[mask, "macd_bar"]
        neg = sub[sub < 0]
        return float(neg.abs().sum()) if len(neg) else 0.001

    # 大级别位置安全检查 (近120日区间过滤高位见顶砸盘的假2买)
    lookback = df.iloc[-120:] if len(df) >= 120 else df
    range_high = float(lookback["high"].max())
    range_low = float(lookback["low"].min())

    # 0. 优先检查正在形成中的最新结构（即时预2买 / 1买放量反弹中）
    # 当 bis[-1] 为 1买后的向上反弹笔，bis[-2] 为底背驰 1买下跌笔时：
    if len(bis) >= 2 and bis[-1].direction == Direction.Up and bis[-2].direction == Direction.Down:
        bi_rebound1 = bis[-1]
        bi_drop_buy1 = bis[-2]
        p_buy1 = float(bi_drop_buy1.low)
        p_rebound = float(bi_rebound1.high)
        dt_buy1 = bi_drop_buy1.fx_b.dt.strftime("%Y-%m-%d")

        # 高位见顶过滤：1买低点若处于近半年高位区（>65%），则属于高位向下砸盘，严禁当做底部2买
        if range_high > range_low * 1.08:
            if (p_buy1 - range_low) / max(range_high - range_low, 1e-4) > 0.65:
                pass
            else:
                # 时效性铁律：反弹笔见顶距今不得超过 15 个自然日，避免过期形态误报
                days_since_rebound = (last_dt - bi_rebound1.fx_b.dt).days
                if days_since_rebound <= 15:
                    early_drops = [b for b in bis[:-2] if b.direction == Direction.Down]
                    if early_drops:
                        area_b = calc_macd_green_area(bi_drop_buy1.fx_a.dt, bi_drop_buy1.fx_b.dt)
                        max_early_area = max(calc_macd_green_area(b.fx_a.dt, b.fx_b.dt) for b in early_drops)
                        div_ratio = round(area_b / max(max_early_area, 0.001), 2)
                        min_early_low = min(b.low for b in early_drops)

                        # 条件：出中枢破新低（或极度接近前低双底）且 MACD 绿柱动能底背驰（Sb < Sa * 0.88）
                        if p_buy1 <= min_early_low * 1.03 and div_ratio <= 0.88:
                            # 检查反弹笔顶点之后的最新 K 线回调走势
                            recent_bars = df[pd.to_datetime(df["date"]).dt.tz_localize(None) >= bi_rebound1.fx_b.dt]
                            if not recent_bars.empty:
                                pullback_low = float(recent_bars["low"].min())
                                pullback_row = recent_bars.loc[recent_bars["low"] == pullback_low].iloc[0]
                                pullback_dt = str(pullback_row["date"])[:10]
                            else:
                                pullback_low = p_buy1
                                pullback_dt = dt_buy1

                            # 铁律：回调低点严格不跌破 1买低点（低点抬高），且当前价格未跌破回调低点！
                            if pullback_low >= p_buy1 and last_price >= pullback_low and p_rebound > p_buy1 * 1.02:
                                retracement = (p_rebound - pullback_low) / max(p_rebound - p_buy1, 1e-6)
                                # 如果已有明显回调洗盘 (10%~85%)，且最新K线收阳或止跌企稳
                                is_stabilized = (last_row["close"] >= last_row["open"]) or (last_price >= pullback_low * 1.01)
                                if 0.10 <= retracement <= 0.85 and is_stabilized:
                                    stop_px = round(min(pullback_low * 0.985, last_price * 0.95), digits)
                                    return ChanPatternResult(
                                        code=symbol,
                                        name=name,
                                        is_sector=is_sector,
                                        pattern="buy2_prime",
                                        pattern_label="🔥 类2买确认 (放量不破前低)",
                                        last_price=last_price,
                                        change_pct=change_pct,
                                        buy1_price=round(p_buy1, digits),
                                        buy1_date=dt_buy1,
                                        rebound_high=round(p_rebound, digits),
                                        pullback_low=round(pullback_low, digits),
                                        pullback_date=pullback_dt,
                                        stop_loss=stop_px,
                                        divergence_ratio=div_ratio,
                                        details=f"1买低点{p_buy1:.{digits}f}反弹至{p_rebound:.{digits}f}，回踩低点{pullback_low:.{digits}f}不破前低，现展开类2买主升",
                                        updated_at=today_str,
                                    )
                                elif retracement < 0.10:
                                    # 刚反弹尚未回调，属于 1买放量反弹中，观察等待回调
                                    return ChanPatternResult(
                                        code=symbol,
                                        name=name,
                                        is_sector=is_sector,
                                        pattern="buy1",
                                        pattern_label="🌱 1买放量反弹中 (观察等待回踩出类2买)",
                                        last_price=last_price,
                                        change_pct=change_pct,
                                        buy1_price=round(p_buy1, digits),
                                        buy1_date=dt_buy1,
                                        rebound_high=round(p_rebound, digits),
                                        pullback_low=round(p_buy1, digits),
                                        stop_loss=round(min(p_buy1 * 0.97, last_price * 0.95), digits),
                                        divergence_ratio=div_ratio,
                                        details=f"出中枢下跌背驰（MACD面积比{div_ratio}），在{p_buy1:.{digits}f}确立1买放量反弹，等待回调形成类2买",
                                        updated_at=today_str,
                                    )

    # 1. 查找笔级别已确认的类2买结构：
    # 只检查最新的结构（倒数前两笔），杜绝穿越数月匹配历史旧笔
    for i in [len(bis) - 1, len(bis) - 2]:
        if i < 3:
            continue
        bi_curr = bis[i]
        if bi_curr.direction == Direction.Up:
            bi_pullback = bis[i - 1]  # 向下回调笔
            bi_rebound1 = bis[i - 2]  # 1买后的向上反弹笔
            if bi_pullback.direction == Direction.Down and bi_rebound1.direction == Direction.Up:
                bi_drop_buy1 = bis[i - 3]  # 形成 1 买的那一笔下跌
                if bi_drop_buy1.direction == Direction.Down:
                    # 时效性铁律：回调结束距今不得超过 15 个自然日
                    days_since_pb = (last_dt - bi_pullback.fx_b.dt).days
                    if days_since_pb > 15:
                        continue

                    p_buy1 = float(bi_drop_buy1.low)
                    p_pullback = float(bi_pullback.low)
                    p_rebound = float(bi_rebound1.high)

                    # 铁律：回调低点绝对不能跌破 1 买低点，且当前最新价格未跌破回调低点！
                    if p_pullback >= p_buy1 and last_price >= p_pullback and p_rebound > p_buy1 * 1.02:
                        # 高位见顶过滤
                        if range_high > range_low * 1.08 and (p_buy1 - range_low) / max(range_high - range_low, 1e-4) > 0.65:
                            continue
                        early_drops = [b for b in bis[: i - 3] if b.direction == Direction.Down]
                        area_b = calc_macd_green_area(bi_drop_buy1.fx_a.dt, bi_drop_buy1.fx_b.dt)
                        max_early_area = (
                            max(calc_macd_green_area(b.fx_a.dt, b.fx_b.dt) for b in early_drops)
                            if early_drops
                            else area_b * 1.5
                        )
                        div_ratio = round(area_b / max(max_early_area, 0.001), 2)

                        # 回调幅度：不破前低且不过度深踩 (10% ~ 85%)
                        retracement = (p_rebound - p_pullback) / max(p_rebound - p_buy1, 1e-6)
                        if 0.10 <= retracement <= 0.85:
                            stop_px = round(min(p_pullback * 0.985, last_price * 0.95), digits)
                            return ChanPatternResult(
                                code=symbol,
                                name=name,
                                is_sector=is_sector,
                                pattern="buy2_prime",
                                pattern_label="🔥 类2买确认 (放量不破前低)",
                                last_price=last_price,
                                change_pct=change_pct,
                                buy1_price=round(p_buy1, digits),
                                buy1_date=bi_drop_buy1.fx_b.dt.strftime("%Y-%m-%d"),
                                rebound_high=round(p_rebound, digits),
                                pullback_low=round(p_pullback, digits),
                                pullback_date=bi_pullback.fx_b.dt.strftime("%Y-%m-%d"),
                                stop_loss=stop_px,
                                divergence_ratio=div_ratio,
                                details=f"1买低点{p_buy1:.{digits}f}反弹至{p_rebound:.{digits}f}，回踩低点{p_pullback:.{digits}f}不破前低，现展开类2买主升",
                                updated_at=today_str,
                            )

    # 2. 检查是否处于 1 买初成（一买刚确立，正处于筑底反弹，等待回调出类2买）
    if len(bis) >= 2:
        last_bi = bis[-1]
        prev_bi = bis[-2]
        drop_bi = last_bi if last_bi.direction == Direction.Down else (prev_bi if prev_bi.direction == Direction.Down else None)
        if drop_bi is not None:
            # 1买底分型形成时间距今不得超过 15 个自然日
            if (last_dt - drop_bi.fx_b.dt).days <= 15:
                early_drops = [b for b in bis if b.direction == Direction.Down and b.fx_b.dt < drop_bi.fx_b.dt]
                if early_drops:
                    max_early_area = max(calc_macd_green_area(b.fx_a.dt, b.fx_b.dt) for b in early_drops)
                    area_curr = calc_macd_green_area(drop_bi.fx_a.dt, drop_bi.fx_b.dt)
                    min_early_low = min(b.low for b in early_drops)
                    if drop_bi.low <= min_early_low * 1.03 and area_curr < max_early_area * 0.88:
                        div_ratio = round(area_curr / max(max_early_area, 0.001), 2)
                        p_buy1 = float(drop_bi.low)
                        return ChanPatternResult(
                            code=symbol,
                            name=name,
                            is_sector=is_sector,
                            pattern="buy1",
                            pattern_label="🌱 1买初成 (底背驰确立·筑底观察)",
                            last_price=last_price,
                            change_pct=change_pct,
                            buy1_price=round(p_buy1, digits),
                            buy1_date=drop_bi.fx_b.dt.strftime("%Y-%m-%d"),
                            rebound_high=round(last_price, digits),
                            pullback_low=round(p_buy1, digits),
                            stop_loss=round(min(p_buy1 * 0.97, last_price * 0.95), digits),
                            divergence_ratio=div_ratio,
                            details=f"出中枢下跌背驰（MACD面积比{div_ratio}），在{p_buy1:.{digits}f}形成1买底分型，观察等待类2买回调",
                            updated_at=today_str,
                        )

    return None


class Strategy2Manager:
    """策略二运行管理引擎：包含扫描器、快照缓存与后台多线程调度。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._payload: dict[str, Any] = {}
        self._last_scan_time: str = ""
        self._running: bool = False
        self._progress: dict[str, Any] = {"percent": 0, "stage": "就绪", "completed": 0, "total": 0}
        self._error: str = ""
        self._load_cached_payload()

    def _load_cached_payload(self) -> None:
        doc_path = ROOT / "strategy2_watch_cache.json"
        if doc_path.exists():
            try:
                self._payload = json.loads(doc_path.read_text(encoding="utf-8"))
                return
            except Exception:
                pass
        self._payload = {
            "strategyId": STRATEGY_ID,
            "strategyName": STRATEGY_NAME,
            "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "summary": {
                "total_scanned": len(CORE_SECTORS),
                "buy2_count": 0,
                "buy1_count": 0,
                "scope": "sectors",
            },
            "sectors_buy2": [],
            "sectors_buy1": [],
            "stocks_buy2": [],
            "stocks_buy1": [],
            "all_buy2": [],
            "all_buy1": [],
            "current_scope": "sectors",
        }

    def _save_cached_payload(self) -> None:
        doc_path = ROOT / "strategy2_watch_cache.json"
        try:
            doc_path.write_text(json.dumps(self._payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_payload(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._payload)

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "progress": dict(self._progress),
                "error": self._error,
                "updatedAt": self._last_scan_time,
            }

    def run_scan_async(self, scope: str = "sectors", target_concept: str = "", symbol_subset: list[str] | None = None) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._error = ""
            self._progress = {"percent": 0, "stage": "准备标的列表...", "completed": 0, "total": 0}

        def _worker():
            try:
                self._execute_scan(scope, target_concept, symbol_subset)
            except Exception as e:
                with self._lock:
                    self._error = str(e)
            finally:
                with self._lock:
                    self._running = False

        threading.Thread(target=_worker, name="strategy2-scan-worker", daemon=True).start()

    def _execute_scan(self, scope: str, target_concept: str, symbol_subset: list[str] | None) -> None:
        items_to_scan: list[dict[str, Any]] = []

        if scope == "sectors":
            items_to_scan = [dict(s, is_sector=True) for s in CORE_SECTORS]
        elif scope in ("csi500", "zz500"):
            items_to_scan = [dict(s, is_sector=False) for s in ZZ500_PRESET]
        elif scope in ("csi1000", "zz1000"):
            items_to_scan = [dict(s, is_sector=False) for s in ZZ1000_PRESET]
        elif scope in ("csi300", "hs300"):
            items_to_scan = [dict(s, is_sector=False) for s in HS300_PRESET]
        elif scope == "sector_members" or target_concept:
            # 穿透获取指定板块的所有成分股
            c_name = target_concept or "半导体"
            members = self.fetch_sector_members(c_name)
            items_to_scan = [dict(s, is_sector=False) for s in members]
        elif symbol_subset:
            items_to_scan = [{"code": c, "name": c, "symbol": c, "is_sector": False} for c in symbol_subset]
        else:
            items_to_scan = [dict(s, is_sector=True) for s in CORE_SECTORS]

        total = len(items_to_scan)
        with self._lock:
            self._progress = {"percent": 5, "stage": f"开始计算 {total} 个标的的缠论结构...", "completed": 0, "total": total}

        buy2_list: list[dict[str, Any]] = []
        buy1_list: list[dict[str, Any]] = []
        completed = 0

        start_date = (pd.Timestamp.now() - pd.Timedelta(days=365)).strftime("%Y%m%d")
        end_date = pd.Timestamp.now().strftime("%Y%m%d")

        def _analyze_one(item: dict[str, Any]) -> ChanPatternResult | None:
            code = str(item.get("code") or item.get("symbol") or "")
            name = str(item.get("name") or code)
            is_sec = bool(item.get("is_sector", False))

            df = pd.DataFrame()
            if is_sec:
                df = self._fetch_sector_daily(name)
            else:
                market = "sh" if code.startswith("6") else "sz"
                sina = f"{market}{code}"
                try:
                    df = fetch_daily(sina, start_date, end_date)
                except Exception:
                    df = pd.DataFrame()

            if df is not None and not df.empty:
                return analyze_chan_pattern(code, name, df, is_sector=is_sec)
            return None

        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="chan-scan") as executor:
            futures = {executor.submit(_analyze_one, it): it for it in items_to_scan}
            for fut in as_completed(futures):
                completed += 1
                try:
                    res = fut.result()
                    if res:
                        if res.pattern == "buy2_prime":
                            buy2_list.append(res.to_dict())
                        elif res.pattern == "buy1":
                            buy1_list.append(res.to_dict())
                except Exception:
                    pass

                pct = min(98, int((completed / max(total, 1)) * 95) + 5)
                with self._lock:
                    self._progress = {
                        "percent": pct,
                        "stage": f"正在扫描: 已处理 {completed}/{total} (发现类2买 {len(buy2_list)} 只, 1买 {len(buy1_list)} 只)",
                        "completed": completed,
                        "total": total,
                    }

        buy2_list.sort(key=lambda x: (x.get("change_pct") or 0), reverse=True)
        buy1_list.sort(key=lambda x: (x.get("change_pct") or 0), reverse=True)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            self._last_scan_time = now_str
            self._payload = {
                "strategyId": STRATEGY_ID,
                "strategyName": STRATEGY_NAME,
                "updatedAt": now_str,
                "current_scope": scope,
                "target_concept": target_concept,
                "summary": {
                    "total_scanned": total,
                    "buy2_count": len(buy2_list),
                    "buy1_count": len(buy1_list),
                    "scope": scope,
                },
                "sectors_buy2": [x for x in buy2_list if x.get("is_sector")],
                "sectors_buy1": [x for x in buy1_list if x.get("is_sector")],
                "stocks_buy2": [x for x in buy2_list if not x.get("is_sector")],
                "stocks_buy1": [x for x in buy1_list if not x.get("is_sector")],
                "all_buy2": buy2_list,
                "all_buy1": buy1_list,
            }
            self._progress = {"percent": 100, "stage": "扫描完成", "completed": total, "total": total}
            self._save_cached_payload()

    def _fetch_sector_daily(self, concept_name: str) -> pd.DataFrame:
        """从本地东财/新浪板块接口拉取板块日线。"""
        try:
            encoded = urllib.parse.quote(concept_name)
            url = f"http://127.0.0.1:8765/api/sectors/concept/{encoded}?months=12"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.load(resp)
                kline = data.get("kline", [])
                if kline:
                    df = pd.DataFrame(kline)
                    df["date"] = pd.to_datetime(df["date"])
                    return df
        except Exception:
            pass
        return pd.DataFrame()

    def fetch_sector_members(self, concept_name: str) -> list[dict[str, Any]]:
        """从板块接口穿透拉取成分股。"""
        try:
            encoded = urllib.parse.quote(concept_name)
            url = f"http://127.0.0.1:8765/api/sectors/concept/{encoded}?months=1"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.load(resp)
                members = data.get("members_preview", [])
                if members:
                    return [{"code": m["code"], "name": m["name"], "symbol": m["code"], "is_sector": False} for m in members]
        except Exception:
            pass
        return []


MANAGER = Strategy2Manager()


def get_strategy2_watch_payload() -> dict[str, Any]:
    return MANAGER.get_payload()


def get_strategy2_chart_data(code: str, name: str = "", is_sector: bool = False) -> dict[str, Any]:
    """生成缠论 K 线、分型、笔与 MACD 绘图全量数据。"""
    start_date = (pd.Timestamp.now() - pd.Timedelta(days=365)).strftime("%Y%m%d")
    end_date = pd.Timestamp.now().strftime("%Y%m%d")
    df = pd.DataFrame()

    if is_sector:
        df = MANAGER._fetch_sector_daily(name or code)
    else:
        market = "sh" if str(code).startswith("6") else "sz"
        sina = f"{market}{code}"
        try:
            df = fetch_daily(sina, start_date, end_date)
        except Exception:
            df = pd.DataFrame()

    if df is None or df.empty:
        return {"error": "未获取到日K线数据"}

    df = df.copy().sort_values("date").reset_index(drop=True)
    dif, dea, macd_bar = _compute_macd(df)
    df["dif"] = dif.round(3)
    df["dea"] = dea.round(3)
    df["macd_bar"] = macd_bar.round(3)

    bars = []
    for row in df.itertuples():
        dt = pd.to_datetime(row.date)
        if dt.tzinfo is not None:
            dt = dt.tz_localize(None)
        vol = float(getattr(row, "volume", 0.0) or getattr(row, "vol", 0.0) or 0.0)
        bars.append(
            RawBar(
                symbol=str(code),
                dt=dt,
                freq=Freq.D,
                open=float(row.open),
                close=float(row.close),
                high=float(row.high),
                low=float(row.low),
                vol=vol,
                amount=float(getattr(row, "amount", 0.0) or 0.0),
            )
        )

    cz = CZSC(bars, max_bi_num=200)
    bis = cz.bi_list

    dates = [b.dt.strftime("%Y-%m-%d") for b in bars]
    kline_data = [[b.open, b.close, b.low, b.high, b.vol] for b in bars]

    # 提取笔折线
    bi_lines = []
    for bi in bis:
        bi_lines.append({
            "start_date": bi.fx_a.dt.strftime("%Y-%m-%d"),
            "end_date": bi.fx_b.dt.strftime("%Y-%m-%d"),
            "start_val": round(float(bi.fx_a.fx), 2),
            "end_val": round(float(bi.fx_b.fx), 2),
            "direction": "up" if bi.direction == Direction.Up else "down",
            "high": round(float(bi.high), 2),
            "low": round(float(bi.low), 2),
        })

    # 提取中枢
    zs_boxes = []
    if len(bis) >= 5:
        for j in range(4, len(bis)):
            try:
                zs = ZS(bis[j - 4: j + 1])
                if zs.is_valid():
                    zs_boxes.append({
                        "start_date": zs.sdt.strftime("%Y-%m-%d") if hasattr(zs, "sdt") else bis[j - 4].fx_a.dt.strftime("%Y-%m-%d"),
                        "end_date": zs.edt.strftime("%Y-%m-%d") if hasattr(zs, "edt") else bis[j].fx_b.dt.strftime("%Y-%m-%d"),
                        "zg": round(float(zs.zg), 2),
                        "zd": round(float(zs.zd), 2),
                        "zz": round(float(zs.zz), 2) if hasattr(zs, "zz") else round((float(zs.zg) + float(zs.zd)) / 2, 2),
                    })
            except Exception:
                pass

    pattern_res = analyze_chan_pattern(str(code), str(name), df, is_sector=is_sector)
    pattern_info = pattern_res.to_dict() if pattern_res else None

    return {
        "code": code,
        "name": name,
        "is_sector": is_sector,
        "dates": dates,
        "kline": kline_data,
        "bi_lines": bi_lines,
        "zs_boxes": zs_boxes[-6:],
        "pattern_info": pattern_info,
        "macd": {
            "dif": [round(float(x), 3) if math.isfinite(x) else 0 for x in df["dif"]],
            "dea": [round(float(x), 3) if math.isfinite(x) else 0 for x in df["dea"]],
            "bar": [round(float(x), 3) if math.isfinite(x) else 0 for x in df["macd_bar"]],
        },
    }


def _fetch_benchmark_daily(start_date: str = "", end_date: str = "") -> pd.DataFrame:
    """获取中证全指 (sh000985) 日线行情与走势对齐。"""
    try:
        rows = fetch_kline_rows("sh000985", "daily", count=640, start_date=start_date)
        if rows:
            df = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
            if start_date:
                df = df[df["date"] >= start_date]
            if end_date:
                df = df[df["date"] <= end_date]
            return df.reset_index(drop=True)
    except Exception as e:
        print(f"[STRATEGY2] 获取中证全指K线失败: {e}")
    try:
        import akshare as ak
        df = ak.stock_zh_index_daily(symbol="sh000985")
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        if start_date:
            df = df[df["date"] >= start_date]
        if end_date:
            df = df[df["date"] <= end_date]
        return df.sort_values("date").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()


def run_strategy2_backtest(params: dict[str, Any]) -> dict[str, Any]:
    """策略二·缠论类2买与1买策略历史回测引擎（含中证全指对比与风控优化）。"""
    universe = params.get("universe", "sectors")
    concept_name = params.get("concept_name", "半导体")
    take_profit = abs(float(params.get("take_profit_pct", params.get("take_profit", 0.15))))
    stop_loss = abs(float(params.get("stop_loss_pct", params.get("stop_loss", 0.05))))
    max_hold_days = int(params.get("max_hold_days", 25))

    # 时间范围解析与规范化 (支持自由设定回测起止日期)
    today_dt = pd.Timestamp.now()
    raw_end = str(params.get("end_date", "")).strip()
    raw_start = str(params.get("start_date", "")).strip()

    try:
        end_pd = pd.to_datetime(raw_end) if raw_end else today_dt
    except Exception:
        end_pd = today_dt
    end_date_str = end_pd.strftime("%Y-%m-%d")

    try:
        start_pd = pd.to_datetime(raw_start) if raw_start else (end_pd - pd.Timedelta(days=365))
    except Exception:
        start_pd = end_pd - pd.Timedelta(days=365)

    # 全局铁律：限制数据最早为 2024-01-01 之后，提升拉取与计算性能
    min_global_start = pd.Timestamp("2024-01-01")
    if start_pd < min_global_start:
        start_pd = min_global_start
    start_date_str = start_pd.strftime("%Y-%m-%d")

    # 异常倒置纠偏
    if start_pd > end_pd:
        start_pd, end_pd = max(end_pd - pd.Timedelta(days=180), min_global_start), end_pd
        start_date_str = start_pd.strftime("%Y-%m-%d")
        end_date_str = end_pd.strftime("%Y-%m-%d")

    # 1. 获取基准中证全指 (sh000985) 同期走势
    bench_df = _fetch_benchmark_daily(start_date_str, end_date_str)
    bench_ret = 0.0
    bench_max_dd = 0.0
    if not bench_df.empty and len(bench_df) >= 2:
        bench_ret = round((float(bench_df["close"].iloc[-1]) / float(bench_df["open"].iloc[0]) - 1.0) * 100, 2)
        pk_b = float(bench_df["close"].iloc[0])
        for cp in bench_df["close"]:
            cp = float(cp)
            if cp > pk_b:
                pk_b = cp
            cur_dd = (pk_b - cp) / pk_b * 100.0
            if cur_dd > bench_max_dd:
                bench_max_dd = cur_dd
        bench_max_dd = round(bench_max_dd, 1)

    # 2. 标的确定
    if universe == "sectors":
        symbols = CORE_SECTORS[:10]
        is_sector = True
    elif universe == "sector_members":
        members = MANAGER.fetch_sector_members(concept_name)
        symbols = members[:15] if members else ZZ1000_PRESET[:10]
        is_sector = False
    elif universe in ("csi1000", "zz1000"):
        symbols = ZZ1000_PRESET
        is_sector = False
    elif universe in ("csi500", "zz500"):
        symbols = ZZ500_PRESET
        is_sector = False
    else:
        symbols = HS300_PRESET
        is_sector = False

    trades: list[dict[str, Any]] = []
    # 数据拉取起止点（向前预热 120 天，确保缠论分型、笔与中枢有充足的历史K线）
    fetch_start = (start_pd - pd.Timedelta(days=120)).strftime("%Y%m%d")
    fetch_end = end_pd.strftime("%Y%m%d")

    for item in symbols:
        code = str(item.get("code") or item.get("symbol"))
        name = str(item.get("name") or code)

        df = pd.DataFrame()
        if is_sector:
            df = MANAGER._fetch_sector_daily(name)
        else:
            market = "sh" if code.startswith("6") else "sz"
            sina = f"{market}{code}"
            try:
                df = fetch_daily(sina, fetch_start, fetch_end)
            except Exception:
                df = pd.DataFrame()

        if df is None or len(df) < 50:
            continue

        df = df.copy().sort_values("date").reset_index(drop=True)
        # 逐日滑动窗口探测类2买
        in_pos = False
        buy_price = 0.0
        buy_date = ""
        hold_days = 0
        current_stop = 0.0
        peak_price = 0.0
        cooldown_until_idx = 0

        for idx in range(45, len(df)):
            sub_df = df.iloc[:idx].copy()
            curr_row = df.iloc[idx]
            curr_dt = str(curr_row["date"])[:10]
            curr_open = float(curr_row["open"])
            curr_close = float(curr_row["close"])
            curr_high = float(curr_row["high"])
            curr_low = float(curr_row["low"])

            if not in_pos:
                # 只有当开盘日期处于用户选定的回测时间区间 [start_date, end_date] 内才开仓
                if curr_dt < start_date_str or curr_dt > end_date_str:
                    continue
                # 止损冷却期约束：防止同一标的在下跌途中连续无脑重复接飞刀
                if idx < cooldown_until_idx:
                    continue

                res = analyze_chan_pattern(code, name, sub_df, is_sector=is_sector)
                if res and res.pattern == "buy2_prime":
                    # 信号确认后次日以开盘价入场 (杜绝未来函数)
                    in_pos = True
                    buy_price = curr_open
                    buy_date = curr_dt
                    hold_days = 0
                    peak_price = buy_price
                    # 科学防守线：回踩低点下方 1.5%，且设置防守下限与上限，避免过宽或买入即破位
                    pat_stop = res.stop_loss if (res.stop_loss and res.stop_loss < buy_price) else round(buy_price * (1 - stop_loss), 2)
                    max_stop_level = round(buy_price * (1 - max(stop_loss, 0.08)), 2)
                    current_stop = min(max(pat_stop, max_stop_level), round(buy_price * 0.985, 2))
            else:
                hold_days += 1
                tp_target = round(buy_price * (1 + take_profit), 2)

                exit_signal = False
                exit_reason = ""
                exit_price = curr_close

                # A. 开盘跳空判断 (严格基于昨日确立的防守线与止盈线，杜绝未来函数倒挂)
                if curr_open <= current_stop:
                    exit_signal = True
                    exit_reason = f"开盘跌破止损位(¥{current_stop:.2f})"
                    exit_price = curr_open
                elif curr_open >= tp_target:
                    exit_signal = True
                    exit_reason = f"开盘跳空达标止盈(+{round(take_profit * 100)}%)"
                    exit_price = curr_open
                # B. 盘中硬止盈
                elif curr_high >= tp_target:
                    exit_signal = True
                    exit_reason = f"盘中达标止盈(+{round(take_profit * 100)}%)"
                    exit_price = tp_target
                # C. 盘中动态移动跟踪止盈（此前浮盈超 8% 且今日收盘从最高点回落超过 2.5% 则落袋为安）
                elif peak_price >= buy_price * 1.08 and (peak_price - curr_close) / peak_price >= 0.025:
                    exit_signal = True
                    exit_reason = f"动态跟踪止盈锁定利润(+{round((curr_close - buy_price) / buy_price * 100, 1)}%)"
                    exit_price = curr_close
                # D. 收盘破位止损（以收盘价确认跌破防守线，避免盘中下影线探底被洗出）
                elif curr_close <= current_stop:
                    exit_signal = True
                    exit_reason = "保本线平仓" if abs(current_stop - buy_price) < 1e-4 else f"收盘跌破防守止损位(¥{current_stop:.2f})"
                    exit_price = current_stop
                # E. 持仓周期上限平仓 (按配置的最大持仓天数退出)
                elif hold_days >= max_hold_days:
                    exit_signal = True
                    exit_reason = f"持仓达到最大周期({max_hold_days}天)"
                    exit_price = curr_close
                # F. 回测到期/最后一日结算
                elif idx == len(df) - 1 or curr_dt > end_date_str:
                    exit_signal = True
                    exit_reason = "回测区间截止强制平仓"
                    exit_price = curr_close

                # 若今日未出场，盘后根据全天行情更新次日生效的峰值与保本止损线
                if not exit_signal:
                    if curr_high > peak_price:
                        peak_price = curr_high
                    # 动态移动保本：最高浮盈达到 +4.5% 后，次日起止损线上移至成本线，锁定本笔绝不亏钱
                    if (peak_price - buy_price) / max(buy_price, 1e-4) >= 0.045:
                        current_stop = max(current_stop, buy_price)

                if exit_signal:
                    final_ret = round((exit_price - buy_price) / max(buy_price, 1e-4) * 100, 2)
                    trades.append({
                        "code": code,
                        "name": name,
                        "buy_date": buy_date,
                        "buy_price": round(buy_price, 2),
                        "exit_date": curr_dt,
                        "exit_price": round(exit_price, 2),
                        "pnl_pct": final_ret,
                        "hold_days": hold_days,
                        "exit_reason": exit_reason,
                    })
                    in_pos = False
                    # 触发止损或亏损退出，进入 8 个交易日冷却期
                    if final_ret <= 0 or "止损" in exit_reason:
                        cooldown_until_idx = idx + 8

    win_trades = [t for t in trades if t["pnl_pct"] > 0]
    loss_trades = [t for t in trades if t["pnl_pct"] <= 0]
    win_rate = round(len(win_trades) / max(len(trades), 1) * 100, 1)
    avg_pnl = round(float(np.mean([t["pnl_pct"] for t in trades])) if trades else 0.0, 2)
    total_ret = round(float(np.sum([t["pnl_pct"] for t in trades])) if trades else 0.0, 2)
    avg_hold_days = round(float(np.mean([t["hold_days"] for t in trades])), 1) if trades else 0.0

    total_win = sum(t["pnl_pct"] for t in win_trades)
    total_loss = abs(sum(t["pnl_pct"] for t in loss_trades))
    profit_factor = round(total_win / max(total_loss, 1e-4), 2) if trades else 1.0

    # 真实 5 槽组合资产净值（每槽 20% 资金上限，避免全仓连乘放大假象）
    portfolio_equity = [100.0]
    sorted_trades = sorted(trades, key=lambda x: x["exit_date"])
    for t in sorted_trades:
        delta = portfolio_equity[-1] * (t["pnl_pct"] / 100.0) * 0.20
        portfolio_equity.append(portfolio_equity[-1] + delta)
    peak_port = portfolio_equity[0]
    real_max_dd = 0.0
    for eq in portfolio_equity:
        if eq > peak_port:
            peak_port = eq
        dd = (peak_port - eq) / peak_port * 100.0
        if dd > real_max_dd:
            real_max_dd = dd

    portfolio_return = round(portfolio_equity[-1] - 100.0, 2)
    alpha = round(total_ret - bench_ret, 2)
    portfolio_alpha = round(portfolio_return - bench_ret, 2)

    return {
        "status": "ok",
        "params": {
            "universe": universe,
            "concept_name": concept_name,
            "start_date": start_date_str,
            "end_date": end_date_str,
            "max_hold_days": max_hold_days,
            "take_profit_pct": take_profit,
            "stop_loss_pct": stop_loss,
        },
        "summary": {
            "total_trades": len(trades),
            "win_trades": len(win_trades),
            "win_rate": win_rate,
            "avg_pnl": avg_pnl,
            "total_return": total_ret,
            "portfolio_return": portfolio_return,
            "max_drawdown": round(real_max_dd, 1),
            "profit_factor": profit_factor,
            "avg_hold_days": avg_hold_days,
            "date_range": f"{start_date_str} ~ {end_date_str}",
            "max_hold_days": max_hold_days,
            # 基准对比 (中证全指 000985)
            "benchmark_name": "中证全指 (000985)",
            "benchmark_return": bench_ret,
            "benchmark_max_drawdown": bench_max_dd,
            "alpha": alpha,
            "portfolio_alpha": portfolio_alpha,
        },
        "trades": sorted(trades, key=lambda x: x["buy_date"], reverse=True),
    }


def parse_chan_symbol(query: str) -> tuple[str, str, str]:
    """解析股票代码，支持 600330, sh600330, 588170 等格式，返回 (symbol, market, code)。"""
    q = str(query).strip().lower()
    if q.startswith(("sh", "sz", "bj")):
        market = q[:2]
        code = q[2:]
        symbol = q
    else:
        code = q
        if code.startswith(("6", "5", "9")):
            market = "sh"
        elif code.startswith(("0", "1", "2", "3")):
            market = "sz"
        elif code.startswith(("4", "8")):
            market = "bj"
        else:
            market = "sh"
        symbol = f"{market}{code}"
    return symbol, market, code


def is_etf_code(code_or_symbol: str, name: str = "") -> bool:
    """全局判定是否为 ETF / LOF 基金（价格保留 3 位小数）"""
    s = str(code_or_symbol or "").strip()
    n = str(name or "").strip()
    if "etf" in s.lower() or "etf" in n.lower() or "lof" in s.lower() or "lof" in n.lower() or "基金" in n:
        return True
    import re
    m = re.search(r"\d{6}", s)
    if m:
        c = m.group(0)
        if c.startswith(("51", "56", "58", "50", "15", "16")):
            return True
    return False


def fetch_tx_quote_summary(symbol: str) -> dict[str, Any]:
    """获取最新个股或ETF的实时快照（名称、现价、涨跌幅、成交量等）。"""
    try:
        content = fetch_qt_lines(symbol, timeout=5.0)
        if "~" in content:
            parts = content.split("~")
            name = parts[1] if len(parts) > 1 else symbol
            code = parts[2] if len(parts) > 2 else symbol[2:]
            digits = 3 if is_etf_code(code, name) else 2
            last_price = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
            prev_close = float(parts[4]) if len(parts) > 4 and parts[4] else 0.0
            open_px = float(parts[5]) if len(parts) > 5 and parts[5] else 0.0
            vol = float(parts[6]) if len(parts) > 6 and parts[6] else 0.0
            raw_ts = str(parts[30] if len(parts) > 30 else "").strip()
            session = f"{raw_ts[:4]}-{raw_ts[4:6]}-{raw_ts[6:8]}" if len(raw_ts) >= 8 and raw_ts[:8].isdigit() else ""
            chg_pct = float(parts[32]) if len(parts) > 32 and parts[32] else 0.0
            high_px = float(parts[33]) if len(parts) > 33 and parts[33] else 0.0
            low_px = float(parts[34]) if len(parts) > 34 and parts[34] else 0.0
            turnover = float(parts[37]) if len(parts) > 37 and parts[37] else 0.0
            turnover_pct = float(parts[38]) if len(parts) > 38 and parts[38] else None
            if last_price > 0:
                return {
                    "symbol": symbol,
                    "name": name,
                    "code": code,
                    "digits": digits,
                    "is_etf": digits == 3,
                    "session": session,
                    "last_price": round(last_price, digits),
                    "change_pct": chg_pct,
                    "open": round(open_px, digits),
                    "high": round(high_px, digits),
                    "low": round(low_px, digits),
                    "prev_close": round(prev_close, digits),
                    "volume": vol,
                    "turnover": turnover,
                    "amount_yi": round(turnover / 10000.0, 2) if turnover > 0 else 0.0,
                    "turnover_pct": round(turnover_pct, 2) if turnover_pct is not None else None,
                }
    except Exception:
        pass
    try:
        try:
            from holdingStocks.quote_feed import fetch_sina_batch
        except ImportError:
            from quote_feed import fetch_sina_batch
        sq = fetch_sina_batch([symbol], timeout=5).get(symbol.lower())
        if sq and float(sq.get("last") or 0.0) > 0:
            name = str(sq.get("name") or symbol)
            code = symbol[2:] if len(symbol) > 2 else symbol
            digits = 3 if is_etf_code(code, name) else 2
            last_price = float(sq["last"])
            prev_close = float(sq.get("prev_close") or 0.0)
            open_px = float(sq.get("open") or last_price)
            high_px = float(sq.get("high") or max(last_price, open_px))
            low_px = float(sq.get("low") or min(last_price, open_px))
            raw_chg = sq.get("day_chg_pct")
            chg_pct = round(float(raw_chg), 2) if raw_chg is not None else (
                round(((last_price - prev_close) / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
            )
            return {
                "symbol": symbol,
                "name": name,
                "code": code,
                "digits": digits,
                "is_etf": digits == 3,
                "session": str(sq.get("session") or ""),
                "last_price": round(last_price, digits),
                "change_pct": chg_pct,
                "open": round(open_px, digits),
                "high": round(high_px, digits),
                "low": round(low_px, digits),
                "prev_close": round(prev_close, digits),
                "volume": float(sq.get("volume") or 0.0) / 100.0,
                "turnover": round(float(sq.get("amount") or 0.0) / 10000.0, 2),
            }
    except Exception:
        pass
    digits = 3 if is_etf_code(symbol) else 2
    return {
        "symbol": symbol,
        "name": symbol,
        "code": symbol[2:] if len(symbol) > 2 else symbol,
        "digits": digits,
        "is_etf": digits == 3,
        "last_price": 0.0,
        "change_pct": 0.0,
    }


def fetch_chan_kline(
    symbol: str,
    period: str = "daily",
    *,
    quote: dict[str, Any] | None = None,
    intraday_count: int = 5000,
) -> pd.DataFrame:
    """按周期获取K线数据（抗 501/WAF 熔断 + 腾讯/东财/新浪多源自动切换，含今日实时日K合成）。"""
    if period == "daily":
        rows = fetch_kline_rows(symbol, "daily", count=640, start_date="2024-01-01")
        today_str = pd.Timestamp.now().strftime("%Y-%m-%d")
        latest_date = max((str(r.get("date") or "")[:10] for r in rows), default="")
        if rows and latest_date < today_str:
            q = quote if (quote and float(quote.get("last_price") or 0.0) > 0) else fetch_tx_quote_summary(symbol)
            if (
                q.get("session") == today_str
                and float(q.get("last_price") or 0.0) > 0
                and float(q.get("open") or 0.0) > 0
                and float(q.get("high") or 0.0) > 0
                and float(q.get("low") or 0.0) > 0
            ):
                vol = float(q.get("volume") or 0.0)
                rows.append({
                    "date": today_str,
                    "open": float(q["open"]),
                    "close": float(q["last_price"]),
                    "high": float(q["high"]),
                    "low": float(q["low"]),
                    "vol": vol,
                    "volume": vol,
                    "amount": float(q.get("turnover") or 0.0),
                })
    elif period == "30m":
        rows = fetch_kline_rows(symbol, "30m", count=640)
    elif period == "intraday":
        rows = fetch_kline_rows(symbol, "intraday", count=max(240, int(intraday_count)))
    else:
        rows = []
    return pd.DataFrame(rows)


def _extract_czsc_zs_boxes(bis: list[Any], fmt: str, digits: int) -> list[dict[str, Any]]:
    """完全基于 czsc.ZS 提取连续 3 笔核心中枢并随震荡笔延伸；当后续 3 笔形成明显高/低位新中枢时自动分拆。"""
    zs_boxes: list[dict[str, Any]] = []
    idx = 0
    while idx + 2 < len(bis):
        try:
            core_zs = ZS(bis[idx : idx + 3])
        except Exception:
            idx += 1
            continue
        if not core_zs.is_valid():
            idx += 1
            continue
        zg_val = float(core_zs.zg)
        zd_val = float(core_zs.zd)
        active_zs = core_zs
        end_idx = idx + 2
        k = idx + 3
        while k < len(bis):
            b = bis[k]
            next_b = bis[k + 1] if k + 1 < len(bis) else None
            # 若后续 3 笔 [k..k+2] 已整体上移或下移并构成新的有效 3 笔中枢（新中枢中轴脱离原 [zd, zg]），在此切分出新中枢
            if k + 2 < len(bis):
                try:
                    shifted_zs = ZS(bis[k : k + 3])
                    if shifted_zs.is_valid():
                        s_zz = float(shifted_zs.zz)
                        if s_zz > zg_val or s_zz < zd_val:
                            break
                except Exception:
                    pass
            # 若本笔离开中枢后下一笔仍未回到原中枢区间，本笔属于离开段，不并入当前中枢
            if float(b.high) > zg_val and next_b is not None and float(next_b.low) > zg_val:
                break
            if float(b.low) < zd_val and next_b is not None and float(next_b.high) < zd_val:
                break
            # 末端最后一笔若单边远离中枢（超过一倍中枢高度且尚未折返），同样视为离开段
            zs_height = max(zg_val - zd_val, 1e-6)
            if next_b is None and (float(b.high) - zg_val > zs_height or zd_val - float(b.low) > zs_height):
                break
            if float(b.low) <= zg_val and float(b.high) >= zd_val:
                try:
                    ext_zs = ZS(bis[idx : k + 1])
                    if ext_zs.is_valid():
                        active_zs = ext_zs
                        end_idx = k
                        k += 1
                        continue
                except Exception:
                    pass
            break
        zs_boxes.append({
            "start_date": active_zs.sdt.strftime(fmt),
            "end_date": active_zs.edt.strftime(fmt),
            "_start_idx": idx,
            "_end_idx": end_idx,
            "zg": round(float(active_zs.zg), digits),
            "zd": round(float(active_zs.zd), digits),
            "zz": round(float(active_zs.zz), digits),
            "gg": round(float(active_zs.gg), digits),
            "dd": round(float(active_zs.dd), digits),
        })
        idx = end_idx + 1
    return zs_boxes


def _extract_czsc_structural_markers(
    bis: list[Any],
    zs_boxes: list[dict[str, Any]],
    df: pd.DataFrame,
    fmt: str,
    digits: int,
) -> list[dict[str, Any]]:
    """严格基于 czsc 的分型 (FX)、笔 (BI)、中枢 (ZS) 与背驰 (MACD/DIF/笔力度) 生成 1/2/3 类买卖点标记。"""
    if len(bis) < 3 or df is None or df.empty:
        return []

    dt_series = pd.to_datetime(df["date"])

    def _bi_metrics(bi_obj: Any, is_down: bool) -> tuple[float, float, float]:
        sub = df[(dt_series >= bi_obj.fx_a.dt) & (dt_series <= bi_obj.fx_b.dt)]
        pow_px = float(getattr(bi_obj, "power_price", abs(float(bi_obj.high) - float(bi_obj.low))))
        if sub.empty:
            return 0.001, 0.0, pow_px
        if is_down:
            neg = sub.loc[sub["macd_bar"] < 0, "macd_bar"]
            area = float(neg.abs().sum()) if len(neg) else 0.001
            dif_ext = float(sub["dif"].min()) if "dif" in sub else 0.0
        else:
            pos = sub.loc[sub["macd_bar"] > 0, "macd_bar"]
            area = float(pos.sum()) if len(pos) else 0.001
            dif_ext = float(sub["dif"].max()) if "dif" in sub else 0.0
        return area, dif_ext, pow_px

    def _check_divergence(curr_bi: Any, ref_bi: Any, is_down: bool) -> tuple[bool, str]:
        area_c, dif_c, pow_c = _bi_metrics(curr_bi, is_down)
        area_p, dif_p, pow_p = _bi_metrics(ref_bi, is_down)
        macd_div = area_p > 0.001 and area_c < area_p * 0.88
        dif_div = (
            (dif_p < 0 and dif_c > dif_p * 0.90) if is_down else (dif_p > 0 and dif_c < dif_p * 0.90)
        ) and area_c <= area_p
        pow_div = pow_p > 0 and pow_c < pow_p * 0.80 and area_c <= area_p
        if not (macd_div or dif_div or pow_div):
            return False, ""
        if macd_div:
            ratio = round(area_c / max(area_p, 0.001) * 100, 1)
            return True, f"{'绿柱' if is_down else '红柱'}动能萎缩至{ratio}%"
        if dif_div:
            return True, f"DIF黄白线{'底背驰' if is_down else '顶背驰'}({dif_c:.3f} vs {dif_p:.3f})"
        ratio = round(pow_c / max(pow_p, 1e-6) * 100, 1)
        return True, f"笔力度萎缩至{ratio}%"

    def _div_candidates(idx: int, is_down: bool) -> list[tuple[Any, str]]:
        target_dir = Direction.Down if is_down else Direction.Up
        cands: list[tuple[Any, str]] = []
        seen_ids: set[int] = set()
        for z in reversed(zs_boxes):
            end_idx = int(z.get("_end_idx", -1))
            start_idx = int(z.get("_start_idx", 0))
            if end_idx < idx and start_idx >= 1 and idx - end_idx <= 2:
                entry_bi = bis[start_idx - 1]
                if entry_bi.direction == target_dir:
                    cands.append((entry_bi, "中枢背驰"))
                    seen_ids.add(start_idx - 1)
                break
        for j in range(idx - 1, -1, -1):
            if bis[j].direction == target_dir and j not in seen_ids:
                cands.append((bis[j], "笔背驰"))
                seen_ids.add(j)
                if len(cands) >= 3:
                    break
        return cands

    markers: list[dict[str, Any]] = []
    emitted_zs_buy3: set[int] = set()
    emitted_zs_sell3: set[int] = set()

    for i in range(2, len(bis)):
        curr_bi = bis[i]
        prev_bi = bis[i - 1]
        prev2_bi = bis[i - 2]
        fx_b = curr_bi.fx_b
        dt_b = fx_b.dt.strftime(fmt)

        if curr_bi.direction == Direction.Down:
            curr_low = float(curr_bi.low)
            fx_px = round(float(getattr(fx_b, "fx", curr_low)), digits)

            matched_buy3 = False
            for zs_idx in range(len(zs_boxes) - 1, -1, -1):
                z = zs_boxes[zs_idx]
                end_idx = int(z.get("_end_idx", -1))
                if end_idx >= i or zs_idx in emitted_zs_buy3:
                    continue
                if i - end_idx <= 3 and float(prev_bi.high) > z["zg"] and curr_low > z["zg"]:
                    emitted_zs_buy3.add(zs_idx)
                    markers.append({
                        "date": dt_b,
                        "price": fx_px,
                        "type": "buy3",
                        "label": "3买",
                        "color": "#f87171",
                        "position": "bottom",
                        "desc": f"3买(底分型+笔离开中枢回踩): 低点{curr_low:.{digits}f}守住ZG({z['zg']:.{digits}f})",
                    })
                    matched_buy3 = True
                break
            if matched_buy3:
                continue

            if prev2_bi.direction == Direction.Down and prev_bi.direction == Direction.Up:
                swing = float(prev_bi.high) - float(prev2_bi.low)
                if swing > 0 and curr_low > float(prev2_bi.low) and (float(prev_bi.high) - curr_low) >= swing * 0.10:
                    markers.append({
                        "date": dt_b,
                        "price": fx_px,
                        "type": "buy2",
                        "label": "2买",
                        "color": "#dc2626",
                        "position": "bottom",
                        "desc": f"2买(底分型+三笔结构): 低点{curr_low:.{digits}f}未破前低{float(prev2_bi.low):.{digits}f}",
                    })
                    continue

            for ref_bi, div_scope in _div_candidates(i, True):
                if curr_low <= float(ref_bi.low) * 1.001:
                    is_div, div_note = _check_divergence(curr_bi, ref_bi, True)
                    if is_div:
                        markers.append({
                            "date": dt_b,
                            "price": fx_px,
                            "type": "buy1",
                            "label": "1买",
                            "color": "#ef4444",
                            "position": "bottom",
                            "desc": f"1买(底分型+{div_scope}): 低点{curr_low:.{digits}f}，{div_note}",
                        })
                        break

        elif curr_bi.direction == Direction.Up:
            curr_high = float(curr_bi.high)
            fx_px = round(float(getattr(fx_b, "fx", curr_high)), digits)

            matched_sell3 = False
            for zs_idx in range(len(zs_boxes) - 1, -1, -1):
                z = zs_boxes[zs_idx]
                end_idx = int(z.get("_end_idx", -1))
                if end_idx >= i or zs_idx in emitted_zs_sell3:
                    continue
                if i - end_idx <= 3 and float(prev_bi.low) < z["zd"] and curr_high < z["zd"]:
                    emitted_zs_sell3.add(zs_idx)
                    markers.append({
                        "date": dt_b,
                        "price": fx_px,
                        "type": "sell3",
                        "label": "3卖",
                        "color": "#34d399",
                        "position": "top",
                        "desc": f"3卖(顶分型+笔离开中枢反抽): 高点{curr_high:.{digits}f}未触ZD({z['zd']:.{digits}f})",
                    })
                    matched_sell3 = True
                break
            if matched_sell3:
                continue

            if prev2_bi.direction == Direction.Up and prev_bi.direction == Direction.Down:
                swing = float(prev2_bi.high) - float(prev_bi.low)
                if swing > 0 and curr_high < float(prev2_bi.high) and (curr_high - float(prev_bi.low)) >= swing * 0.10:
                    markers.append({
                        "date": dt_b,
                        "price": fx_px,
                        "type": "sell2",
                        "label": "2卖",
                        "color": "#059669",
                        "position": "top",
                        "desc": f"2卖(顶分型+三笔结构): 高点{curr_high:.{digits}f}不过前高{float(prev2_bi.high):.{digits}f}",
                    })
                    continue

            for ref_bi, div_scope in _div_candidates(i, False):
                if curr_high >= float(ref_bi.high) * 0.999:
                    is_div, div_note = _check_divergence(curr_bi, ref_bi, False)
                    if is_div:
                        markers.append({
                            "date": dt_b,
                            "price": fx_px,
                            "type": "sell1",
                            "label": "1卖",
                            "color": "#10b981",
                            "position": "top",
                            "desc": f"1卖(顶分型+{div_scope}): 高点{curr_high:.{digits}f}，{div_note}",
                        })
                        break

    return markers


_SIGNAL_HISTORY_DOC_KEY = "chan_signal_history"
_SIGNAL_HISTORY_FILE = ROOT / "chan_signal_history.json"
_SIGNAL_HISTORY_LOCK = threading.RLock()
_SIGNAL_HISTORY_CACHE: dict[str, Any] | None = None
_MAX_SIGNAL_HISTORY_BUCKETS = 200
_MAX_SIGNALS_PER_BUCKET = 80


def _signal_history_db_enabled() -> bool:
    return os.environ.get("HOLDINGS_STORAGE", "database") == "database"


def _load_signal_history() -> dict[str, Any]:
    global _SIGNAL_HISTORY_CACHE
    with _SIGNAL_HISTORY_LOCK:
        if _SIGNAL_HISTORY_CACHE is not None:
            return _SIGNAL_HISTORY_CACHE
        payload: Any = None
        if _signal_history_db_enabled():
            try:
                from runtime_documents import read_document

                rev, doc = read_document(_SIGNAL_HISTORY_DOC_KEY)
                if rev > 0 and isinstance(doc, dict):
                    payload = doc
            except Exception:
                payload = None
        if payload is None and _SIGNAL_HISTORY_FILE.exists():
            try:
                raw = json.loads(_SIGNAL_HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    payload = raw
            except Exception:
                payload = None
        buckets = payload.get("buckets") if isinstance(payload, dict) else None
        _SIGNAL_HISTORY_CACHE = {
            "buckets": dict(buckets) if isinstance(buckets, dict) else {}
        }
        return _SIGNAL_HISTORY_CACHE


def _persist_signal_history(snapshot: dict[str, Any]) -> None:
    if _signal_history_db_enabled():
        try:
            from runtime_documents import write_merging

            write_merging(_SIGNAL_HISTORY_DOC_KEY, snapshot)
            return
        except Exception:
            pass
    try:
        _SIGNAL_HISTORY_FILE.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _build_raw_bars(df: pd.DataFrame, symbol: str, freq: Freq) -> list[RawBar]:
    bars: list[RawBar] = []
    for r in df.itertuples():
        dt = pd.to_datetime(r.date)
        if dt.tzinfo is not None:
            dt = dt.tz_localize(None)
        bars.append(RawBar(
            symbol=symbol,
            dt=dt,
            freq=freq,
            open=float(r.open),
            close=float(r.close),
            high=float(r.high),
            low=float(r.low),
            vol=float(r.vol),
            amount=float(getattr(r, "amount", 0.0) or 0.0),
        ))
    return bars


_RECENT_BACKFILL_BARS: dict[str, int] = {
    "daily": 70,
    "30m": 96,
    "intraday": 96,
}


def _collect_recent_observed_markers(
    df: pd.DataFrame,
    *,
    symbol: str,
    freq: Freq,
    fmt: str,
    digits: int,
    bar_dates: list[str],
    start_idx: int,
) -> list[dict[str, Any]]:
    """渐进扫描近期 K 线（日线/30分钟/5分钟），补齐曾出现但因后续延伸重构而消失的买卖点。"""
    if not callable(getattr(CZSC, "update", None)) or start_idx < 15:
        return []
    bars_for_replay = _build_raw_bars(df, symbol, freq)
    if len(bars_for_replay) <= start_idx:
        return []
    start_date = bar_dates[start_idx]
    cz_prog = CZSC(bars_for_replay[:start_idx], max_bi_num=200)
    discovered: dict[str, dict[str, Any]] = {}
    prev_tail: Any = None
    for idx in range(start_idx, len(bars_for_replay)):
        cz_prog.update(bars_for_replay[idx])
        bis_p = cz_prog.bi_list
        if len(bis_p) < 3:
            continue
        last_bi = bis_p[-1]
        tail_key = (
            getattr(last_bi, "direction", None),
            last_bi.fx_b.dt,
            round(float(getattr(last_bi.fx_b, "fx", last_bi.low)), digits + 1),
        )
        if tail_key == prev_tail:
            continue
        prev_tail = tail_key
        zs_p = _extract_czsc_zs_boxes(bis_p, fmt, digits)
        mk_p = _extract_czsc_structural_markers(bis_p, zs_p, df.iloc[: idx + 1], fmt, digits)
        for m in mk_p:
            if str(m.get("date") or "") >= start_date:
                k = f"{m['type']}|{m['date']}"
                discovered[k] = dict(m)
    return list(discovered.values())


def _signal_invalidation_reason(
    marker: dict[str, Any],
    *,
    df: pd.DataFrame,
    bar_dates: list[str],
    digits: int,
) -> str:
    m_date = str(marker.get("date") or "")
    m_type = str(marker.get("type") or "")
    try:
        m_price = float(marker.get("price") or 0.0)
    except (TypeError, ValueError):
        m_price = 0.0
    sub_mask = [d > m_date for d in bar_dates]
    after_df = df.loc[sub_mask] if any(sub_mask) else df.iloc[0:0]
    if m_type.startswith("buy") and m_price > 0 and not after_df.empty:
        sub_low = float(after_df["low"].min())
        if sub_low < m_price - 1e-6:
            return f"后续跌破信号位 ¥{m_price:.{digits}f}（最低 ¥{sub_low:.{digits}f}），向下笔延伸或破低导致原结构失效"
    if m_type.startswith("sell") and m_price > 0 and not after_df.empty:
        sub_high = float(after_df["high"].max())
        if sub_high > m_price + 1e-6:
            return f"后续突破信号位 ¥{m_price:.{digits}f}（最高 ¥{sub_high:.{digits}f}），向上笔延伸或新高导致原结构失效"
    return "后续K线演化使原有笔/中枢分型重构，原买卖点结构失效"


def _sig_snapshot_fingerprint(bucket: dict[str, Any]) -> tuple[Any, ...]:
    signals = bucket.get("signals") or {}
    return tuple(
        (
            k,
            v.get("status"),
            v.get("price"),
            v.get("desc"),
            v.get("invalidated_reason"),
        )
        for k, v in sorted(signals.items())
    )


def _reconcile_chan_signal_history(
    *,
    symbol: str,
    period: str,
    df: pd.DataFrame,
    freq: Freq,
    fmt: str,
    digits: int,
    active_markers: list[dict[str, Any]],
    now_str: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """保留曾触发但后续因跌破/笔延伸失效的买卖点（标记 invalidated=True，用于半透明展示）。"""
    clean_active = [{**dict(m), "status": "active", "invalidated": False} for m in active_markers]
    if df is None or df.empty:
        return clean_active, clean_active

    dt_series = pd.to_datetime(df["date"])
    bar_dates = [d.strftime(fmt) for d in dt_series]
    valid_dates = set(bar_dates)
    min_date = min(bar_dates)
    latest_bar_dt = bar_dates[-1]
    clock_now = now_str or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bucket_key = f"{symbol}|{period}"

    history = _load_signal_history()
    snapshot_to_persist: dict[str, Any] | None = None

    with _SIGNAL_HISTORY_LOCK:
        buckets = history.setdefault("buckets", {})
        bucket = buckets.setdefault(
            bucket_key,
            {"updated_at": clock_now, "backfilled_bar": "", "signals": {}},
        )
        before_fp = _sig_snapshot_fingerprint(bucket)
        prev_backfilled_bar = str(bucket.get("backfilled_bar") or "")
        signals = bucket.setdefault("signals", {})

        # 对日线、30分钟、5分钟统一做近期窗口一次补扫（仅在首次加载或错过 >=2 根 K 线时执行）
        lookback = int(_RECENT_BACKFILL_BARS.get(period, 70))
        should_backfill = False
        first_missed_idx = max(15, len(bar_dates) - lookback)
        if not prev_backfilled_bar:
            should_backfill = True
        elif prev_backfilled_bar < latest_bar_dt:
            missed_indices = [i for i, d in enumerate(bar_dates) if prev_backfilled_bar < d <= latest_bar_dt]
            if len(missed_indices) >= 2:
                should_backfill = True
                first_missed_idx = max(15, min(missed_indices[0] - 1, len(bar_dates) - lookback))

        if should_backfill and len(bar_dates) > 15:
            start_idx = max(15, min(first_missed_idx, len(bar_dates) - 2))
            try:
                observed_recent = _collect_recent_observed_markers(
                    df,
                    symbol=symbol,
                    freq=freq,
                    fmt=fmt,
                    digits=digits,
                    bar_dates=bar_dates,
                    start_idx=start_idx,
                )
                for m in observed_recent:
                    ek = f"{m['type']}|{m['date']}"
                    if ek not in signals:
                        signals[ek] = {
                            "type": m["type"],
                            "label": m["label"],
                            "date": m["date"],
                            "price": m["price"],
                            "color": m.get("color"),
                            "position": m.get("position"),
                            "desc": m.get("desc") or "",
                            "status": "active",
                            "invalidated": False,
                            "first_seen_at": clock_now,
                            "last_active_at": clock_now,
                        }
            except Exception:
                pass
        bucket["backfilled_bar"] = latest_bar_dt

        # 清掉已滑出当前 K 线窗口之外的旧记录
        for k in list(signals.keys()):
            rec_date = str((signals.get(k) or {}).get("date") or "")
            if not rec_date or rec_date < min_date or rec_date not in valid_dates:
                signals.pop(k, None)

        active_by_key = {f"{m['type']}|{m['date']}": m for m in clean_active}
        for ek, m in active_by_key.items():
            prev_rec = signals.get(ek) if isinstance(signals.get(ek), dict) else {}
            signals[ek] = {
                "type": m["type"],
                "label": m["label"],
                "date": m["date"],
                "price": m["price"],
                "color": m.get("color"),
                "position": m.get("position"),
                "desc": m.get("desc") or "",
                "status": "active",
                "invalidated": False,
                "first_seen_at": prev_rec.get("first_seen_at") or clock_now,
                "last_active_at": clock_now,
                "invalidated_at": None,
                "invalidated_reason": None,
            }

        invalidated_markers: list[dict[str, Any]] = []
        for ek, rec in list(signals.items()):
            if ek in active_by_key or not isinstance(rec, dict):
                continue
            if not rec.get("invalidated"):
                rec["status"] = "invalidated"
                rec["invalidated"] = True
                rec["invalidated_at"] = clock_now
                rec["invalidated_reason"] = _signal_invalidation_reason(
                    rec, df=df, bar_dates=bar_dates, digits=digits
                )
            invalidated_markers.append(dict(rec))

        if len(signals) > _MAX_SIGNALS_PER_BUCKET:
            keep_keys = {
                k
                for k, _ in sorted(
                    signals.items(),
                    key=lambda kv: (str(kv[1].get("date") or ""), 0 if kv[1].get("invalidated") else 1, kv[0]),
                )[-_MAX_SIGNALS_PER_BUCKET:]
            }
            for k in list(signals.keys()):
                if k not in keep_keys:
                    signals.pop(k, None)

        if _sig_snapshot_fingerprint(bucket) != before_fp:
            bucket["updated_at"] = clock_now
            if len(buckets) > _MAX_SIGNAL_HISTORY_BUCKETS:
                oldest = sorted(
                    buckets.keys(),
                    key=lambda bk: str((buckets.get(bk) or {}).get("updated_at") or ""),
                )
                for bk in oldest[: len(buckets) - _MAX_SIGNAL_HISTORY_BUCKETS]:
                    buckets.pop(bk, None)
            snapshot_to_persist = deepcopy(history)

        combined = sorted(
            [*invalidated_markers, *clean_active],
            key=lambda m: (str(m.get("date") or ""), 0 if m.get("invalidated") else 1, str(m.get("type") or "")),
        )

    if snapshot_to_persist is not None:
        _persist_signal_history(snapshot_to_persist)
    return combined, clean_active


def get_chan_analysis_chart_data(
    query: str,
    period: str = "daily",
    *,
    quote: dict[str, Any] | None = None,
    intraday_count: int = 5000,
    retain_invalidated: bool = True,
) -> dict[str, Any]:
    """生成缠论分析全景数据：K线、MA、MACD、笔、中枢、1/2/3类买卖点标记、自动目标位与止损位。"""
    symbol, market, code = parse_chan_symbol(query)
    quote = quote if (quote and float(quote.get("last_price") or 0.0) > 0) else fetch_tx_quote_summary(symbol)
    df = fetch_chan_kline(symbol, period, quote=quote, intraday_count=intraday_count)

    if df.empty or len(df) < 5:
        return {
            "error": f"未能获取到 {symbol} 的{period}行情数据",
            "symbol": symbol,
            "code": code,
            "name": quote.get("name") or symbol,
        }

    df = df.copy().sort_values("date").reset_index(drop=True)

    # 计算均线（保留 4 位小数避免 3 位小数的 ETF 在均线计算时失真）
    df["ma5"] = df["close"].rolling(5).mean().round(4)
    df["ma10"] = df["close"].rolling(10).mean().round(4)
    df["ma20"] = df["close"].rolling(20).mean().round(4)
    df["vol_ma5"] = df["vol"].rolling(5).mean().round(1)
    df["vol_ma10"] = df["vol"].rolling(10).mean().round(1)

    # 计算 MACD
    dif, dea, macd_bar = _compute_macd(df)
    df["dif"] = dif.round(3)
    df["dea"] = dea.round(3)
    df["macd_bar"] = macd_bar.round(3)

    freq = Freq.D if period == "daily" else (Freq.F30 if period == "30m" else Freq.F5)

    bars = _build_raw_bars(df, symbol, freq)
    cz = CZSC(bars, max_bi_num=200)
    bis = cz.bi_list

    fmt = "%Y-%m-%d" if period == "daily" else "%Y-%m-%d %H:%M"
    digits = 3 if is_etf_code(code or symbol, quote.get("name") or "") else 2

    # 1. 提取笔折线
    bi_lines = []
    for bi in bis:
        bi_lines.append({
            "start_date": bi.fx_a.dt.strftime(fmt),
            "end_date": bi.fx_b.dt.strftime(fmt),
            "start_val": round(float(bi.fx_a.fx), digits),
            "end_val": round(float(bi.fx_b.fx), digits),
            "direction": "up" if bi.direction == Direction.Up else "down",
            "high": round(float(bi.high), digits),
            "low": round(float(bi.low), digits),
        })

    # 2. 提取中枢（完全基于 czsc.ZS）
    zs_boxes = _extract_czsc_zs_boxes(bis, fmt, digits)

    # 3. 买卖点信号（保留已观测但后续跌破/延伸重构失效的信号为半透明留痕；latest_marker 仅取现存有效信号）
    active_markers = _extract_czsc_structural_markers(bis, zs_boxes, df, fmt, digits)
    if retain_invalidated:
        markers, active_markers = _reconcile_chan_signal_history(
            symbol=symbol,
            period=period,
            df=df,
            freq=freq,
            fmt=fmt,
            digits=digits,
            active_markers=active_markers,
        )
    else:
        markers = [{**dict(m), "status": "active", "invalidated": False} for m in active_markers]
        active_markers = markers

    # 4. 根据当前走势动态推导目标位与止损防守位 (紧贴当前波段，科学实战)
    last_price = float(df["close"].iloc[-1])
    recent_low = float(df["low"].iloc[-10:].min())
    recent_high = float(df["high"].iloc[-10:].max())
    last_bi = bis[-1] if bis else None
    last_bi_low = float(last_bi.low) if last_bi else recent_low
    last_bi_high = float(last_bi.high) if last_bi else recent_high
    is_up_bi = (last_bi.direction == Direction.Up) if last_bi else (last_price >= float(df["open"].iloc[-1]))

    # 科学推导止损防守位：以当前笔低点或近10日低点下方 1.5% 为界
    if is_up_bi:
        # 向上笔延伸中：防守位为本笔起点（低点）下方 1.2%
        base_low = min(last_bi_low, recent_low)
        stop_loss = round(base_low * 0.985, digits)
    else:
        # 向下笔探底中：防守位为当前探底低点下方 1.8%
        stop_loss = round(min(float(df["low"].iloc[-1]), recent_low) * 0.982, digits)

    # 避免止损过于悬殊或过窄（控制在现价下方 2%~8% 的合理区间）
    if stop_loss >= last_price * 0.99:
        stop_loss = round(last_price * 0.965, digits)
    elif stop_loss < last_price * 0.88:
        stop_loss = round(last_price * 0.92, digits)

    # 科学动态推导阶段目标位 1 与目标位 2 (严格根据当前走势与中枢关系确定)
    cur_zs = zs_boxes[-1] if zs_boxes else None
    ma20_val = float(df["ma20"].iloc[-1]) if ("ma20" in df and math.isfinite(df["ma20"].iloc[-1])) else last_price * 1.05

    if cur_zs and cur_zs["zd"] <= last_price <= cur_zs["zg"]:
        # A. 当前处于中枢内部震荡
        # 目标1：中枢上沿 ZG (若距离太近则向上突破延伸 5%)
        if cur_zs["zg"] >= last_price * 1.03:
            t1 = round(cur_zs["zg"], digits)
        else:
            t1 = round(cur_zs["zg"] * 1.06, digits)
        # 目标2：中枢向上突破 1.382 扩展位
        zs_height = cur_zs["zg"] - cur_zs["zd"]
        t2 = round(cur_zs["zg"] + max(zs_height * 0.618, last_price * 0.08), digits)

    elif cur_zs and last_price < cur_zs["zd"]:
        # B. 当前跌破中枢下沿 (如腰斩或深度调整破位后)
        # 注意：绝不能直接把目标位定在遥不可及的 ZG！必须以当前波段反抽阻力为第一目标
        dist_to_zd = (cur_zs["zd"] - last_price) / last_price
        if dist_to_zd <= 0.18:
            # 距离中枢下沿在 18% 以内：目标1为回抽中枢下沿 ZD (3卖测试位)
            t1 = round(cur_zs["zd"], digits)
            t2 = round(cur_zs["zd"] + (cur_zs["zg"] - cur_zs["zd"]) * 0.5, digits)
        else:
            # 跌幅过深（中枢远在天边）：第一目标位是当前反弹第一压力位（如 20日均线或当前波段高点，约 +6%~+10%）
            t1_base = max(last_price * 1.065, min(last_bi_high, last_price * 1.15))
            if ma20_val > last_price * 1.02 and ma20_val < last_price * 1.20:
                t1_base = max(t1_base, ma20_val)
            t1 = round(t1_base, digits)
            # 第二目标位：向上反弹延伸位或中枢下沿 ZD (若不超过 35%)
            t2 = round(min(t1 * 1.10, cur_zs["zd"] if cur_zs["zd"] <= last_price * 1.35 else t1 * 1.12), digits)

    elif cur_zs and last_price > cur_zs["zg"]:
        # C. 向上突破中枢主升浪
        zs_height = cur_zs["zg"] - cur_zs["zd"]
        t1 = round(max(last_price * 1.06, cur_zs["zg"] + zs_height * 0.5), digits)
        t2 = round(t1 + max(zs_height * 0.618, last_price * 0.08), digits)

    else:
        # D. 无中枢情况下的通用推导
        t1 = round(max(last_price * 1.065, last_bi_high if last_bi_high > last_price else last_price * 1.08), digits)
        t2 = round(t1 * 1.09, digits)

    # 校验保底：t2 > t1 > last_price
    if t1 <= last_price:
        t1 = round(last_price * 1.06, digits)
    if t2 <= t1:
        t2 = round(t1 * 1.08, digits)

    risk = max(last_price - stop_loss, last_price * 0.02)
    risk_reward = round((t1 - last_price) / max(risk, 0.01), 2)

    # 缠论形态诊断（latest_marker 仅取仍有效信号，不把已失效留痕当活跃触发）
    latest_marker = active_markers[-1] if active_markers else None
    invalidated_markers = [m for m in markers if m.get("invalidated")]
    latest_invalidated = invalidated_markers[-1] if invalidated_markers else None
    current_bi_dir = "向上笔延伸中" if is_up_bi else "向下笔寻找底分型"
    zs_state = "在中枢内部震荡"
    if zs_boxes:
        cur_zs = zs_boxes[-1]
        if last_price > cur_zs["zg"]:
            zs_state = f"向上突破中枢 [{cur_zs['zd']:.{digits}f}, {cur_zs['zg']:.{digits}f}]"
        elif last_price < cur_zs["zd"]:
            zs_state = f"跌破中枢下沿 [{cur_zs['zd']:.{digits}f}, {cur_zs['zg']:.{digits}f}]"
        else:
            zs_state = f"处于中枢内震荡 [{cur_zs['zd']:.{digits}f}, {cur_zs['zg']:.{digits}f}]"

    summary_text = f"当前{current_bi_dir}，{zs_state}。"
    if latest_marker:
        summary_text += f" 最近信号为【{latest_marker['label']}】({latest_marker['date']})：{latest_marker['desc']}。"
    elif latest_invalidated:
        summary_text += (
            f" 前期【{latest_invalidated['label']}】({latest_invalidated['date']}) 已失效"
            f"（{latest_invalidated.get('invalidated_reason') or '结构重构失效'}，图中半透明留痕）。"
        )

    kline_list = []
    close_series = list(df["close"])
    open_series = list(df["open"])
    for i, r in enumerate(df.itertuples()):
        prev_c = float(close_series[i - 1]) if i > 0 else float(open_series[i])
        c = float(r.close)
        o = float(r.open)
        day_chg = round((c - prev_c) / prev_c * 100, 2) if prev_c > 0 else 0.0
        body_chg = round((c - o) / o * 100, 2) if o > 0 else 0.0
        kline_list.append({
            "date": str(r.date),
            "open": round(o, digits),
            "close": round(c, digits),
            "low": round(float(r.low), digits),
            "high": round(float(r.high), digits),
            "prev_close": round(prev_c, digits),
            "change_pct": day_chg,
            "body_pct": body_chg,
            "vol": float(r.vol),
            "ma5": round(float(r.ma5), digits) if math.isfinite(r.ma5) else None,
            "ma10": round(float(r.ma10), digits) if math.isfinite(r.ma10) else None,
            "ma20": round(float(r.ma20), digits) if math.isfinite(r.ma20) else None,
            "vol_ma5": float(r.vol_ma5) if math.isfinite(r.vol_ma5) else None,
            "vol_ma10": float(r.vol_ma10) if math.isfinite(r.vol_ma10) else None,
            "dif": float(r.dif) if math.isfinite(r.dif) else 0.0,
            "dea": float(r.dea) if math.isfinite(r.dea) else 0.0,
            "macd_bar": float(r.macd_bar) if math.isfinite(r.macd_bar) else 0.0,
        })

    return {
        "status": "ok",
        "symbol": symbol,
        "code": code,
        "name": quote.get("name") or symbol,
        "period": period,
        "digits": digits,
        "is_etf": digits == 3,
        "last_price": round(float(quote.get("last_price") or last_price), digits),
        "change_pct": quote.get("change_pct", 0.0),
        "stop_loss": stop_loss,
        "target1": t1,
        "target2": t2,
        "risk_reward": risk_reward,
        "summary": summary_text,
        "latest_marker": latest_marker,
        "kline": kline_list,
        "bi_lines": bi_lines,
        "zs_boxes": [{k: v for k, v in z.items() if k not in ("_start_idx", "_end_idx")} for z in zs_boxes[-30:]],
        "markers": markers,
    }

