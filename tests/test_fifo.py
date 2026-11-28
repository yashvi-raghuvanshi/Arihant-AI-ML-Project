"""FIFO cost basis, hand-worked."""
from datetime import date

import pytest

from app.parsers.fifo import FifoBook


def test_partial_sell_spans_lots():
    b = FifoBook()
    b.add(date(2023, 1, 1), 10, 15020.0)   # 1502 per share
    b.add(date(2023, 3, 1), 10, 16020.0)   # 1602 per share
    assert b.sell(15) == pytest.approx(15020.0 + 8010.0)
    assert b.quantity == pytest.approx(5)
    assert b.cost == pytest.approx(8010.0)


def test_bonus_lot_is_zero_cost():
    b = FifoBook()
    b.add(date(2023, 1, 1), 10, 1000.0)
    b.add(date(2023, 2, 1), 10, 0.0)       # bonus
    assert b.quantity == 20 and b.cost == pytest.approx(1000.0)
    assert b.sell(10) == pytest.approx(1000.0)  # oldest (paid) lot goes first
    assert b.cost == pytest.approx(0.0)


def test_oversell_raises():
    b = FifoBook()
    b.add(date(2023, 1, 1), 10, 1000.0)
    with pytest.raises(ValueError):
        b.sell(10.5)


def test_sell_everything_empties_book():
    b = FifoBook()
    b.add(date(2023, 1, 1), 3, 300.0)
    b.sell(3)
    assert b.quantity == 0 and b.cost == 0 and len(b.lots) == 0
