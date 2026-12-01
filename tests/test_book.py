from decimal import Decimal

import pytest

from matching_engine.book import OrderBook
from matching_engine.models import Order, OrderType, PegReference, Side, Trade, format_price


def test_enums_are_case_insensitive() -> None:
    assert Side("BUY") is Side.BUY
    assert Side("Sell") is Side.SELL
    assert OrderType("LIMIT") is OrderType.LIMIT
    assert OrderType("Market") is OrderType.MARKET
    assert PegReference("BID") is PegReference.BID
    assert PegReference("Offer") is PegReference.OFFER

    with pytest.raises(ValueError):
        Side("hold")
    with pytest.raises(ValueError):
        OrderType("stop")
    with pytest.raises(ValueError):
        PegReference("mid")


def test_format_price_strips_trailing_zeros_without_scientific_notation() -> None:
    assert format_price(Decimal("10")) == "10"
    assert format_price(Decimal("10.00")) == "10"
    assert format_price(Decimal("10.50")) == "10.5"
    assert format_price(Decimal("9.99")) == "9.99"
    assert format_price(Decimal("100.000")) == "100"


def test_order_and_trade_validations() -> None:
    with pytest.raises(ValueError, match="quantity"):
        Order(1, Side.BUY, OrderType.LIMIT, 0, Decimal("10"), 1)

    with pytest.raises(ValueError, match="price"):
        Order(1, Side.BUY, OrderType.LIMIT, 10, Decimal("0"), 1)

    with pytest.raises(ValueError, match="price"):
        Order(1, Side.BUY, OrderType.LIMIT, 10, None, 1)

    with pytest.raises(ValueError, match="Market order"):
        Order(1, Side.BUY, OrderType.MARKET, 10, Decimal("10"), 1)

    with pytest.raises(ValueError, match="price"):
        Trade(price=Decimal("0"), qty=10)

    with pytest.raises(ValueError, match="quantity"):
        Trade(price=Decimal("10"), qty=0)

    with pytest.raises(ValueError, match="finite"):
        Order(1, Side.BUY, OrderType.LIMIT, 10, Decimal("NaN"), 1)

    with pytest.raises(ValueError, match="finite"):
        Order(
            1, Side.BUY, OrderType.PEG, 10, Decimal("Infinity"), 1, peg_reference=PegReference.BID
        )

    with pytest.raises(ValueError, match="finite"):
        Trade(price=Decimal("NaN"), qty=10)


def test_book_price_time_priority_and_best_prices() -> None:
    book = OrderBook()
    assert book.best_bid_price() is None
    assert book.best_offer_price() is None

    bid_low = Order(1, Side.BUY, OrderType.LIMIT, 100, Decimal("9.99"), 1)
    bid_high_first = Order(2, Side.BUY, OrderType.LIMIT, 200, Decimal("10"), 2)
    bid_high_second = Order(3, Side.BUY, OrderType.LIMIT, 150, Decimal("10"), 3)
    offer_high = Order(4, Side.SELL, OrderType.LIMIT, 50, Decimal("11"), 4)
    offer_low = Order(5, Side.SELL, OrderType.LIMIT, 100, Decimal("10.5"), 5)

    for order in (bid_low, bid_high_first, bid_high_second, offer_high, offer_low):
        book.add_order(order)

    assert book.best_bid_price() == Decimal("10")
    assert book.best_offer_price() == Decimal("10.5")
    assert [o.order_id for o in book.bid_orders()] == [2, 3, 1]
    assert [o.order_id for o in book.offer_orders()] == [5, 4]


def test_book_rejects_duplicate_id_and_priceless_order() -> None:
    book = OrderBook()
    market_order = Order(1, Side.BUY, OrderType.MARKET, 10, None, 1)
    with pytest.raises(ValueError, match="without a price"):
        book.add_order(market_order)

    limit_order = Order(1, Side.BUY, OrderType.LIMIT, 10, Decimal("10"), 1)
    book.add_order(limit_order)
    with pytest.raises(ValueError, match="already exists"):
        book.add_order(limit_order)


def test_book_remove_order_cleans_empty_level() -> None:
    book = OrderBook()
    order = Order(1, Side.BUY, OrderType.LIMIT, 100, Decimal("10"), 1)
    book.add_order(order)

    assert book.get_order(1) is order
    removed = book.remove_order(1)
    assert removed is order
    assert book.get_order(1) is None
    assert book.best_bid_price() is None
    assert book.remove_order(999) is None


def test_format_book_renders_columns_and_unbalanced_sides() -> None:
    book = OrderBook()
    book.add_order(Order(1, Side.BUY, OrderType.LIMIT, 200, Decimal("10"), 1))
    book.add_order(Order(2, Side.BUY, OrderType.LIMIT, 100, Decimal("9.99"), 2))
    book.add_order(Order(3, Side.SELL, OrderType.LIMIT, 100, Decimal("10.5"), 3))

    rendered = book.format_book()
    lines = rendered.splitlines()

    assert len(lines) == 4
    assert "Ordens de Compra" in lines[0]
    assert "Ordens de Venda" in lines[0]
    assert "200 @ 10" in lines[2]
    assert "100 @ 10.5" in lines[2]
    assert "100 @ 9.99" in lines[3]
    assert lines[3].endswith("|")
