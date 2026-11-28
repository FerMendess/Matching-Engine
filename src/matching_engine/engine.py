"""Core order matching engine implementing price-time priority."""

from decimal import Decimal, InvalidOperation

from matching_engine.book import OrderBook
from matching_engine.models import Order, OrderType, Side, Trade


def _to_decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid price value: {value!r}") from exc


class MatchingEngine:
    """Single-asset in-memory matching engine with price-time (FIFO) priority.

    Crossing limit orders execute immediately against the best available resting orders
    up to the limit price (standard exchange behavior). Any unfilled remainder rests in
    the order book as a passive limit order.
    """

    def __init__(self) -> None:
        self._book = OrderBook()
        self._next_order_id = 1
        self._next_timestamp = 1

    @property
    def book(self) -> OrderBook:
        """Expose the underlying order book."""
        return self._book

    def _allocate_order_id(self) -> int:
        order_id = self._next_order_id
        self._next_order_id += 1
        return order_id

    def _allocate_timestamp(self) -> int:
        timestamp = self._next_timestamp
        self._next_timestamp += 1
        return timestamp

    def submit_limit(
        self,
        side: Side,
        price: Decimal | int | str,
        qty: int,
    ) -> tuple[Order, list[Trade]]:
        """Submit a limit order, matching immediately if it crosses the spread."""
        decimal_price = _to_decimal(price)
        if qty <= 0:
            raise ValueError("Order quantity must be positive.")
        if decimal_price <= Decimal("0"):
            raise ValueError("Limit order price must be positive.")

        order = Order(
            order_id=self._allocate_order_id(),
            side=side,
            order_type=OrderType.LIMIT,
            qty=qty,
            price=decimal_price,
            timestamp=self._allocate_timestamp(),
        )

        remaining_qty, trades = self._match(
            incoming_side=side,
            incoming_qty=qty,
            limit_price=decimal_price,
        )
        order.qty = remaining_qty

        if remaining_qty > 0:
            self._book.add_order(order)

        return order, trades

    def submit_market(self, side: Side, qty: int) -> list[Trade]:
        """Submit a market order, filling at best available prices until empty."""
        if qty <= 0:
            raise ValueError("Order quantity must be positive.")

        _, trades = self._match(
            incoming_side=side,
            incoming_qty=qty,
            limit_price=None,
        )
        return trades

    def format_book(self) -> str:
        """Return a formatted text representation of the current order book."""
        return self._book.format_book()

    def _match(
        self,
        incoming_side: Side,
        incoming_qty: int,
        limit_price: Decimal | None,
    ) -> tuple[int, list[Trade]]:
        opposite_side = Side.SELL if incoming_side == Side.BUY else Side.BUY
        remaining = incoming_qty
        trades: list[Trade] = []

        while remaining > 0:
            best_price = self._book.best_opposite_price(incoming_side)
            if best_price is None:
                break
            if limit_price is not None and not self._prices_cross(
                incoming_side, limit_price, best_price
            ):
                break

            queue = self._book.orders_at(opposite_side, best_price)
            if queue is None:
                break

            level_filled = 0
            while remaining > 0 and queue:
                resting_order = queue[0]
                traded_qty = min(remaining, resting_order.qty)
                remaining -= traded_qty
                resting_order.qty -= traded_qty
                level_filled += traded_qty

                if resting_order.qty == 0:
                    self._book.remove_front_order(opposite_side, best_price)

            if level_filled > 0:
                trades.append(Trade(price=best_price, qty=level_filled))

        return remaining, trades

    @staticmethod
    def _prices_cross(incoming_side: Side, limit_price: Decimal, resting_price: Decimal) -> bool:
        if incoming_side == Side.BUY:
            return limit_price >= resting_price
        return limit_price <= resting_price
