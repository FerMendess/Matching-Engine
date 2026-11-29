"""Core order matching engine implementing price-time priority."""

from decimal import Decimal, InvalidOperation

from matching_engine.book import OrderBook
from matching_engine.models import Order, OrderType, PegReference, Side, Trade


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

        trades.extend(self._reprice_pegged_orders())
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
        trades.extend(self._reprice_pegged_orders())
        return trades

    def submit_peg(
        self,
        reference: PegReference,
        side: Side,
        qty: int,
    ) -> tuple[Order, list[Trade]]:
        """Submit a pegged order that tracks the best bid or best offer price.

        Raises ValueError if no non-pegged reference order exists on the target side.
        If an active pegged order later loses all reference orders, it is automatically
        cancelled so a price-follower never becomes a stale price-setter.
        """
        if qty <= 0:
            raise ValueError("Order quantity must be positive.")

        ref_price = self._book.best_reference_price(reference)
        if ref_price is None:
            raise ValueError(f"No reference {reference.value} price available in the order book.")

        order = Order(
            order_id=self._allocate_order_id(),
            side=side,
            order_type=OrderType.PEG,
            qty=qty,
            price=ref_price,
            timestamp=self._allocate_timestamp(),
            peg_reference=reference,
        )

        remaining_qty, trades = self._match(
            incoming_side=side,
            incoming_qty=qty,
            limit_price=ref_price,
        )
        order.qty = remaining_qty

        if remaining_qty > 0:
            self._book.add_order(order)

        trades.extend(self._reprice_pegged_orders())
        return order, trades

    def cancel_order(self, order_id: int) -> Order | None:
        """Cancel a resting order by ID, removing it from the book if present."""
        removed = self._book.remove_order(order_id)
        if removed is not None:
            self._reprice_pegged_orders()
        return removed

    def amend_order(
        self,
        order_id: int,
        new_price: Decimal | int | str | None = None,
        new_qty: int | None = None,
    ) -> tuple[Order, list[Trade]]:
        """Modify a resting order's price, quantity, or both.

        Price changes and quantity increases lose time priority (re-queued at the
        back of the target price level and matched if crossing the spread).
        Quantity reductions at the same price preserve time priority.
        """
        if new_price is None and new_qty is None:
            raise ValueError("At least one of new_price or new_qty must be provided.")

        order = self._book.get_order(order_id)
        if order is None:
            raise KeyError(f"Order {order_id} not found.")
        if order.price is None:
            raise ValueError(f"Order {order_id} has no price and cannot be amended.")
        if order.is_pegged and new_price is not None:
            raise ValueError("Cannot amend price of a pegged order.")

        target_price = order.price
        if new_price is not None:
            target_price = _to_decimal(new_price)
            if target_price <= Decimal("0"):
                raise ValueError("Limit order price must be positive.")

        target_qty = order.qty
        if new_qty is not None:
            if new_qty <= 0:
                raise ValueError("Order quantity must be positive.")
            target_qty = new_qty

        price_changed = target_price != order.price
        qty_increased = target_qty > order.qty

        if not price_changed and not qty_increased:
            order.qty = target_qty
            return order, []

        self._book.remove_order(order_id)
        order.price = target_price
        order.timestamp = self._allocate_timestamp()

        remaining_qty, trades = self._match(
            incoming_side=order.side,
            incoming_qty=target_qty,
            limit_price=target_price,
        )
        order.qty = remaining_qty

        if remaining_qty > 0:
            self._book.add_order(order)

        trades.extend(self._reprice_pegged_orders())
        return order, trades

    def format_book(self) -> str:
        """Return a formatted text representation of the current order book."""
        return self._book.format_book()

    def _reprice_pegged_orders(self) -> list[Trade]:
        """Update resting pegged orders whenever their reference price changes."""
        all_trades: list[Trade] = []

        while True:
            changed = False
            for order in self._book.pegged_orders():
                if order.peg_reference is None:
                    continue
                if self._book.get_order(order.order_id) is None:
                    continue

                ref_price = self._book.best_reference_price(order.peg_reference)
                if ref_price is None:
                    self._book.remove_order(order.order_id)
                    changed = True
                    continue
                if order.price == ref_price:
                    continue

                self._book.remove_order(order.order_id)
                order.price = ref_price
                order.timestamp = self._allocate_timestamp()

                remaining_qty, trades = self._match(
                    incoming_side=order.side,
                    incoming_qty=order.qty,
                    limit_price=ref_price,
                )
                order.qty = remaining_qty
                all_trades.extend(trades)

                if remaining_qty > 0:
                    self._book.add_order(order)

                changed = True

            if not changed:
                break

        return all_trades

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
