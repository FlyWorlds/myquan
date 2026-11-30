"""A 股代码与涨跌停幅度规则（中立工具；strategy / holdingStocks 均可依赖）。

禁止本模块 import holdingStocks。
"""

from __future__ import annotations


def code_key(code: str) -> str:
    return "".join(ch for ch in str(code) if ch.isdigit()).zfill(6)[-6:]


def sina_of(code: str) -> str:
    c = code_key(code)
    if c.startswith(("5", "6")):
        return f"sh{c}"
    if c.startswith(("43", "83", "87", "92")):
        return f"bj{c}"
    return f"sz{c}"


def market_of(code: str) -> str:
    s = sina_of(code)
    if s.startswith("sh"):
        return "上证"
    if s.startswith("bj"):
        return "北证"
    return "深证"


def limit_down_pct_of(code: str) -> float:
    """主板约10%；创业板/科创板约20%；ETF 约10%。涨停幅度相同。"""
    c = code_key(code)
    if c.startswith(("300", "301", "688", "689")):
        return 0.20
    return 0.10


limit_up_pct_of = limit_down_pct_of


def is_etf_code(code_or_symbol: str, name: str = "") -> bool:
    """全局判定是否为 ETF / LOF 基金（A股报价变动单位 0.001，保留 3 位小数）。"""
    s = str(code_or_symbol or "").strip()
    n = str(name or "").strip()
    if "etf" in s.lower() or "etf" in n.lower() or "lof" in s.lower() or "lof" in n.lower() or "基金" in n:
        return True
    import re
    m = re.search(r"\d{6}", s)
    if m:
        c = m.group(0)
        # 51xxxx (上海ETF), 56xxxx (上海ETF), 588xxx (科创板ETF), 50xxxx (上海LOF/基金)
        # 159xxx (深圳ETF), 16xxxx (深圳LOF/基金)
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

