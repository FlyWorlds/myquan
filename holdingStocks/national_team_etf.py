"""国家队宽基 ETF 持仓与日频流通规模追踪服务 (national_team_etf.py)。

数据全部来自公开权威通道：
1. 上交所 (query.sse.com.cn) & 深交所 (szse.cn) 官方日频 ETF 基金份额
2. 东方财富/天天基金 (api.fund.eastmoney.com / fundf10.eastmoney.com) 每日单位净值、持有人结构 (cyrjg)、季度申赎 (gmbd) 及基金年报/季报 (np-cnotice-fund) 前十名场内持有人明细
3. 东方财富实时行情 (push2.eastmoney.com) 现价、涨跌幅、换手率、成交额及实时流通规模
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import os
import re
import threading
import time
from typing import Any
import urllib.request

import akshare as ak
import pandas as pd
import requests

from holdingStocks.trading_calendar import last_trading_day_on_or_before, previous_trading_day

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(ROOT_DIR, "data_cache")
DAILY_SCALE_CACHE = os.path.join(CACHE_DIR, "national_team_daily_scale.parquet")
REPORTS_CACHE = os.path.join(CACHE_DIR, "national_team_reports.json")

_PAYLOAD_LOCK = threading.Lock()
_CACHED_PAYLOAD: dict[str, Any] | None = None
_CACHED_TS = 0.0
_PAYLOAD_TTL_SEC = 180.0
_REPORTS_TTL_SEC = 12 * 3600.0

NATIONAL_TEAM_ETFS: list[dict[str, str]] = [
    {"code": "510300", "name": "华泰柏瑞沪深300ETF", "index_name": "沪深300", "exchange": "sh", "secid": "1.510300"},
    {"code": "510310", "name": "易方达沪深300ETF", "index_name": "沪深300", "exchange": "sh", "secid": "1.510310"},
    {"code": "510330", "name": "华夏沪深300ETF", "index_name": "沪深300", "exchange": "sh", "secid": "1.510330"},
    {"code": "159919", "name": "嘉实沪深300ETF", "index_name": "沪深300", "exchange": "sz", "secid": "0.159919"},
    {"code": "510050", "name": "华夏上证50ETF", "index_name": "上证50", "exchange": "sh", "secid": "1.510050"},
    {"code": "510500", "name": "南方中证500ETF", "index_name": "中证500", "exchange": "sh", "secid": "1.510500"},
    {"code": "159922", "name": "嘉实中证500ETF", "index_name": "中证500", "exchange": "sz", "secid": "0.159922"},
    {"code": "512100", "name": "南方中证1000ETF", "index_name": "中证1000", "exchange": "sh", "secid": "1.512100"},
    {"code": "159845", "name": "华夏中证1000ETF", "index_name": "中证1000", "exchange": "sz", "secid": "0.159845"},
    {"code": "560010", "name": "广发中证1000ETF", "index_name": "中证1000", "exchange": "sh", "secid": "1.560010"},
    {"code": "159915", "name": "易方达创业板ETF", "index_name": "创业板", "exchange": "sz", "secid": "0.159915"},
    {"code": "588000", "name": "华夏科创50ETF", "index_name": "科创50", "exchange": "sh", "secid": "1.588000"},
]

_ETF_CODES = {item["code"] for item in NATIONAL_TEAM_ETFS}
_COMPLETE_ENTITY_RE = re.compile(r"(公司|计划|基金|银行|集团|中心|产品|证券|保险|资管|组合|号|）|\))$")
_CONT_PREFIX_RE = re.compile(r"^(?:限责任公司|责任公司|有限公司|司－|司-|产品|计划|基金|资产管理计划|投资基金|－|-|（|\()")
_NATIONAL_TEAM_KEYWORDS = ("汇金", "证金", "中国证券金融", "全国社保", "社保基金", "国新投资", "诚通控股", "梧桐树")


def _http_get_text(url: str, headers: dict[str, str] | None = None, timeout: float = 10.0) -> str:
    req_headers = {"User-Agent": "Mozilla/5.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _recent_trading_days(count: int = 80, end_dt: date | None = None) -> list[str]:
    """Return `count` recent A-share trading days in YYYY-MM-DD ascending order."""
    cur = last_trading_day_on_or_before(end_dt or datetime.now().date())
    days: list[str] = []
    for _ in range(count):
        days.append(cur.strftime("%Y-%m-%d"))
        cur = previous_trading_day(cur)
    days.reverse()
    return days


def is_national_team_holder(name: str) -> bool:
    return any(kw in str(name or "") for kw in _NATIONAL_TEAM_KEYWORDS)


def parse_top10_holders_from_report_text(txt: str) -> list[dict[str, Any]]:
    """Parse section `前十名持有人` from Eastmoney periodic fund report text."""
    m = re.search(r"前十名持有人(.*?)(?:\n\s*8\.\d|\n\s*§|\Z)", txt or "", re.S)
    if not m:
        return []
    lines = m.group(1).splitlines()
    data_lines: list[str] = []
    started = False
    for line in lines:
        s = line.strip()
        if not started:
            if re.match(r"^1\s+\S", s):
                started = True
                data_lines.append(line)
            continue
        if s.startswith("注：") or s.startswith("8.") or "持有份额总" in s or "期末基金管理人" in s or s == "合计":
            break
        if re.match(r"^11\s+", s) or s.startswith("合计 "):
            break
        data_lines.append(line)

    records: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    pending_prefix: list[str] = []
    num_pat = re.compile(r"([\d,]+\.\d{2})\s+(\d+(?:\.\d+)?)\s*%?")

    for line in data_lines:
        s = line.strip()
        if not s:
            continue
        expected_rank = len(records) + (1 if cur is not None else 0) + 1
        m_rank = re.match(r"^(\d{1,2})\s+(.*)$", s)
        if m_rank and int(m_rank.group(1)) == expected_rank and expected_rank <= 10:
            if cur is not None:
                records.append(cur)
            cur = {"rank": expected_rank, "raw": [*pending_prefix, m_rank.group(2)]}
            pending_prefix = []
            continue

        if cur is None:
            continue

        joined_cur = " ".join(cur["raw"])
        has_numbers = bool(num_pat.search(joined_cur))
        cur_name_only = re.sub(r"\s+", "", num_pat.sub("", joined_cur))
        # When PDF wraps a >=3-line cell, line 1 of row N+1 often appears right above rank N+1
        if has_numbers and _COMPLETE_ENTITY_RE.search(cur_name_only) and not _CONT_PREFIX_RE.match(s):
            pending_prefix.append(s)
        else:
            cur["raw"].append(s)

    if cur is not None:
        records.append(cur)

    parsed: list[dict[str, Any]] = []
    for rec in records:
        joined = " ".join(rec["raw"])
        m_num = num_pat.search(joined)
        if not m_num:
            continue
        shares = float(m_num.group(1).replace(",", ""))
        ratio_pct = float(m_num.group(2))
        name_part = (joined[:m_num.start()] + " " + joined[m_num.end():]).strip()
        name = re.sub(r"\s+", "", name_part)
        parsed.append({
            "rank": rec["rank"],
            "name": name,
            "shares": shares,
            "shares_yi": round(shares / 1e8, 4),
            "ratio_pct": round(ratio_pct, 2),
            "is_national_team": is_national_team_holder(name),
        })
    return parsed


def _parse_cyrjg(code: str) -> list[dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=cyrjg&code={code}"
    txt = _http_get_text(url, headers={"Referer": "https://fundf10.eastmoney.com/"})
    rows = re.findall(
        r"<tr><td>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td></tr>",
        txt,
    )
    out: list[dict[str, Any]] = []

    def _pct(val: str) -> float | None:
        v = val.strip().replace("%", "").replace("---", "")
        try:
            return round(float(v), 2)
        except Exception:
            return None

    for dt, inst, pers, internal, total in rows[:8]:
        out.append({
            "date": dt.strip(),
            "inst_ratio_pct": _pct(inst),
            "personal_ratio_pct": _pct(pers),
            "internal_ratio_pct": _pct(internal),
            "total_shares_yi": _pct(total.replace(",", "")),
        })
    return out


def _parse_gmbd(code: str) -> list[dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=gmbd&code={code}"
    txt = _http_get_text(url, headers={"Referer": "https://fundf10.eastmoney.com/"})
    rows = re.findall(
        r"<tr><td>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td></tr>",
        txt,
    )
    out: list[dict[str, Any]] = []

    def _num(val: str) -> float | None:
        v = val.strip().replace(",", "").replace("%", "").replace("---", "")
        try:
            return round(float(v), 2)
        except Exception:
            return None

    for dt, buy, redeem, end_shares, end_nav_asset, asset_chg_pct in rows[:8]:
        out.append({
            "date": dt.strip(),
            "purchase_yi": _num(buy),
            "redemption_yi": _num(redeem),
            "end_shares_yi": _num(end_shares),
            "end_asset_yi": _num(end_nav_asset),
            "asset_change_pct": _num(asset_chg_pct),
        })
    return out


def _fetch_report_holders_for_etf(code: str) -> dict[str, Any]:
    cyrjg = _parse_cyrjg(code)
    gmbd = _parse_gmbd(code)

    jjgg_url = f"https://api.fund.eastmoney.com/f10/JJGG?fundCode={code}&pageIndex=1&pageSize=20&type=3"
    jjgg = json.loads(_http_get_text(jjgg_url, headers={"Referer": "https://fundf10.eastmoney.com/"}))
    items = jjgg.get("Data") or []

    annual_reports: list[dict[str, Any]] = []
    for item in items:
        title = str(item.get("TITLE") or "")
        if "年度报告" not in title or "摘要" in title:
            continue
        art_code = str(item.get("ID") or "")
        if not art_code:
            continue
        try:
            first_url = f"https://np-cnotice-fund.eastmoney.com/api/content/ann?art_code={art_code}&client_source=web&page_index=1"
            d1 = json.loads(_http_get_text(first_url)).get("data") or {}
            page_size = int(d1.get("page_size") or 1)
            start_page = max(1, page_size - 8)
            pages = [d1.get("notice_content", "")] if start_page == 1 else []
            for p in range(max(2, start_page) if start_page == 1 else start_page, page_size + 1):
                pu = f"https://np-cnotice-fund.eastmoney.com/api/content/ann?art_code={art_code}&client_source=web&page_index={p}"
                dp = json.loads(_http_get_text(pu)).get("data") or {}
                pages.append(dp.get("notice_content", ""))
            holders = parse_top10_holders_from_report_text("".join(pages))
            if holders:
                nt_holders = [h for h in holders if h["is_national_team"]]
                annual_reports.append({
                    "title": title,
                    "publish_date": str(item.get("PUBLISHDATEDesc") or "")[:10],
                    "report_year": title[:4] if title[:4].isdigit() else "",
                    "holders": holders,
                    "national_team_shares_yi": round(sum(h["shares_yi"] for h in nt_holders), 2),
                    "national_team_ratio_pct": round(sum(h["ratio_pct"] for h in nt_holders), 2),
                })
        except Exception:
            continue
        if len(annual_reports) >= 2:
            break

    return {
        "code": code,
        "cyrjg": cyrjg,
        "gmbd": gmbd,
        "annual_reports": annual_reports,
    }


def _load_or_refresh_reports(force_refresh: bool = False) -> dict[str, Any]:
    os.makedirs(CACHE_DIR, exist_ok=True)
    if not force_refresh and os.path.exists(REPORTS_CACHE):
        try:
            age = time.time() - os.path.getmtime(REPORTS_CACHE)
            if age < _REPORTS_TTL_SEC:
                with open(REPORTS_CACHE, "r", encoding="utf-8") as fh:
                    cached = json.load(fh)
                if isinstance(cached, dict) and len(cached) >= len(NATIONAL_TEAM_ETFS):
                    return cached
        except Exception:
            pass

    results: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(_fetch_report_holders_for_etf, [e["code"] for e in NATIONAL_TEAM_ETFS]):
            results[res["code"]] = res

    tmp = REPORTS_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, REPORTS_CACHE)
    return results


_HTTP_LOCAL = threading.local()


def _sse_session() -> requests.Session:
    s = getattr(_HTTP_LOCAL, "sess", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"Referer": "https://www.sse.com.cn/", "User-Agent": "Mozilla/5.0"})
        _HTTP_LOCAL.sess = s
    return s


def _fetch_sse_day_shares(day_str: str) -> list[dict[str, Any]]:
    url = "https://query.sse.com.cn/commonQuery.do"
    params = {
        "isPagination": "true",
        "pageHelp.pageSize": "10000",
        "pageHelp.pageNo": "1",
        "pageHelp.beginPage": "1",
        "pageHelp.cacheSize": "1",
        "pageHelp.endPage": "1",
        "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
        "STAT_DATE": day_str,
    }
    try:
        r = _sse_session().get(url, params=params, timeout=10)
        res = r.json().get("result") or []
        out: list[dict[str, Any]] = []
        for row in res:
            code = str(row.get("SEC_CODE") or "").strip()
            if code not in _ETF_CODES:
                continue
            try:
                shares = float(row["TOT_VOL"]) * 10000.0
            except Exception:
                continue
            out.append({"date": day_str, "code": code, "shares": shares})
        return out
    except Exception:
        return []


def _fetch_szse_range_shares(start_date: str, end_date: str) -> list[dict[str, Any]]:
    """Fetch SZSE daily ETF shares in <=150-day chunks (SZSE caps single query at 6 months)."""
    out: list[dict[str, Any]] = []
    try:
        cur_start = datetime.strptime(start_date[:10], "%Y-%m-%d").date()
        final_end = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
    except Exception:
        return out

    while cur_start <= final_end:
        cur_end = min(final_end, cur_start + timedelta(days=150))
        try:
            df = ak.fund_scale_daily_szse(
                start_date=cur_start.strftime("%Y%m%d"),
                end_date=cur_end.strftime("%Y%m%d"),
                symbol="ETF",
            )
            if df is not None and not df.empty:
                df = df[df["基金代码"].astype(str).isin(_ETF_CODES)].copy()
                for _, r in df.iterrows():
                    shares = pd.to_numeric(r.get("基金份额"), errors="coerce")
                    if pd.isna(shares):
                        continue
                    out.append({
                        "date": str(r["日期"])[:10],
                        "code": str(r["基金代码"]).zfill(6),
                        "shares": float(shares),
                    })
        except Exception:
            pass
        cur_start = cur_end + timedelta(days=1)
    return out


def _fetch_etf_nav_history(code: str, max_pages: int = 20) -> list[dict[str, Any]]:
    """Fetch paginated Eastmoney unit NAV history (20 rows per page)."""
    out: list[dict[str, Any]] = []
    sess = _sse_session()
    for page in range(1, max_pages + 1):
        url = f"https://api.fund.eastmoney.com/f10/lsjz?fundCode={code}&pageIndex={page}&pageSize=20"
        try:
            resp = sess.get(url, headers={"Referer": "https://fundf10.eastmoney.com/"}, timeout=8)
            data = resp.json()
            items = (data.get("Data") or {}).get("LSJZList") or []
            if not items:
                break
            for row in items:
                dt = str(row.get("FSRQ") or "")[:10]
                try:
                    nav = float(row["DWJZ"])
                except Exception:
                    continue
                try:
                    chg = float(row["JZZZL"]) if row.get("JZZZL") not in (None, "") else 0.0
                except Exception:
                    chg = 0.0
                out.append({"date": dt, "code": code, "nav": nav, "nav_change_pct": chg})
            if len(items) < 20:
                break
        except Exception:
            break
    return out


def _load_or_update_daily_scale(force_refresh: bool = False) -> pd.DataFrame:
    os.makedirs(CACHE_DIR, exist_ok=True)
    target_days = _recent_trading_days(370)
    latest_target = target_days[-1]

    existing = pd.DataFrame()
    if os.path.exists(DAILY_SCALE_CACHE):
        try:
            existing = pd.read_parquet(DAILY_SCALE_CACHE)
        except Exception:
            existing = pd.DataFrame()

    existing_dates = set(existing["date"].astype(str)) if not existing.empty else set()
    missing_days = [d for d in target_days if d not in existing_dates]
    if force_refresh and latest_target not in missing_days:
        missing_days.append(latest_target)

    need_nav_backfill = (
        existing.empty
        or "nav" not in existing.columns
        or int(existing["nav"].isna().sum()) > 10
        or len(missing_days) > 20
    )

    if missing_days or need_nav_backfill or existing.empty:
        new_rows: list[dict[str, Any]] = []
        if missing_days:
            # 1. SSE missing days
            with ThreadPoolExecutor(max_workers=16) as ex:
                for chunk in ex.map(_fetch_sse_day_shares, missing_days):
                    new_rows.extend(chunk)
            # 2. SZSE missing window (auto-chunked)
            new_rows.extend(_fetch_szse_range_shares(min(missing_days), max(missing_days)))

        shares_df = pd.DataFrame(new_rows)
        if not existing.empty:
            base_shares = existing[["date", "code", "shares"]].copy()
            if not shares_df.empty:
                shares_df = pd.concat([base_shares, shares_df], ignore_index=True)
            else:
                shares_df = base_shares
        if not shares_df.empty:
            shares_df = shares_df.drop_duplicates(subset=["date", "code"], keep="last")
            nav_pages = 20 if need_nav_backfill else 2
            nav_rows: list[dict[str, Any]] = []
            with ThreadPoolExecutor(max_workers=8) as ex:
                for chunk in ex.map(lambda c: _fetch_etf_nav_history(c, max_pages=nav_pages), sorted(_ETF_CODES)):
                    nav_rows.extend(chunk)
            nav_df = pd.DataFrame(nav_rows).drop_duplicates(subset=["date", "code"], keep="last") if nav_rows else pd.DataFrame()
            if not nav_df.empty:
                merged = pd.merge(shares_df, nav_df, on=["date", "code"], how="left")
                if not existing.empty and "nav" in existing.columns:
                    old_nav = existing[["date", "code", "nav", "nav_change_pct"]].dropna(subset=["nav"])
                    merged = pd.merge(merged, old_nav, on=["date", "code"], how="left", suffixes=("", "_old"))
                    merged["nav"] = merged["nav"].fillna(merged.get("nav_old"))
                    merged["nav_change_pct"] = merged["nav_change_pct"].fillna(merged.get("nav_change_pct_old"))
                    merged = merged.drop(columns=[c for c in ("nav_old", "nav_change_pct_old") if c in merged.columns])
            else:
                merged = shares_df.copy()
                merged["nav"] = pd.NA
                merged["nav_change_pct"] = 0.0

            merged = merged.sort_values(["code", "date"]).reset_index(drop=True)
            merged["scale"] = pd.to_numeric(merged["shares"], errors="coerce") * pd.to_numeric(merged["nav"], errors="coerce")
            tmp = DAILY_SCALE_CACHE + ".tmp"
            merged.to_parquet(tmp)
            os.replace(tmp, DAILY_SCALE_CACHE)
            return merged

    return existing


def _fetch_live_quotes() -> dict[str, dict[str, Any]]:
    secids = ",".join(item["secid"] for item in NATIONAL_TEAM_ETFS)
    url = (
        "https://push2.eastmoney.com/api/qt/ulist.np/get"
        f"?fltt=2&invt=2&fields=f12,f14,f2,f3,f5,f6,f8,f20,f21,f38,f39&secids={secids}"
    )
    out: dict[str, dict[str, Any]] = {}
    try:
        data = json.loads(_http_get_text(url, headers={"Referer": "https://quote.eastmoney.com/"}, timeout=4.0))
        for item in (data.get("data") or {}).get("diff") or []:
            code = str(item.get("f12") or "").strip()
            if not code:
                continue
            out[code] = {
                "price": float(item["f2"]) if item.get("f2") not in (None, "-") else None,
                "change_pct": float(item["f3"]) if item.get("f3") not in (None, "-") else None,
                "amount_yi": round(float(item["f6"]) / 1e8, 2) if item.get("f6") not in (None, "-") else None,
                "turnover_pct": float(item["f8"]) if item.get("f8") not in (None, "-") else None,
                "live_shares": float(item["f39"]) if item.get("f39") not in (None, "-") else None,
                "live_scale": float(item["f21"]) if item.get("f21") not in (None, "-") else None,
            }
    except Exception:
        pass
    missing = [item for item in NATIONAL_TEAM_ETFS if item["code"] not in out]
    if not missing:
        return out
    sinas = [f"{item['exchange']}{item['code']}" for item in missing]
    try:
        try:
            from holdingStocks.market_http import fetch_qt_lines
        except ImportError:
            from market_http import fetch_qt_lines
        content = fetch_qt_lines(",".join(sinas), timeout=4.5)
        for line in content.split(";"):
            line = line.strip()
            if not line or "~" not in line:
                continue
            parts = line.split("~")
            code = str(parts[2] if len(parts) > 2 else "").strip()
            if not code or code in out:
                continue
            price = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
            chg = float(parts[32]) if len(parts) > 32 and parts[32] else None
            amt_wan = float(parts[37]) if len(parts) > 37 and parts[37] else 0.0
            if price > 0:
                out[code] = {
                    "price": price,
                    "change_pct": chg,
                    "amount_yi": round(amt_wan / 10000.0, 2) if amt_wan > 0 else None,
                    "turnover_pct": None,
                    "live_shares": None,
                    "live_scale": None,
                }
    except Exception:
        pass
    still_missing = [f"{item['exchange']}{item['code']}" for item in NATIONAL_TEAM_ETFS if item["code"] not in out]
    if still_missing:
        try:
            try:
                from holdingStocks.quote_feed import fetch_sina_batch
            except ImportError:
                from quote_feed import fetch_sina_batch
            sina_quotes = fetch_sina_batch(still_missing, timeout=5)
            for item in NATIONAL_TEAM_ETFS:
                code = item["code"]
                if code in out:
                    continue
                q = sina_quotes.get(f"{item['exchange']}{code}")
                price = float((q or {}).get("last") or (q or {}).get("price") or 0.0)
                if q and price > 0:
                    prev_close = float(q.get("prev_close") or 0.0)
                    raw_chg = q.get("day_chg_pct")
                    pct = round(float(raw_chg), 2) if raw_chg is not None else (
                        round((price / prev_close - 1.0) * 100.0, 2) if prev_close > 0 else None
                    )
                    amt = float(q.get("amount") or 0.0)
                    out[code] = {
                        "price": price,
                        "change_pct": pct,
                        "amount_yi": round(amt / 1e8, 2) if amt > 0 else None,
                        "turnover_pct": None,
                        "live_shares": None,
                        "live_scale": None,
                    }
        except Exception:
            pass
    return out


def get_national_team_etf_payload(force_refresh: bool = False) -> dict[str, Any]:
    """Build complete National-Team broad-based ETF dashboard payload."""
    global _CACHED_PAYLOAD, _CACHED_TS
    with _PAYLOAD_LOCK:
        now = time.monotonic()
        if not force_refresh and _CACHED_PAYLOAD is not None and (now - _CACHED_TS < _PAYLOAD_TTL_SEC):
            return _CACHED_PAYLOAD

        daily_df = _load_or_update_daily_scale(force_refresh=force_refresh)
        reports_map = _load_or_refresh_reports(force_refresh=force_refresh)
        live_map = _fetch_live_quotes()

        etf_entries: list[dict[str, Any]] = []
        latest_trade_date = ""

        for meta in NATIONAL_TEAM_ETFS:
            code = meta["code"]
            live = live_map.get(code, {})
            rep = reports_map.get(code, {})
            cyrjg_list = rep.get("cyrjg") or []
            gmbd_list = rep.get("gmbd") or []
            annual_list = rep.get("annual_reports") or []

            sub = daily_df[daily_df["code"] == code].sort_values("date").reset_index(drop=True) if not daily_df.empty else pd.DataFrame()
            daily_series: list[dict[str, Any]] = []
            prev_shares: float | None = None
            for _, r in sub.iterrows():
                dt = str(r["date"])[:10]
                shares = float(r["shares"]) if pd.notna(r.get("shares")) else None
                nav = float(r["nav"]) if pd.notna(r.get("nav")) else None
                scale = (shares * nav) if (shares is not None and nav is not None) else None
                sh_delta = (shares - prev_shares) if (shares is not None and prev_shares is not None) else None
                inflow_yi = (sh_delta * nav / 1e8) if (sh_delta is not None and nav is not None) else None
                if shares is not None:
                    prev_shares = shares
                if dt > latest_trade_date:
                    latest_trade_date = dt
                daily_series.append({
                    "date": dt,
                    "shares": shares,
                    "shares_yi": round(shares / 1e8, 2) if shares is not None else None,
                    "nav": round(nav, 4) if nav is not None else None,
                    "nav_change_pct": round(float(r["nav_change_pct"]), 2) if pd.notna(r.get("nav_change_pct")) else None,
                    "scale": round(scale, 2) if scale is not None else None,
                    "scale_yi": round(scale / 1e8, 2) if scale is not None else None,
                    "share_change_yi": round(sh_delta / 1e8, 2) if sh_delta is not None else None,
                    "net_inflow_yi": round(inflow_yi, 2) if inflow_yi is not None else None,
                })

            latest_row = daily_series[-1] if daily_series else {}
            latest_nav = latest_row.get("nav")
            latest_price = live.get("price") or latest_nav
            premium_pct = (
                round((latest_price - latest_nav) / latest_nav * 100.0, 2)
                if (latest_price and latest_nav and latest_nav > 0)
                else None
            )

            latest_shares_yi = latest_row.get("shares_yi")
            latest_scale_yi = latest_row.get("scale_yi")
            if latest_shares_yi is None and live.get("live_shares"):
                latest_shares_yi = round(live["live_shares"] / 1e8, 2)
            if latest_scale_yi is None and live.get("live_scale"):
                latest_scale_yi = round(live["live_scale"] / 1e8, 2)

            # 5D / 20D deltas
            def _window_delta(n_days: int) -> tuple[float | None, float | None]:
                if len(daily_series) <= n_days:
                    return None, None
                window = daily_series[-n_days:]
                sh_sum = sum(x["share_change_yi"] for x in window if x.get("share_change_yi") is not None)
                in_sum = sum(x["net_inflow_yi"] for x in window if x.get("net_inflow_yi") is not None)
                return round(sh_sum, 2), round(in_sum, 2)

            sh_5d, inflow_5d = _window_delta(5)
            sh_20d, inflow_20d = _window_delta(20)

            latest_cyrjg = cyrjg_list[0] if cyrjg_list else {}
            latest_ann = annual_list[0] if annual_list else {}
            prev_ann = annual_list[1] if len(annual_list) > 1 else {}

            hj_shares_yi = latest_ann.get("national_team_shares_yi") or 0.0
            hj_ratio_pct = latest_ann.get("national_team_ratio_pct") or 0.0
            prev_hj_shares_yi = prev_ann.get("national_team_shares_yi")
            prev_hj_ratio_pct = prev_ann.get("national_team_ratio_pct")
            hj_delta_yi = (
                round(hj_shares_yi - prev_hj_shares_yi, 2)
                if prev_hj_shares_yi is not None
                else None
            )
            inst_pct = latest_cyrjg.get("inst_ratio_pct")
            est_inst_scale_yi = (
                round(latest_scale_yi * inst_pct / 100.0, 2)
                if (latest_scale_yi is not None and inst_pct is not None)
                else 0.0
            )

            etf_entries.append({
                "code": code,
                "name": meta["name"],
                "index_name": meta["index_name"],
                "exchange": meta["exchange"].upper(),
                "price": round(latest_price, 3) if latest_price is not None else None,
                "change_pct": live.get("change_pct"),
                "nav": latest_nav,
                "premium_pct": premium_pct,
                "amount_yi": live.get("amount_yi"),
                "turnover_pct": live.get("turnover_pct"),
                "latest_date": latest_row.get("date") or latest_trade_date,
                "shares_yi": latest_shares_yi,
                "scale_yi": latest_scale_yi,
                "est_inst_scale_yi": est_inst_scale_yi,
                "daily_share_change_yi": latest_row.get("share_change_yi"),
                "daily_inflow_yi": latest_row.get("net_inflow_yi"),
                "share_change_5d_yi": sh_5d,
                "inflow_5d_yi": inflow_5d,
                "share_change_20d_yi": sh_20d,
                "inflow_20d_yi": inflow_20d,
                "inst_ratio_pct": inst_pct,
                "personal_ratio_pct": latest_cyrjg.get("personal_ratio_pct"),
                "internal_ratio_pct": latest_cyrjg.get("internal_ratio_pct"),
                "cyrjg_date": latest_cyrjg.get("date"),
                "cyrjg_history": cyrjg_list,
                "gmbd_history": gmbd_list,
                "huijin_shares_yi": hj_shares_yi,
                "huijin_ratio_pct": hj_ratio_pct,
                "huijin_delta_yi": hj_delta_yi,
                "prev_huijin_shares_yi": prev_hj_shares_yi,
                "prev_huijin_ratio_pct": prev_hj_ratio_pct,
                "annual_report_title": latest_ann.get("title"),
                "annual_report_date": latest_ann.get("publish_date"),
                "annual_report_year": latest_ann.get("report_year"),
                "prev_annual_report_year": prev_ann.get("report_year"),
                "top10_holders": latest_ann.get("holders") or [],
                "prev_top10_holders": prev_ann.get("holders") or [],
                "daily_series": daily_series,
            })

        etf_entries.sort(key=lambda x: x.get("scale_yi") or 0.0, reverse=True)

        total_scale_yi = round(sum(e.get("scale_yi") or 0.0 for e in etf_entries), 2)
        total_inst_scale_yi = round(sum(e.get("est_inst_scale_yi") or 0.0 for e in etf_entries), 2)
        total_daily_inflow_yi = round(sum(e.get("daily_inflow_yi") or 0.0 for e in etf_entries), 2)
        total_daily_sh_yi = round(sum(e.get("daily_share_change_yi") or 0.0 for e in etf_entries), 2)
        total_5d_inflow_yi = round(sum(e.get("inflow_5d_yi") or 0.0 for e in etf_entries), 2)
        total_20d_inflow_yi = round(sum(e.get("inflow_20d_yi") or 0.0 for e in etf_entries), 2)
        annual_huijin_shares_yi = round(sum(e.get("huijin_shares_yi") or 0.0 for e in etf_entries), 2)
        hj_etfs = [e for e in etf_entries if (e.get("huijin_ratio_pct") or 0.0) > 0]
        huijin_avg_ratio = (
            round(sum(e["huijin_ratio_pct"] for e in hj_etfs) / len(hj_etfs), 2)
            if hj_etfs
            else 0.0
        )

        # Group summary by broad index
        by_index_map: dict[str, dict[str, Any]] = {}
        for e in etf_entries:
            idx = e["index_name"]
            bucket = by_index_map.setdefault(
                idx,
                {
                    "index_name": idx,
                    "etf_count": 0,
                    "scale_yi": 0.0,
                    "est_inst_scale_yi": 0.0,
                    "daily_inflow_yi": 0.0,
                    "inflow_5d_yi": 0.0,
                    "inflow_20d_yi": 0.0,
                },
            )
            bucket["etf_count"] += 1
            bucket["scale_yi"] = round(bucket["scale_yi"] + (e.get("scale_yi") or 0.0), 2)
            bucket["est_inst_scale_yi"] = round(bucket["est_inst_scale_yi"] + (e.get("est_inst_scale_yi") or 0.0), 2)
            bucket["daily_inflow_yi"] = round(bucket["daily_inflow_yi"] + (e.get("daily_inflow_yi") or 0.0), 2)
            bucket["inflow_5d_yi"] = round(bucket["inflow_5d_yi"] + (e.get("inflow_5d_yi") or 0.0), 2)
            bucket["inflow_20d_yi"] = round(bucket["inflow_20d_yi"] + (e.get("inflow_20d_yi") or 0.0), 2)

        by_index = sorted(by_index_map.values(), key=lambda x: x["scale_yi"], reverse=True)

        payload = {
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "latest_trade_date": latest_trade_date,
            "summary": {
                "etf_count": len(etf_entries),
                "total_scale_yi": total_scale_yi,
                "total_inst_scale_yi": total_inst_scale_yi,
                "total_daily_inflow_yi": total_daily_inflow_yi,
                "total_daily_share_change_yi": total_daily_sh_yi,
                "total_5d_inflow_yi": total_5d_inflow_yi,
                "total_20d_inflow_yi": total_20d_inflow_yi,
                "annual_huijin_shares_yi": annual_huijin_shares_yi,
                "huijin_avg_ratio_pct": huijin_avg_ratio,
                "huijin_etf_count": len(hj_etfs),
            },
            "by_index": by_index,
            "etfs": etf_entries,
            "sources": [
                {"name": "上交所 ETF 份额日频披露", "channel": "query.sse.com.cn"},
                {"name": "深交所 ETF 份额日频披露", "channel": "szse.cn"},
                {"name": "东方财富/天天基金定期报告 & 持有人结构", "channel": "fundf10.eastmoney.com / np-cnotice-fund"},
                {"name": "东方财富盘口实时行情", "channel": "push2.eastmoney.com"},
            ],
        }
        _CACHED_PAYLOAD = payload
        _CACHED_TS = now
        return payload
