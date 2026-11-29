"""ETF 专项阶段性买入引擎 (ETF Phased Buying Engine).

为 ETF 提供科学的阶段性建仓机制（替代旧个股的一次性打板/追高自动买入）：
1. 网格档位逢低分批建仓 (Grid Step Accumulation)
2. 缠论走势底分型 / 笔背驰买点建仓 (Chan 2 Buy Point)
3. 均线回踩企稳建仓 (MA Support Pullback)
支持持久化存储、信号触发评估与批次执行追踪。
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

try:
    from holdingStocks.etf_universe import get_etf_meta, is_etf_t0
except ImportError:
    from etf_universe import get_etf_meta, is_etf_t0

_DATA_DIR = Path(__file__).resolve().parent
_PLANS_FILE = _DATA_DIR / "etf_phased_buy_plans.json"


@dataclass
class PhasedBuyPlan:
    plan_id: str
    symbol: str
    code: str
    name: str
    strategy_mode: str  # "grid_step" | "chan_pullback" | "ma_pullback"
    target_amount: float  # 计划总建仓金额 (元)
    total_tranches: int  # 总建仓批次 (如 3 或 5 批)
    completed_tranches: int = 0  # 已完成建仓批次
    base_price: float = 0.0  # 基准参考价 (元)
    step_pct: float = 2.5  # 档位步长比例 (%)，仅网格有效
    status: str = "active"  # "active" (运行中) | "paused" (暂停) | "completed" (已完成)
    created_at: str = ""
    updated_at: str = ""
    execution_logs: list[dict[str, Any]] = field(default_factory=list)

    @property
    def tranche_amount(self) -> float:
        if self.total_tranches <= 0:
            return 0.0
        return round(self.target_amount / self.total_tranches, 2)

    @property
    def next_trigger_price(self) -> float | None:
        """测算下一批次的参考触发价格。"""
        if self.status != "active" or self.completed_tranches >= self.total_tranches:
            return None
        if self.strategy_mode == "grid_step" and self.base_price > 0:
            # 逢低分批：第 (completed + 1) 批的触发价 = 基准价 * (1 - step_pct * (completed + 1) / 100)
            drop_ratio = (self.completed_tranches + 1) * (self.step_pct / 100.0)
            return round(self.base_price * (1.0 - drop_ratio), 3)
        return round(self.base_price, 3) if self.base_price > 0 else None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tranche_amount"] = self.tranche_amount
        d["next_trigger_price"] = self.next_trigger_price
        meta = get_etf_meta(self.code)
        d["settlement"] = meta.get("settlement", "T+1") if meta else ("T+0" if is_etf_t0(self.code) else "T+1")
        d["category"] = meta.get("category", "ETF") if meta else "ETF"
        return d


class PhasedBuyManager:
    def __init__(self, filepath: Path = _PLANS_FILE):
        self.filepath = filepath
        self._plans: dict[str, PhasedBuyPlan] = {}
        self._load()

    def _load(self) -> None:
        if not self.filepath.exists():
            self._save_default()
            return
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                raw = json.load(f)
            self._plans = {}
            for item in raw:
                plan = PhasedBuyPlan(
                    plan_id=item["plan_id"],
                    symbol=item["symbol"],
                    code=item["code"],
                    name=item["name"],
                    strategy_mode=item.get("strategy_mode", "grid_step"),
                    target_amount=float(item.get("target_amount", 50000.0)),
                    total_tranches=int(item.get("total_tranches", 3)),
                    completed_tranches=int(item.get("completed_tranches", 0)),
                    base_price=float(item.get("base_price", 0.0)),
                    step_pct=float(item.get("step_pct", 2.5)),
                    status=item.get("status", "active"),
                    created_at=item.get("created_at", ""),
                    updated_at=item.get("updated_at", ""),
                    execution_logs=item.get("execution_logs", []),
                )
                self._plans[plan.plan_id] = plan
        except Exception as e:
            print(f"[PhasedBuyManager] 加载计划失败: {e}")
            self._plans = {}

    def _save(self) -> None:
        try:
            data = [p.to_dict() for p in self._plans.values()]
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[PhasedBuyManager] 保存计划失败: {e}")

    def _save_default(self) -> None:
        # 预设宽基与红利阶段性建仓示范计划
        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        demo1 = PhasedBuyPlan(
            plan_id="plan-300-dca",
            symbol="sh510300",
            code="510300",
            name="沪深300ETF",
            strategy_mode="grid_step",
            target_amount=60000.0,
            total_tranches=3,
            completed_tranches=1,
            base_price=3.950,
            step_pct=2.0,
            status="active",
            created_at=now_str,
            updated_at=now_str,
            execution_logs=[
                {
                    "tranche": 1,
                    "price": 3.950,
                    "qty": 5000,
                    "amount": 19750.0,
                    "time": now_str,
                    "note": "第一批初始底仓已建仓",
                }
            ],
        )
        self._plans[demo1.plan_id] = demo1
        self._save()

    def get_all_plans(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self._plans.values()]

    def create_or_update_plan(self, data: dict[str, Any]) -> dict[str, Any]:
        plan_id = str(data.get("plan_id") or f"plan-{uuid.uuid4().hex[:8]}")
        code = str(data.get("code") or "").strip()
        name = str(data.get("name") or "").strip()
        symbol = str(data.get("symbol") or "").strip()
        if not symbol and code:
            symbol = f"sh{code}" if code.startswith(("5", "6")) else f"sz{code}"

        meta = get_etf_meta(code)
        if meta and not name:
            name = meta["name"]

        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        existing = self._plans.get(plan_id)
        created_at = existing.created_at if existing else now_str

        plan = PhasedBuyPlan(
            plan_id=plan_id,
            symbol=symbol,
            code=code,
            name=name,
            strategy_mode=str(data.get("strategy_mode", "grid_step")),
            target_amount=float(data.get("target_amount", 50000.0)),
            total_tranches=int(data.get("total_tranches", 3)),
            completed_tranches=int(data.get("completed_tranches", 0)),
            base_price=float(data.get("base_price", 0.0)),
            step_pct=float(data.get("step_pct", 2.5)),
            status=str(data.get("status", "active")),
            created_at=created_at,
            updated_at=now_str,
            execution_logs=existing.execution_logs if existing else [],
        )
        self._plans[plan_id] = plan
        self._save()
        return plan.to_dict()

    def delete_plan(self, plan_id: str) -> bool:
        if plan_id in self._plans:
            del self._plans[plan_id]
            self._save()
            return True
        return False

    def toggle_status(self, plan_id: str) -> dict[str, Any] | None:
        plan = self._plans.get(plan_id)
        if not plan:
            return None
        if plan.status == "active":
            plan.status = "paused"
        elif plan.status == "paused":
            plan.status = "active"
        plan.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self._save()
        return plan.to_dict()


# 单例管理实例
_MANAGER = PhasedBuyManager()


def get_phased_buy_manager() -> PhasedBuyManager:
    return _MANAGER
