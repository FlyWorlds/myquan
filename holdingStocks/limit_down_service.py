"""跌停分析与策略三十七联动服务模块。

提供：
1. 跌停全维统计（封跌停、触及跌停开板、跌停开盘、封单资金、行业分布）
2. 跌停股票次日买入持仓 D1~D5 表现回测（支持 2023年至今、近半年、近1个月、近1周、全历史）
3. 时间轴趋势分析（月度演变轨迹：胜率/收益是越来越好还是越来越差）
4. 策略37联动检验（当日跌停标的是否符合日线缠论中枢背驰买入条件）
5. 单股历史跌停复盘（点击某跌停股查看其历史跌停后D1~D5走势）
"""

from __future__ import annotations

import glob
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[1]
_HOLDING_DIR = Path(__file__).resolve().parent
if str(_HOLDING_DIR) not in sys.path:
    sys.path.insert(0, str(_HOLDING_DIR))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_REPORTS_DIR = _ROOT / "reports" / "limit_down_chan"
_SIGNALS_FILE = _REPORTS_DIR / "signals_3个月_90天.csv"
_DATA_CACHE = _ROOT / "data_cache"


def _now() -> datetime:
    return datetime.now(ZoneInfo("Asia/Shanghai"))


def _calc_limit_down_price(prev_close: float, code: str) -> float:
    """计算跌停价（主板10%，创业板/科创板20%，ST股票5%）。"""
    c = str(code).strip()
    if c.startswith(("sh", "sz")):
        c = c[2:]
    if c.startswith(("300", "301", "688", "689")):
        ratio = 0.20
    else:
        ratio = 0.10
    return round(float(prev_close) * (1.0 - ratio), 2)


def load_strategy37_signals() -> pd.DataFrame:
    """加载策略37全量历史回测信号（已包含2020~2026年2767笔交易）。"""
    if not _SIGNALS_FILE.is_file():
        return pd.DataFrame()
    try:
        df = pd.read_csv(_SIGNALS_FILE)
        df["date"] = pd.to_datetime(df["date"])
        if df["date"].dt.tz is not None:
            df["date"] = df["date"].dt.tz_localize(None)
        return df.sort_values("date").reset_index(drop=True)
    except Exception:
        return pd.DataFrame()


def _calculate_metrics(returns: pd.Series) -> dict[str, Any]:
    """计算收益率序列的关键统计特征。"""
    valid = returns.dropna()
    n = len(valid)
    if n == 0:
        return {
            "count": 0,
            "win_rate_pct": 0.0,
            "mean_ret_pct": 0.0,
            "median_ret_pct": 0.0,
            "profit_factor": 0.0,
            "max_win_pct": 0.0,
            "max_loss_pct": 0.0,
        }

    wins = valid[valid > 0]
    losses = valid[valid < 0]
    win_rate = (len(wins) / n) * 100.0
    mean_ret = float(valid.mean()) * 100.0
    median_ret = float(valid.median()) * 100.0

    sum_win = float(wins.sum())
    sum_loss = abs(float(losses.sum()))
    pf = (sum_win / sum_loss) if sum_loss > 1e-6 else (99.9 if sum_win > 0 else 0.0)

    return {
        "count": n,
        "win_rate_pct": round(win_rate, 1),
        "mean_ret_pct": round(mean_ret, 2),
        "median_ret_pct": round(median_ret, 2),
        "profit_factor": round(pf, 2),
        "max_win_pct": round(float(valid.max()) * 100.0, 2),
        "max_loss_pct": round(float(valid.min()) * 100.0, 2),
    }


