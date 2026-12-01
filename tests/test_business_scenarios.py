import io
from decimal import Decimal

from matching_engine import MatchingEngine, PegReference, Side, Trade
from matching_engine.cli import run_cli


def test_partial_fill_fifo_chain_with_priority_preserving_amend() -> None:
    engine = MatchingEngine()
    o1, _ = engine.submit_limit(Side.BUY, "10", 100)
    o2, _ = engine.submit_limit(Side.BUY, "10", 150)
    o3, _ = engine.submit_limit(Side.BUY, "10", 200)

    # Fills o1 (100) and partially fills o2 (20 -> 130 left).
    trades_1 = engine.submit_market(Side.SELL, 120)
    assert trades_1 == [Trade(price=Decimal("10"), qty=120)]
    assert engine.book.get_order(o1.order_id) is None
    assert o2.qty == 130

    # Reduce o2 from 130 to 80 at same price -> keeps FIFO priority ahead of o3.
    engine.amend_order(o2.order_id, new_qty=80)
    assert [o.order_id for o in engine.book.bid_orders()] == [o2.order_id, o3.order_id]

    # Next market sell of 100 finishes o2 (80) and takes 20 from o3 (180 left).
    trades_2 = engine.submit_market(Side.SELL, 100)
    assert trades_2 == [Trade(price=Decimal("10"), qty=100)]
    assert engine.book.get_order(o2.order_id) is None
    assert o3.qty == 180


def test_multi_level_sweep_preserves_exact_decimal_tick_prices() -> None:
    engine = MatchingEngine()
    for price, qty in [("9.99", 50), ("10.00", 60), ("10.01", 70), ("10.05", 80), ("10.5", 90)]:
        engine.submit_limit(Side.SELL, price, qty)

    trades = engine.submit_market(Side.BUY, 200)
    assert trades == [
        Trade(price=Decimal("9.99"), qty=50),
        Trade(price=Decimal("10.00"), qty=60),
        Trade(price=Decimal("10.01"), qty=70),
        Trade(price=Decimal("10.05"), qty=20),
    ]
    assert engine.book.best_offer_price() == Decimal("10.05")
    assert engine.book.offer_orders()[0].qty == 60


def test_crossing_limit_sweeps_multiple_levels_and_rests_remainder_both_sides() -> None:
    # Aggressive BUY sweeping two offer levels and resting below the third.
    buy_engine = MatchingEngine()
    buy_engine.submit_limit(Side.SELL, "10", 50)
    buy_engine.submit_limit(Side.SELL, "10.25", 75)
    buy_engine.submit_limit(Side.SELL, "10.50", 100)

    buy_order, buy_trades = buy_engine.submit_limit(Side.BUY, "10.30", 200)
    assert buy_trades == [
        Trade(price=Decimal("10"), qty=50),
        Trade(price=Decimal("10.25"), qty=75),
    ]
    assert buy_order.qty == 75
    assert buy_engine.book.best_bid_price() == Decimal("10.30")
    assert buy_engine.book.best_offer_price() == Decimal("10.50")

    # Aggressive SELL sweeping two bid levels and resting above the third.
    sell_engine = MatchingEngine()
    sell_engine.submit_limit(Side.BUY, "10.50", 50)
    sell_engine.submit_limit(Side.BUY, "10.25", 75)
    sell_engine.submit_limit(Side.BUY, "10", 100)

    sell_order, sell_trades = sell_engine.submit_limit(Side.SELL, "10.20", 200)
    assert sell_trades == [
        Trade(price=Decimal("10.50"), qty=50),
        Trade(price=Decimal("10.25"), qty=75),
    ]
    assert sell_order.qty == 75
    assert sell_engine.book.best_offer_price() == Decimal("10.20")
    assert sell_engine.book.best_bid_price() == Decimal("10")


def test_multiple_pegged_orders_preserve_relative_order_on_reprice() -> None:
    engine = MatchingEngine()
    base_bid, _ = engine.submit_limit(Side.BUY, "10", 100)
    peg1, _ = engine.submit_peg(PegReference.BID, Side.BUY, 50)
    peg2, _ = engine.submit_peg(PegReference.BID, Side.BUY, 75)

    top_bid, _ = engine.submit_limit(Side.BUY, "10.5", 200)
    assert [(o.order_id, o.price) for o in engine.book.bid_orders()] == [
        (top_bid.order_id, Decimal("10.5")),
        (peg1.order_id, Decimal("10.5")),
        (peg2.order_id, Decimal("10.5")),
        (base_bid.order_id, Decimal("10")),
    ]

    # Cancel top bid -> both pegs step back down to 10 in original relative order.
    engine.cancel_order(top_bid.order_id)
    assert [(o.order_id, o.price) for o in engine.book.bid_orders()] == [
        (base_bid.order_id, Decimal("10")),
        (peg1.order_id, Decimal("10")),
        (peg2.order_id, Decimal("10")),
    ]


