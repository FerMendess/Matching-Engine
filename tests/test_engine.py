from decimal import Decimal

import pytest

from matching_engine import MatchingEngine, Side, Trade


def test_prompt_example_sequence() -> None:
    engine = MatchingEngine()

    _, trades_1 = engine.submit_limit(Side.BUY, "10", 100)
    _, trades_2 = engine.submit_limit(Side.SELL, "20", 100)
    _, trades_3 = engine.submit_limit(Side.SELL, "20", 200)
    assert trades_1 == []
    assert trades_2 == []
    assert trades_3 == []

    trades_4 = engine.submit_market(Side.BUY, 150)
    assert trades_4 == [Trade(price=Decimal("20"), qty=150)]
    assert [t.format() for t in trades_4] == ["Trade, price: 20, qty: 150"]

    trades_5 = engine.submit_market(Side.BUY, 200)
    assert trades_5 == [Trade(price=Decimal("20"), qty=150)]
    assert [t.format() for t in trades_5] == ["Trade, price: 20, qty: 150"]

    trades_6 = engine.submit_market(Side.SELL, 200)
    assert trades_6 == [Trade(price=Decimal("10"), qty=100)]
    assert [t.format() for t in trades_6] == ["Trade, price: 10, qty: 100"]

    assert engine.book.bid_orders() == []
    assert engine.book.offer_orders() == []


def test_fifo_priority_at_same_price_level() -> None:
    engine = MatchingEngine()

    first, _ = engine.submit_limit(Side.SELL, "20", 100)
    second, _ = engine.submit_limit(Side.SELL, "20", 200)

    trades = engine.submit_market(Side.BUY, 150)
    assert trades == [Trade(price=Decimal("20"), qty=150)]

    # First order must be completely filled and removed; second order has 150 left.
    assert engine.book.get_order(first.order_id) is None
    remaining_second = engine.book.get_order(second.order_id)
    assert remaining_second is not None
    assert remaining_second.qty == 150


def test_market_order_sweeps_multiple_price_levels() -> None:
    engine = MatchingEngine()

    engine.submit_limit(Side.SELL, "10.5", 100)
    engine.submit_limit(Side.SELL, "11", 200)

    trades = engine.submit_market(Side.BUY, 250)
    assert trades == [
        Trade(price=Decimal("10.5"), qty=100),
        Trade(price=Decimal("11"), qty=150),
    ]
    assert len(engine.book.offer_orders()) == 1
    assert engine.book.offer_orders()[0].qty == 50


def test_market_order_on_empty_book_produces_no_trades() -> None:
    engine = MatchingEngine()
    assert engine.submit_market(Side.BUY, 100) == []
    assert engine.submit_market(Side.SELL, 100) == []


def test_crossing_limit_buy_executes_and_rests_remainder() -> None:
    engine = MatchingEngine()
    engine.submit_limit(Side.SELL, "10", 100)
    engine.submit_limit(Side.SELL, "10.5", 100)

    order, trades = engine.submit_limit(Side.BUY, "10.2", 150)

    assert trades == [Trade(price=Decimal("10"), qty=100)]
    assert order.qty == 50
    assert engine.book.best_bid_price() == Decimal("10.2")
    assert engine.book.best_offer_price() == Decimal("10.5")
    assert engine.book.get_order(order.order_id) is order


def test_crossing_limit_sell_fully_filled_does_not_rest_in_book() -> None:
    engine = MatchingEngine()
    engine.submit_limit(Side.BUY, "10.5", 100)
    engine.submit_limit(Side.BUY, "10", 100)

    order, trades = engine.submit_limit(Side.SELL, "10", 150)

    assert trades == [
        Trade(price=Decimal("10.5"), qty=100),
        Trade(price=Decimal("10"), qty=50),
    ]
    assert order.qty == 0
    assert engine.book.get_order(order.order_id) is None
    assert engine.book.best_bid_price() == Decimal("10")
    assert engine.book.bid_orders()[0].qty == 50


def test_engine_rejects_invalid_inputs_without_advancing_ids() -> None:
    engine = MatchingEngine()

    with pytest.raises(ValueError, match="quantity"):
        engine.submit_limit(Side.BUY, "10", 0)

    with pytest.raises(ValueError, match="price"):
        engine.submit_limit(Side.BUY, "-5", 10)

    with pytest.raises(ValueError, match="Invalid price"):
        engine.submit_limit(Side.BUY, "not-a-price", 10)

    with pytest.raises(ValueError, match="quantity"):
        engine.submit_market(Side.BUY, -1)

    order, _ = engine.submit_limit(Side.BUY, Decimal("10"), 50)
    assert order.order_id == 1


def test_engine_format_book_delegates_to_book() -> None:
    engine = MatchingEngine()
    engine.submit_limit(Side.BUY, "10", 200)
    engine.submit_limit(Side.SELL, "10.5", 100)

    output = engine.format_book()
    assert "200 @ 10" in output
    assert "100 @ 10.5" in output