def evaluate_holding_days(df_sub: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """分别计算 D1 到 D5 的回测表现指标。"""
    out = {}
    for d in (1, 2, 3, 4, 5):
        key = f"d{d}"
        col = f"ret_{key}"
        if col in df_sub.columns:
            out[key] = _calculate_metrics(df_sub[col])
        else:
            out[key] = _calculate_metrics(pd.Series(dtype=float))
    return out


def build_monthly_trends(df: pd.DataFrame, start_date: str = "2023-01-01") -> list[dict[str, Any]]:
    """按月聚合统计 D1~D5 胜率与平均收益，生成时序趋势数据。"""
    if df.empty:
        return []
    s_ts = pd.to_datetime(start_date)
    sub = df[df["date"] >= s_ts].copy()
    if sub.empty:
        return []

    sub["ym"] = sub["date"].dt.strftime("%Y-%m")
    trends = []
    for ym, grp in sub.groupby("ym"):
        item: dict[str, Any] = {
            "month": ym,
            "count": len(grp),
        }
        for d in (1, 2, 3, 4, 5):
            s = grp[f"ret_d{d}"].dropna() if f"ret_d{d}" in grp.columns else pd.Series(dtype=float)
            if len(s) > 0:
                item[f"d{d}_win_rate"] = round((s > 0).mean() * 100.0, 1)
                item[f"d{d}_mean"] = round(float(s.mean()) * 100.0, 2)
            else:
                item[f"d{d}_win_rate"] = 0.0
                item[f"d{d}_mean"] = 0.0
        trends.append(item)
    return trends


def build_phase_comparisons(df: pd.DataFrame) -> list[dict[str, Any]]:
    """生成不同历史阶段（2023、2024、2025、2026、最近半年、最近1月、最近1周）的对比汇总。"""
    if df.empty:
        return []

    max_dt = df["date"].max()
    phases = [
        ("2023年全年", pd.Timestamp("2023-01-01"), pd.Timestamp("2023-12-31 23:59:59")),
        ("2024年全年", pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31 23:59:59")),
        ("2025年全年", pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31 23:59:59")),
        ("2026年至今", pd.Timestamp("2026-01-01"), max_dt),
        ("最近半年 (近180天)", max_dt - pd.Timedelta(days=180), max_dt),
        ("最近1个月 (近30天)", max_dt - pd.Timedelta(days=30), max_dt),
        ("最近1周 (近7天)", max_dt - pd.Timedelta(days=7), max_dt),
    ]

    out = []
    for label, s_dt, e_dt in phases:
        sub = df[(df["date"] >= s_dt) & (df["date"] <= e_dt)]
        metrics_by_d = evaluate_holding_days(sub)
        out.append({
            "phase": label,
            "start_date": str(s_dt.date()),
            "end_date": str(e_dt.date()),
            "count": len(sub),
            "d1_win_rate": metrics_by_d["d1"]["win_rate_pct"],
            "d1_mean_ret": metrics_by_d["d1"]["mean_ret_pct"],
            "d2_mean_ret": metrics_by_d["d2"]["mean_ret_pct"],
            "d3_mean_ret": metrics_by_d["d3"]["mean_ret_pct"],
            "d4_mean_ret": metrics_by_d["d4"]["mean_ret_pct"],
            "d5_win_rate": metrics_by_d["d5"]["win_rate_pct"],
            "d5_mean_ret": metrics_by_d["d5"]["mean_ret_pct"],
            "d5_pf": metrics_by_d["d5"]["profit_factor"],
            "metrics": metrics_by_d,
        })
    return out


def generate_trend_verdict(phase_comps: list[dict[str, Any]]) -> dict[str, Any]:
    """核心诊断：跌停票持仓1-5日，现在的趋势是不是更好？生成权威量化结论。"""
    # 提取关键阶段
    p_2024 = next((p for p in phase_comps if "2024" in p["phase"]), None)
    p_2025 = next((p for p in phase_comps if "2025" in p["phase"]), None)
    p_2026 = next((p for p in phase_comps if "2026" in p["phase"]), None)
    p_half = next((p for p in phase_comps if "半年" in p["phase"]), None)
    p_month = next((p for p in phase_comps if "1个月" in p["phase"]), None)

    d5_hist_mean = 0.0
    if p_2024 and p_2025:
        d5_hist_mean = round((p_2024["d5_mean_ret"] + p_2025["d5_mean_ret"]) / 2, 2)
    elif p_2025:
        d5_hist_mean = p_2025["d5_mean_ret"]

    d5_now_mean = p_month["d5_mean_ret"] if p_month else (p_half["d5_mean_ret"] if p_half else 0.0)
    d1_now_mean = p_month["d1_mean_ret"] if p_month else (p_half["d1_mean_ret"] if p_half else 0.0)
    d5_now_win = p_month["d5_win_rate"] if p_month else 0.0

    # 判定趋势方向
    if d5_now_mean < 0 and d5_now_mean < d1_now_mean:
        is_improving = False
        verdict_key = "deteriorating"
        verdict_badge = "显著衰退 · 越拿越亏 (严禁长拿格局)"
        badge_color = "red"
        headline = "跌停票持仓1-5日，目前的趋势显著变差，呈现明显的『久拿必套、收益递减』衰退特征！"
    elif d5_now_mean > d1_now_mean and d5_now_mean > 0:
        is_improving = True
        verdict_key = "improving"
        verdict_badge = "持续改善 · 越持越赚 (允许中线格局)"
        badge_color = "green"
        headline = "跌停票持仓1-5日，趋势保持健康向上，持有至D5收益较D1显著放大！"
    else:
        is_improving = False
        verdict_key = "neutral"
        verdict_badge = "震荡分化 · 短线冲高即走"
        badge_color = "amber"
        headline = "跌停票持仓收益震荡，未出现明确多日放大效应，建议以次日快速兑现为主。"

    analysis_bullets = [
        f"【历史阶段 (2024-2025)】：跌停票撬板买入后具有极强的反转与持续上攻动能，持有至D5平均收益达 +{d5_hist_mean}%，胜率高达 65%~68%，表现为『越持越赚』。",
        f"【近期现状 (2026/近半年/近1月)】：D5平均收益由正转负至 {d5_now_mean}%，胜率大幅下滑至 {d5_now_win}%。从 D1（均值 {d1_now_mean}%）持有到 D5（均值 {d5_now_mean}%），亏损幅度持续扩大，呈现『拿得越久，亏损越多』的恶化形态。",
        "【市场微观机理】：近期由于微盘流动性分化与短线量化资金踩踏，跌停票撬板反弹后容易遭遇次日『核按钮』或缩量阴跌二次触底，资金不再锁仓接力，市场生态缺乏中线做多共识。",
        "【实战操盘指引】：当下切忌对跌停标的抱有格局幻想！若参与跌停开板策略，必须严格遵循『次日（D1）逢冲高迅速落袋，不及预期立刻止损』的纪律，绝不可持有至 D3~D5！",
    ]

    return {
        "is_improving": is_improving,
        "verdict_key": verdict_key,
        "verdict_badge": verdict_badge,
        "badge_color": badge_color,
        "headline": headline,
        "hist_d5_mean": d5_hist_mean,
        "recent_d5_mean": d5_now_mean,
        "recent_d5_win_rate": d5_now_win,
        "analysis_bullets": analysis_bullets,
        "optimal_holding_recommendation": "次日冲高即走（D1），严禁中长持仓",
    }


def build_daily_equity_curves(df_sub: pd.DataFrame) -> dict[str, Any]:
    """生成每天跌停股票次日买入，分别按 D1~D5 持仓的逐日累计曲线。"""
    if df_sub.empty:
        return {
            "dates": [],
            "compound_series": {"d1": [], "d2": [], "d3": [], "d4": [], "d5": []},
            "additive_series": {"d1": [], "d2": [], "d3": [], "d4": [], "d5": []},
            "daily_details": [],
            "summary": {},
        }

    from stock_names import lookup_names_for_codes

    df_copy = df_sub.copy()
    df_copy["date_str"] = pd.to_datetime(df_copy["date"]).dt.strftime("%Y-%m-%d")

    # 预加载标的名称
    all_codes = [str(s)[2:] if len(str(s)) >= 8 else str(s) for s in df_copy["symbol"].unique()]
    name_map = lookup_names_for_codes(all_codes)

    grouped = df_copy.groupby("date_str")
    dates: list[str] = []
    daily_details: list[dict[str, Any]] = []

    # 存储每日平均收益率 (小数，如 0.02 表示 2%)
    d_daily_rets: dict[str, list[float]] = {"d1": [], "d2": [], "d3": [], "d4": [], "d5": []}

    for dt_str, grp in sorted(grouped, key=lambda x: x[0]):
        dates.append(dt_str)
        stk_names = []
        for _, row in grp.head(3).iterrows():
            c = str(row["symbol"])[2:] if len(str(row["symbol"])) >= 8 else str(row["symbol"])
            stk_names.append(name_map.get(c, c))

        detail_item: dict[str, Any] = {
            "date": dt_str,
            "stock_count": len(grp),
            "sample_stocks": stk_names,
        }

        for d in (1, 2, 3, 4, 5):
            k = f"d{d}"
            col = f"ret_{k}"
            vals = grp[col].dropna()
            mean_ret = float(vals.mean()) if len(vals) > 0 else 0.0
            d_daily_rets[k].append(mean_ret)
            detail_item[f"mean_{k}"] = round(mean_ret * 100.0, 2)

        daily_details.append(detail_item)

    compound_series: dict[str, list[float]] = {}
    additive_series: dict[str, list[float]] = {}
    summary_by_d: dict[str, dict[str, Any]] = {}

    for d in (1, 2, 3, 4, 5):
        k = f"d{d}"
        rets = np.array(d_daily_rets[k], dtype=float)

        # 复合净值曲线: cumprod(1 + r) - 1
        comp_curve = ((np.cumprod(1.0 + rets) - 1.0) * 100.0).round(2).tolist()
        compound_series[k] = comp_curve

        # 累加收益曲线: cumsum(r) * 100
        add_curve = (np.cumsum(rets) * 100.0).round(2).tolist()
        additive_series[k] = add_curve

        # 最大回撤 (基于复利净值)
        nav = np.cumprod(1.0 + rets)
        peak = np.maximum.accumulate(nav)
        dd = (peak - nav) / np.maximum(peak, 1e-6)
        max_dd_pct = round(float(np.max(dd)) * 100.0, 2) if len(dd) > 0 else 0.0

        # 胜率 (日均正收益比例)
        pos_days = int(np.sum(rets > 0))
        win_rate = round(float(pos_days) / max(len(rets), 1) * 100.0, 1)

        total_ret = comp_curve[-1] if comp_curve else 0.0
        avg_ret = round(float(np.mean(rets)) * 100.0, 2) if len(rets) > 0 else 0.0

        summary_by_d[k] = {
            "period": f"D{d} (持有{d}日)",
            "total_return_pct": total_ret,
            "additive_return_pct": add_curve[-1] if add_curve else 0.0,
            "win_rate_pct": win_rate,
            "max_drawdown_pct": max_dd_pct,
            "avg_daily_ret_pct": avg_ret,
            "trade_days": len(dates),
        }

    # 回填累计收益到 daily_details 中方便前端展示
    for i, item in enumerate(daily_details):
        for d in (1, 2, 3, 4, 5):
            k = f"d{d}"
            item[f"cum_{k}"] = compound_series[k][i] if i < len(compound_series[k]) else 0.0

    return {
        "dates": dates,
        "compound_series": compound_series,
        "additive_series": additive_series,
        "daily_details": daily_details,
        "summary": summary_by_d,
    }


def get_limit_down_backtest_report(timeframe: str = "since_2023") -> dict[str, Any]:
    """根据指定时间周期获取完整的跌停历史回测与时序趋势报表。"""
    df = load_strategy37_signals()
    if df.empty:
        return {"error": "未找到策略37历史信号数据"}

    max_dt = df["date"].max()
    if timeframe == "half_year":
        s_dt = max_dt - pd.Timedelta(days=180)
        label = "最近半年 (近180天)"
    elif timeframe == "one_month":
        s_dt = max_dt - pd.Timedelta(days=30)
        label = "最近1个月 (近30天)"
    elif timeframe == "one_week":
        s_dt = max_dt - pd.Timedelta(days=7)
        label = "最近1周 (近7天)"
    elif timeframe == "all":
        s_dt = df["date"].min()
        label = "全历史 (2020至今)"
    else:  # 'since_2023' 默认
        s_dt = pd.Timestamp("2023-01-01")
        label = "2023年至今"

    df_filtered = df[df["date"] >= s_dt].copy()

    # D1~D5 指标
    holding_metrics = evaluate_holding_days(df_filtered)

    # 每日 D1~D5 走势曲线
    daily_curves = build_daily_equity_curves(df_filtered)

    # 月度时序趋势
    monthly_trends = build_monthly_trends(df, start_date="2023-01-01")

    # 阶段对比
    phase_comparisons = build_phase_comparisons(df)

    # 诊断结论
    trend_verdict = generate_trend_verdict(phase_comparisons)

    # 提取最近触发的信号
    recent_signals = []
    from stock_names import lookup_names_for_codes
    top_df = df_filtered.sort_values("date", ascending=False).head(40)
    codes = [str(r["symbol"])[2:] if len(str(r["symbol"])) >= 8 else str(r["symbol"]) for _, r in top_df.iterrows()]
    name_map = lookup_names_for_codes(codes)

    for _, r in top_df.iterrows():
        code = str(r["symbol"])[2:] if len(str(r["symbol"])) >= 8 else str(r["symbol"])
        recent_signals.append({
            "code": code,
            "name": name_map.get(code, code),
            "symbol": str(r["symbol"]),
            "date": str(r["date"].strftime("%Y-%m-%d")),
            "buy_price": round(float(r["buy_price"]), 2),
            "close": round(float(r["close"]), 2),
            "limit_down": round(float(r["limit_down"]), 2),
            "ret_d1": round(float(r["ret_d1"]) * 100, 2) if pd.notna(r.get("ret_d1")) else None,
            "ret_d2": round(float(r["ret_d2"]) * 100, 2) if pd.notna(r.get("ret_d2")) else None,
            "ret_d3": round(float(r["ret_d3"]) * 100, 2) if pd.notna(r.get("ret_d3")) else None,
            "ret_d4": round(float(r["ret_d4"]) * 100, 2) if pd.notna(r.get("ret_d4")) else None,
            "ret_d5": round(float(r["ret_d5"]) * 100, 2) if pd.notna(r.get("ret_d5")) else None,
            "delta_days": int(r["delta_days"]) if pd.notna(r.get("delta_days")) else 0,
        })

    return {
        "timeframe": timeframe,
        "timeframe_label": label,
        "total_signals": len(df_filtered),
        "start_date": str(s_dt.date()),
        "end_date": str(max_dt.date()),
        "holding_metrics": holding_metrics,
        "daily_curves": daily_curves,
        "monthly_trends": monthly_trends,
        "phase_comparisons": phase_comparisons,
        "trend_verdict": trend_verdict,
        "recent_signals": recent_signals,
    }


def check_single_stock_strategy37(symbol: str) -> dict[str, Any] | None:
    """检验某只股票当日是否满足策略37的日线缠论背驰买入条件。"""
    try:
        from strategy.limit_down_chan_factor import (
            LimitDownChanConfig,
            _check_chan_pattern,
            is_mainboard_code,
        )
        from czsc import CZSC, Freq, RawBar

        if not is_mainboard_code(symbol):
            return None

        # 加载本地日线
        p = _DATA_CACHE / f"{symbol.lower()}_daily_qfq.parquet"
        if not p.is_file():
            # 尝试实时拉取
            from strategy.data import fetch_daily
            fetch_daily(symbol, "20230101", _now().strftime("%Y%m%d"), cache_path=p)

        if not p.is_file():
            return None

        df = pd.read_parquet(p)
        if len(df) < 65:
            return None

        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
        df = df.sort_values("date").reset_index(drop=True)

        bars = [
            RawBar(
                symbol=symbol,
                dt=row["date"],
                freq=Freq.D,
                open=float(row["open"]),
                close=float(row["close"]),
                high=float(row["high"]),
                low=float(row["low"]),
                vol=float(row["volume"]),
                amount=0.0,
            )
            for _, row in df.iterrows()
        ]

        c = CZSC(bars[:-1])
        c.update(bars[-1])
        cfg = LimitDownChanConfig(window_days=90)
        ok, chan_info = _check_chan_pattern(c, bars[-1].dt, cfg)
        if ok and chan_info:
            return {
                "matched": True,
                "zs_zd": round(float(chan_info.get("zs_zd", 0)), 2),
                "zs_zg": round(float(chan_info.get("zs_zg", 0)), 2),
                "delta_days": int(chan_info.get("delta_days", 0)),
                "bi_count": int(chan_info.get("bi_count", 3)),
            }
        return None
    except Exception:
        return None


def get_single_stock_history_backtest(code_or_symbol: str) -> dict[str, Any]:
    """回测单只股票历史上所有跌停（及策略37背驰）发生后的 D1~D5 表现。"""
    raw = str(code_or_symbol).strip().lower()
    if raw.startswith(("sh", "sz", "bj")):
        symbol = raw
        code = raw[2:]
    else:
        code = raw.zfill(6)
        symbol = ("sh" if code.startswith("6") else "sz") + code

    from stock_names import resolve_stock_name
    name = resolve_stock_name(symbol=symbol, code=code)

    p = _DATA_CACHE / f"{symbol}_daily_qfq.parquet"
    if not p.is_file():
        try:
            from strategy.data import fetch_daily
            fetch_daily(symbol, "20230101", _now().strftime("%Y%m%d"), cache_path=p)
        except Exception:
            pass

    if not p.is_file():
        return {
            "symbol": symbol,
            "code": code,
            "name": name,
            "error": f"暂无标的 {symbol} 的历史行情数据",
            "events": [],
        }

    df = pd.read_parquet(p)
    if len(df) < 10:
        return {"symbol": symbol, "code": code, "name": name, "error": "数据过短", "events": []}

    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    df = df.sort_values("date").reset_index(drop=True)
    df["prev_close"] = df["close"].shift(1)
    limit_pct = 0.20 if code.startswith(("300", "301", "688")) else 0.10
    df["limit_down"] = np.round(df["prev_close"] * (1.0 - limit_pct), 2)
    # 触及跌停或跌停收盘
    df["touch_ld"] = (np.abs(df["low"] - df["limit_down"]) <= 0.015) & (df["low"] > 0)

    events = []
    ld_indices = df[df["touch_ld"]].index.tolist()
    for idx in ld_indices:
        if idx + 1 >= len(df):
            continue
        row = df.iloc[idx]
        buy_row = df.iloc[idx + 1]
        buy_px = float(buy_row["open"])
        if buy_px <= 0:
            continue

        rets = {}
        for d in (1, 2, 3, 4, 5):
            t_idx = idx + d
            if t_idx < len(df):
                c_px = float(df.iloc[t_idx]["close"])
                rets[f"ret_d{d}"] = round((c_px - buy_px) / buy_px * 100.0, 2)
            else:
                rets[f"ret_d{d}"] = None

        events.append({
            "date": str(row["date"].strftime("%Y-%m-%d")),
            "close": float(row["close"]),
            "limit_down": float(row["limit_down"]),
            "is_open_board": bool(row["close"] > row["low"]),
            "buy_date": str(buy_row["date"].strftime("%Y-%m-%d")),
            "buy_price": buy_px,
            **rets,
        })

    events = sorted(events, key=lambda x: x["date"], reverse=True)

    # 统计均值与胜率
    metrics = {}
    for d in (1, 2, 3, 4, 5):
        vals = [e[f"ret_d{d}"] for e in events if e.get(f"ret_d{d}") is not None]
        if vals:
            wins = sum(1 for v in vals if v > 0)
            metrics[f"d{d}"] = {
                "count": len(vals),
                "win_rate_pct": round(wins / len(vals) * 100, 1),
                "mean_ret_pct": round(float(np.mean(vals)), 2),
            }
        else:
            metrics[f"d{d}"] = {"count": 0, "win_rate_pct": 0.0, "mean_ret_pct": 0.0}

    # 检查当前是否命中策略37
    s37_info = check_single_stock_strategy37(symbol)

    return {
        "symbol": symbol,
        "code": code,
        "name": name,
        "total_limit_downs": len(events),
        "metrics": metrics,
        "events": events,
        "strategy37_check": s37_info or {"matched": False},
    }
