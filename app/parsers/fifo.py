"""FIFO cost basis for one asset. Pure, no I/O."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import date

EPS = 1e-9


@dataclass
class Lot:
    acquired: date
    quantity: float
    cost: float  # total remaining cost of this lot (charges included)


class FifoBook:
    def __init__(self) -> None:
        self.lots: deque[Lot] = deque()

    @property
    def quantity(self) -> float:
        return sum(lot.quantity for lot in self.lots)

    @property
    def cost(self) -> float:
        return sum(lot.cost for lot in self.lots)

    def add(self, acquired: date, quantity: float, total_cost: float) -> None:
        """BUY: total_cost = qty*price + charges. BONUS/SPLIT: total_cost = 0."""
        self.lots.append(Lot(acquired, quantity, total_cost))

    def sell(self, quantity: float) -> float:
        """Consume oldest lots first. Returns the cost basis removed.
        Raises ValueError if more than held."""
        if quantity > self.quantity + EPS:
            raise ValueError("oversell")
        remaining = quantity
        consumed_cost = 0.0
        while remaining > EPS and self.lots:
            lot = self.lots[0]
            take = min(lot.quantity, remaining)
            portion = lot.cost * (take / lot.quantity)
            consumed_cost += portion
            lot.quantity -= take
            lot.cost -= portion
            remaining -= take
            if lot.quantity <= EPS:
                self.lots.popleft()
        return consumed_cost
