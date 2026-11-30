"""In-memory order book with price-time (FIFO) priority."""

import contextlib
from collections import deque
from decimal import Decimal

from matching_engine.models import Order, PegReference, Side, format_price


class OrderBook:
    """Maintains passive buy (bid) and sell (offer) orders in price-time priority."""

    def __init__(self) -> None:
        self._bids: dict[Decimal, deque[Order]] = {}
        self._offers: dict[Decimal, deque[Order]] = {}
        self._orders_by_id: dict[int, Order] = {}

    def _levels_for(self, side: Side) -> dict[Decimal, deque[Order]]:
        return self._bids if side == Side.BUY else self._offers

    def add_order(self, order: Order) -> None:
        """Insert a resting order at the back of its price level queue."""
        if order.price is None:
            raise ValueError("Cannot add an order without a price to the order book.")
        if order.order_id in self._orders_by_id:
            raise ValueError(f"Order ID {order.order_id} already exists in the order book.")

        levels = self._levels_for(order.side)
        levels.setdefault(order.price, deque()).append(order)
        self._orders_by_id[order.order_id] = order

    def get_order(self, order_id: int) -> Order | None:
        """Look up a resting order by ID in O(1) time."""
        return self._orders_by_id.get(order_id)

    def remove_order(self, order_id: int) -> Order | None:
        """Remove a resting order by ID, returning it if found."""
        order = self._orders_by_id.pop(order_id, None)
        if order is None or order.price is None:
            return None

        levels = self._levels_for(order.side)
        queue = levels.get(order.price)
        if queue is not None:
            with contextlib.suppress(ValueError):
                queue.remove(order)
            if not queue:
                del levels[order.price]
        return order

    def prune_empty_level(self, side: Side, price: Decimal) -> None:
        """Self-heal by removing a price level if its queue is empty."""
        levels = self._levels_for(side)
        queue = levels.get(price)
        if queue is not None and not queue:
            del levels[price]

    def remove_front_order(self, side: Side, price: Decimal) -> Order:
        """Pop the oldest order at the given side and price level."""
        levels = self._levels_for(side)
        queue = levels[price]
        order = queue.popleft()
        self._orders_by_id.pop(order.order_id, None)
        if not queue:
            del levels[price]
        return order

    def best_bid_price(self) -> Decimal | None:
        """Return the highest bid price currently in the book, if any."""
        return max(self._bids) if self._bids else None

    def best_offer_price(self) -> Decimal | None:
        """Return the lowest offer price currently in the book, if any."""
        return min(self._offers) if self._offers else None

    def best_opposite_price(self, side: Side) -> Decimal | None:
        """Return the best available price on the opposite side of the book."""
        if side == Side.BUY:
            return self.best_offer_price()
        return self.best_bid_price()

    def best_reference_price(self, reference: PegReference) -> Decimal | None:
        """Return the best non-pegged price on the requested reference side.

        Ignoring pegged orders prevents circular self-reference when the
        non-pegged reference order is cancelled or filled.
        """
        if reference == PegReference.BID:
            for price in sorted(self._bids, reverse=True):
                if any(not order.is_pegged for order in self._bids[price]):
                    return price
            return None

        for price in sorted(self._offers):
            if any(not order.is_pegged for order in self._offers[price]):
                return price
        return None

    def pegged_orders(self, reference: PegReference | None = None) -> list[Order]:
        """Return resting pegged orders ordered by arrival timestamp."""
        orders = [
            order
            for order in self._orders_by_id.values()
            if order.is_pegged and (reference is None or order.peg_reference == reference)
        ]
        orders.sort(key=lambda order: order.timestamp)
        return orders

    def orders_at(self, side: Side, price: Decimal) -> deque[Order] | None:
        """Return the FIFO queue of resting orders at a given side and price."""
        return self._levels_for(side).get(price)

    def bid_orders(self) -> list[Order]:
        """Return all resting buy orders sorted by price-time priority."""
        return [order for price in sorted(self._bids, reverse=True) for order in self._bids[price]]

    def offer_orders(self) -> list[Order]:
        """Return all resting sell orders sorted by price-time priority."""
        return [order for price in sorted(self._offers) for order in self._offers[price]]

    def format_book(self) -> str:
        """Render the order book as a two-column table in price-time priority order."""
        buy_header = "Ordens de Compra"
        sell_header = "Ordens de Venda"

        buy_rows = [
            f"{order.qty} @ {format_price(order.price)}"
            for order in self.bid_orders()
            if order.price is not None
        ]
        sell_rows = [
            f"{order.qty} @ {format_price(order.price)}"
            for order in self.offer_orders()
            if order.price is not None
        ]

        buy_width = max([len(buy_header), *(len(row) for row in buy_rows)]) + 2
        sell_width = max([len(sell_header), *(len(row) for row in sell_rows)]) + 2

        lines = [
            f"{buy_header:<{buy_width}}| {sell_header}",
            f"{'-' * buy_width}|{'-' * sell_width}",
        ]

        row_count = max(len(buy_rows), len(sell_rows))
        for idx in range(row_count):
            left = buy_rows[idx] if idx < len(buy_rows) else ""
            right = sell_rows[idx] if idx < len(sell_rows) else ""
            if right:
                lines.append(f"{left:<{buy_width}}| {right}")
            else:
                lines.append(f"{left:<{buy_width}}|")

        return "\n".join(lines)
