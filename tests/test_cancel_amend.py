from decimal import Decimal

import pytest

from matching_engine import MatchingEngine, Order, OrderType, Side, Trade


def test_order_format_created() -> None:
    engine = MatchingEngine()
    order, _ = engine.submit_limit(Side.BUY, "10", 100)
    assert order.format_created() == "Order created: buy 100 @ 10 1"

    market_order = Order(2, Side.BUY, OrderType.MARKET, 50, None, 2)
    with pytest.raises(ValueError, match="without a price"):
        market_order.format_created()


def test_cancel_order_removes_from_book_and_returns_none_if_missing() -> None:
    engine = MatchingEngine()
    first, _ = engine.submit_limit(Side.BUY, "10", 100)
    second, _ = engine.submit_limit(Side.BUY, "10", 200)
    third, _ = engine.submit_limit(Side.BUY, "10", 300)

    cancelled = engine.cancel_order(second.order_id)
    assert cancelled is second
    assert engine.book.get_order(second.order_id) is None
    assert [o.order_id for o in engine.book.bid_orders()] == [first.order_id, third.order_id]

    assert engine.cancel_order(second.order_id) is None
    assert engine.cancel_order(999) is None


def test_cancel_filled_order_returns_none() -> None:
    engine = MatchingEngine()
    order, _ = engine.submit_limit(Side.SELL, "20", 100)
    engine.submit_market(Side.BUY, 100)

    assert engine.cancel_order(order.order_id) is None


def test_amend_price_prompt_example_loses_priority() -> None:
    engine = MatchingEngine()
    first_buy, _ = engine.submit_limit(Side.BUY, "10", 200)
    second_buy, _ = engine.submit_limit(Side.BUY, "9.99", 100)
    engine.submit_limit(Side.SELL, "10.5", 100)

    amended, trades = engine.amend_order(first_buy.order_id, new_price="9.98")
    assert trades == []
    assert amended.price == Decimal("9.98")
    assert amended.qty == 200
    assert [o.order_id for o in engine.book.bid_orders()] == [
        second_buy.order_id,
        first_buy.order_id,
    ]
    assert engine.book.best_bid_price() == Decimal("9.99")


def test_amend_price_to_existing_level_moves_to_back_of_fifo() -> None:
    engine = MatchingEngine()
    first, _ = engine.submit_limit(Side.BUY, "10", 200)
    second, _ = engine.submit_limit(Side.BUY, "9.99", 100)

    engine.amend_order(first.order_id, new_price="9.99")
    assert [o.order_id for o in engine.book.bid_orders()] == [second.order_id, first.order_id]


def test_amend_qty_reduction_preserves_fifo_priority() -> None:
    engine = MatchingEngine()
    first, _ = engine.submit_limit(Side.BUY, "10", 200)
    second, _ = engine.submit_limit(Side.BUY, "10", 150)

    amended, trades = engine.amend_order(first.order_id, new_qty=100)
    assert trades == []
    assert amended.qty == 100
    assert [o.order_id for o in engine.book.bid_orders()] == [first.order_id, second.order_id]


def test_amend_qty_increase_loses_fifo_priority() -> None:
    engine = MatchingEngine()
    first, _ = engine.submit_limit(Side.BUY, "10", 200)
    second, _ = engine.submit_limit(Side.BUY, "10", 150)

    amended, trades = engine.amend_order(first.order_id, new_qty=250)
    assert trades == []
    assert amended.qty == 250
    assert [o.order_id for o in engine.book.bid_orders()] == [second.order_id, first.order_id]


def test_amend_price_and_qty_crossing_spread_executes_and_rests_remainder() -> None:
    engine = MatchingEngine()
    buy_order, _ = engine.submit_limit(Side.BUY, "10", 100)
    engine.submit_limit(Side.SELL, "10.5", 100)

    amended, trades = engine.amend_order(buy_order.order_id, new_price="10.5", new_qty=160)
    assert trades == [Trade(price=Decimal("10.5"), qty=100)]
    assert amended.qty == 60
    assert amended.price == Decimal("10.5")
    assert engine.book.best_bid_price() == Decimal("10.5")
    assert engine.book.best_offer_price() is None


def test_amend_crossing_spread_fully_filled_removes_order_from_book() -> None:
    engine = MatchingEngine()
    sell_order, _ = engine.submit_limit(Side.SELL, "11", 100)
    engine.submit_limit(Side.BUY, "10", 150)

    amended, trades = engine.amend_order(sell_order.order_id, new_price="10")
    assert trades == [Trade(price=Decimal("10"), qty=100)]
    assert amended.qty == 0
    assert engine.book.get_order(sell_order.order_id) is None
    assert engine.book.bid_orders()[0].qty == 50


def test_amend_validation_errors_leave_existing_order_intact() -> None:
    engine = MatchingEngine()
    order, _ = engine.submit_limit(Side.BUY, "10", 100)

    with pytest.raises(ValueError, match="At least one"):
        engine.amend_order(order.order_id)

    with pytest.raises(KeyError, match="not found"):
        engine.amend_order(999, new_qty=50)

    with pytest.raises(ValueError, match="price"):
        engine.amend_order(order.order_id, new_price="0")

    with pytest.raises(ValueError, match="quantity"):
        engine.amend_order(order.order_id, new_qty=0)

    # Order must remain untouched after failed validations.
    stored = engine.book.get_order(order.order_id)
    assert stored is order
    assert stored.price == Decimal("10")
    assert stored.qty == 100
