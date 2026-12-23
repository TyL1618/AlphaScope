"""台股交易成本模型。

- 手續費：成交金額 × 0.1425% × 折扣（例如 2.8 折填 0.28），整股最低 20 元、零股最低 1 元（依券商而異，可調）。
- 證交稅：只有賣出時收。股票 0.3%、ETF 0.1%（債券 ETF 目前免徵，這裡一律以 0.1% 保守估）。
- 滑價：實際成交價比你看到的價格差一點點（買貴一點、賣便宜一點），預設 0.05%。
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import math


@dataclass
class CostModel:
    fee_rate: float = 0.001425
    discount: float = 1.0
    min_fee: float = 20.0
    odd_min_fee: float = 1.0
    tax_stock: float = 0.003
    tax_etf: float = 0.001
    slippage: float = 0.0005

    @classmethod
    def from_settings(cls, s: dict) -> "CostModel":
        cm = cls()
        try:
            cm.discount = min(1.0, max(0.05, float(s.get("fee_discount", 1.0))))
            cm.min_fee = max(0.0, float(s.get("min_fee", 20)))
            cm.odd_min_fee = max(0.0, float(s.get("odd_min_fee", 1)))
            cm.slippage = min(0.02, max(0.0, float(s.get("slippage", 0.0005))))
        except (TypeError, ValueError):
            pass
        return cm

    def to_dict(self) -> dict:
        return asdict(self)

    def fee(self, amount: float, shares: int) -> float:
        if amount <= 0 or shares <= 0:
            return 0.0
        raw = amount * self.fee_rate * self.discount
        floor = self.min_fee if shares >= 1000 else self.odd_min_fee
        return float(math.floor(max(raw, floor)))      # 券商手續費無條件捨去到元

    def tax(self, amount: float, kind: str) -> float:
        rate = self.tax_etf if kind == "etf" else self.tax_stock
        return float(math.floor(amount * rate)) if amount > 0 else 0.0

    def buy_price(self, px: float) -> float:
        return px * (1 + self.slippage)

    def sell_price(self, px: float) -> float:
        return px * (1 - self.slippage)

    def max_shares(self, cash: float, px: float) -> int:
        """這筆現金最多能買幾股（含手續費與滑價）。"""
        if px <= 0 or cash <= 0:
            return 0
        bp = self.buy_price(px)
        n = int(cash / (bp * (1 + self.fee_rate * self.discount)))
        while n > 0 and n * bp + self.fee(n * bp, n) > cash:
            n -= 1
        return max(0, n)

    def position(self, budget: float, price: float, exit_price: float | None = None, kind: str = "stock") -> dict:
        """這筆預算能買幾股、花多少；如果跌到 exit_price 賣掉，約賠多少（含手續費、稅、滑價）。"""
        shares = self.max_shares(budget, price)
        amount = shares * self.buy_price(price)
        cost = amount + self.fee(amount, shares)
        loss = None
        if shares and exit_price and exit_price < price:
            back = shares * self.sell_price(exit_price)
            loss = cost - (back - self.fee(back, shares) - self.tax(back, kind))
        return {"shares": shares, "cost": cost, "loss": loss}

    def round_trip_rate(self, kind: str) -> float:
        """一買一賣大約吃掉幾 %（不含最低手續費），給快速回測與說明用。"""
        tax = self.tax_etf if kind == "etf" else self.tax_stock
        return 2 * self.fee_rate * self.discount + tax + 2 * self.slippage