def test_simultaneous_bid_and_offer_pegs_react_to_amends_and_auto_cancel_after_cross() -> None:
    engine = MatchingEngine()
    limit_buy, _ = engine.submit_limit(Side.BUY, "10", 100)
    limit_sell, _ = engine.submit_limit(Side.SELL, "11", 100)
    peg_buy, _ = engine.submit_peg(PegReference.BID, Side.BUY, 50)
    peg_sell, _ = engine.submit_peg(PegReference.OFFER, Side.SELL, 50)

    # Amending limit orders tightens the spread and pulls both pegs along.
    engine.amend_order(limit_buy.order_id, new_price="10.5")
    engine.amend_order(limit_sell.order_id, new_price="10.8")
    assert peg_buy.price == Decimal("10.5")
    assert peg_sell.price == Decimal("10.8")

    # Amending limit_buy to 10.8 crosses and consumes limit_sell (100 @ 10.8).
    # With both reference orders gone, both pegs auto-cancel cleanly.
    _, trades = engine.amend_order(limit_buy.order_id, new_price="10.8")
    assert trades == [Trade(price=Decimal("10.8"), qty=100)]
    assert engine.book.bid_orders() == []
    assert engine.book.offer_orders() == []


def test_peg_bid_sell_crosses_multiple_bid_levels() -> None:
    engine = MatchingEngine()
    engine.submit_limit(Side.BUY, "10.5", 100)
    engine.submit_limit(Side.BUY, "10", 200)

    peg_sell, trades = engine.submit_peg(PegReference.BID, Side.SELL, 150)
    assert trades == [
        Trade(price=Decimal("10.5"), qty=100),
        Trade(price=Decimal("10"), qty=50),
    ]
    assert peg_sell.qty == 0
    assert engine.book.get_order(peg_sell.order_id) is None
    assert engine.book.bid_orders()[0].qty == 150


def test_amend_partially_filled_order_increase_loses_priority() -> None:
    engine = MatchingEngine()
    o1, _ = engine.submit_limit(Side.BUY, "10", 200)
    o2, _ = engine.submit_limit(Side.BUY, "10", 100)

    # Partial fill leaves o1 with 120.
    engine.submit_market(Side.SELL, 80)
    assert o1.qty == 120
    assert [o.order_id for o in engine.book.bid_orders()] == [o1.order_id, o2.order_id]

    # Increasing o1 from 120 to 150 moves it behind o2.
    engine.amend_order(o1.order_id, new_qty=150)
    assert [o.order_id for o in engine.book.bid_orders()] == [o2.order_id, o1.order_id]


def test_noop_amend_preserves_fifo_priority() -> None:
    engine = MatchingEngine()
    o1, _ = engine.submit_limit(Side.BUY, "10", 100)
    o2, _ = engine.submit_limit(Side.BUY, "10", 100)

    amended, trades = engine.amend_order(o1.order_id, new_price="10.00", new_qty=100)
    assert trades == []
    assert amended.qty == 100
    assert [o.order_id for o in engine.book.bid_orders()] == [o1.order_id, o2.order_id]


def test_cancelling_pegged_order_leaves_reference_limit_intact() -> None:
    engine = MatchingEngine()
    ref_buy, _ = engine.submit_limit(Side.BUY, "10", 100)
    peg_buy, _ = engine.submit_peg(PegReference.BID, Side.BUY, 50)

    removed = engine.cancel_order(peg_buy.order_id)
    assert removed is peg_buy
    assert engine.book.bid_orders() == [ref_buy]


def test_cli_full_trading_session_end_to_end() -> None:
    session = "\n".join(
        [
            ">>> limit buy 10 200",
            ">>> limit buy 9.99 100",
            ">>> limit sell 10.5 100",
            ">> peg bid buy 150",
            ">>> limit buy 10.1 300",
            "amend 1 price=9.98",
            "market sell 350",
            "book",
            "cancel order 2",
            "cancel order 1",
            "book",
            "quit",
        ]
    )
    output = io.StringIO()
    run_cli(input_stream=io.StringIO(session), output_stream=output)
    lines = output.getvalue().splitlines()

    assert lines[0] == "Order created: buy 200 @ 10 1"
    assert lines[1] == "Order created: buy 100 @ 9.99 2"
    assert lines[2] == "Order created: sell 100 @ 10.5 3"
    assert lines[3] == "Order created: buy 150 @ 10 4"
    assert lines[4] == "Order created: buy 300 @ 10.1 5"
    assert lines[5] == "Order amended: buy 200 @ 9.98 1"
    # market sell 350 fills 300 @ 10.1 (id=5) + 50 @ 10.1 (peg id=4);
    # peg id=4 (100 left) steps down to 9.99 behind id=2!
    assert lines[6] == "Trade, price: 10.1, qty: 350"
    assert any("100 @ 9.99" in line for line in lines)
    assert any("200 @ 9.98" in line for line in lines)
    assert lines.count("Order cancelled") == 2


def test_high_volume_book_operations_preserve_fifo_and_best_prices() -> None:
    engine = MatchingEngine()
    submitted_ids: list[int] = []

    # Submit 2,000 orders across 200 distinct price levels (10 orders per level).
    for level_idx in range(200):
        price = Decimal("100") + Decimal(level_idx) * Decimal("0.01")
        for _ in range(10):
            order, _ = engine.submit_limit(Side.SELL, price, 10)
            submitted_ids.append(order.order_id)

    # Cancel every odd-indexed order (1,000 middle cancellations).
    for order_id in submitted_ids[1::2]:
        assert engine.cancel_order(order_id) is not None

    # Each of the 200 levels now has 5 orders x 10 qty = 50 qty; sweep top 3 levels (150 qty).
    trades = engine.submit_market(Side.BUY, 150)
    assert trades == [
        Trade(price=Decimal("100.00"), qty=50),
        Trade(price=Decimal("100.01"), qty=50),
        Trade(price=Decimal("100.02"), qty=50),
    ]
    assert engine.book.best_offer_price() == Decimal("100.03")
