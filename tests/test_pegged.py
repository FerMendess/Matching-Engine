from decimal import Decimal

import pytest

from matching_engine import MatchingEngine, Order, OrderType, PegReference, Side, Trade


def test_peg_bid_prompt_example() -> None:
    engine = MatchingEngine()
    buy_10, _ = engine.submit_limit(Side.BUY, "10", 200)
    buy_999, _ = engine.submit_limit(Side.BUY, "9.99", 100)
    engine.submit_limit(Side.SELL, "10.5", 100)

    peg_order, trades = engine.submit_peg(PegReference.BID, Side.BUY, 150)
    assert trades == []
    assert peg_order.price == Decimal("10")
    assert [(o.order_id, o.qty, o.price) for o in engine.book.bid_orders()] == [
        (buy_10.order_id, 200, Decimal("10")),
        (peg_order.order_id, 150, Decimal("10")),
        (buy_999.order_id, 100, Decimal("9.99")),
    ]

    buy_101, trades_2 = engine.submit_limit(Side.BUY, "10.1", 300)
    assert trades_2 == []
    assert peg_order.price == Decimal("10.1")
    assert [(o.order_id, o.qty, o.price) for o in engine.book.bid_orders()] == [
        (buy_101.order_id, 300, Decimal("10.1")),
        (peg_order.order_id, 150, Decimal("10.1")),
        (buy_10.order_id, 200, Decimal("10")),
        (buy_999.order_id, 100, Decimal("9.99")),
    ]


def test_peg_offer_sell_tracks_improvements_and_cancellations() -> None:
    engine = MatchingEngine()
    sell_105, _ = engine.submit_limit(Side.SELL, "10.5", 100)
    sell_110, _ = engine.submit_limit(Side.SELL, "11", 200)

    peg_sell, trades = engine.submit_peg(PegReference.OFFER, Side.SELL, 150)
    assert trades == []
    assert peg_sell.price == Decimal("10.5")
    assert [o.order_id for o in engine.book.offer_orders()] == [
        sell_105.order_id,
        peg_sell.order_id,
        sell_110.order_id,
    ]

    # Better offer arrives -> peg moves down behind the new best offer.
    sell_102, _ = engine.submit_limit(Side.SELL, "10.2", 80)
    assert peg_sell.price == Decimal("10.2")
    assert [o.order_id for o in engine.book.offer_orders()] == [
        sell_102.order_id,
        peg_sell.order_id,
        sell_105.order_id,
        sell_110.order_id,
    ]

    # Cancel best offer -> peg steps back up to 10.5 (no circular self-reference).
    engine.cancel_order(sell_102.order_id)
    assert peg_sell.price == Decimal("10.5")
    assert [o.order_id for o in engine.book.offer_orders()] == [
        sell_105.order_id,
        peg_sell.order_id,
        sell_110.order_id,
    ]


def test_peg_auto_cancels_when_all_references_disappear() -> None:
    engine = MatchingEngine()
    buy_10, _ = engine.submit_limit(Side.BUY, "10", 100)
    peg_buy, _ = engine.submit_peg(PegReference.BID, Side.BUY, 150)

    # Remove the only non-pegged bid: peg has no reference left and is cancelled.
    engine.cancel_order(buy_10.order_id)
    assert engine.book.get_order(peg_buy.order_id) is None
    assert engine.book.bid_orders() == []

    # Same behavior when the last reference order is consumed by a trade.
    engine.submit_limit(Side.BUY, "10.5", 100)
    peg_buy_2, _ = engine.submit_peg(PegReference.BID, Side.BUY, 150)
    trades = engine.submit_market(Side.SELL, 100)
    assert trades == [Trade(price=Decimal("10.5"), qty=100)]
    assert engine.book.get_order(peg_buy_2.order_id) is None
    assert engine.book.bid_orders() == []


def test_peg_offer_buy_crosses_spread_and_reprices_to_next_offer() -> None:
    engine = MatchingEngine()
    engine.submit_limit(Side.SELL, "10.5", 100)
    engine.submit_limit(Side.SELL, "11", 200)

    peg_buy, trades = engine.submit_peg(PegReference.OFFER, Side.BUY, 150)
    assert trades == [
        Trade(price=Decimal("10.5"), qty=100),
        Trade(price=Decimal("11"), qty=50),
    ]
    assert peg_buy.qty == 0
    assert engine.book.get_order(peg_buy.order_id) is None
    assert engine.book.offer_orders()[0].qty == 150


def test_peg_validation_and_amend_rules() -> None:
    engine = MatchingEngine()

    with pytest.raises(ValueError, match="quantity"):
        engine.submit_peg(PegReference.BID, Side.BUY, 0)

    with pytest.raises(ValueError, match="No reference bid price"):
        engine.submit_peg(PegReference.BID, Side.BUY, 100)

    with pytest.raises(ValueError, match="No reference offer price"):
        engine.submit_peg(PegReference.OFFER, Side.SELL, 100)

    buy_10, _ = engine.submit_limit(Side.BUY, "10", 100)
    peg_buy, _ = engine.submit_peg(PegReference.BID, Side.BUY, 150)

    with pytest.raises(ValueError, match="Cannot amend price of a pegged order"):
        engine.amend_order(peg_buy.order_id, new_price="10.5")

    amended, trades = engine.amend_order(peg_buy.order_id, new_qty=80)
    assert trades == []
    assert amended.qty == 80
    assert [o.order_id for o in engine.book.bid_orders()] == [buy_10.order_id, peg_buy.order_id]


def test_pegged_order_model_validations() -> None:
    with pytest.raises(ValueError, match="peg reference"):
        Order(1, Side.BUY, OrderType.PEG, 10, Decimal("10"), 1, peg_reference=None)

    with pytest.raises(ValueError, match="Pegged order price"):
        Order(1, Side.BUY, OrderType.PEG, 10, Decimal("0"), 1, peg_reference=PegReference.BID)

    with pytest.raises(ValueError, match="Only pegged orders"):
        Order(1, Side.BUY, OrderType.LIMIT, 10, Decimal("10"), 1, peg_reference=PegReference.BID)

    with pytest.raises(ValueError, match="Only pegged orders"):
        Order(1, Side.BUY, OrderType.MARKET, 10, None, 1, peg_reference=PegReference.BID)
