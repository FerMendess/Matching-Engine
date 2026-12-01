"""In-memory order book with price-time (FIFO) priority.

Algorithmic complexities (N = total orders, P = price levels, M = pegged orders):
- Lookup by ID (`get_order`): O(1)
- Cancel/remove by ID (`remove_order`): O(1) via insertion-ordered dict per level
- Add order (`add_order`): O(1) on existing price level, O(log P) on new price level
- Best bid/offer & best reference price: amortized O(1) via lazy-deletion heaps
- Pegged order lookup (`pegged_orders`): O(1) when empty, O(M log M) when active
"""

import heapq
from decimal import Decimal

from matching_engine.models import Order, PegReference, Side, format_price


class OrderBook:
    """Maintains passive buy (bid) and sell (offer) orders in price-time priority."""

    def __init__(self) -> None:
        # Insertion-ordered dict[int, Order] gives O(1) FIFO append, O(1) front peek/pop,
        # and O(1) arbitrary middle removal by order_id.
        self._bids: dict[Decimal, dict[int, Order]] = {}
        self._offers: dict[Decimal, dict[int, Order]] = {}
        self._orders_by_id: dict[int, Order] = {}
        self._pegged_by_id: dict[int, Order] = {}

        # Lazy-deletion heaps for amortized O(1) best price lookups.
        # Bid heaps store negated prices to simulate a max-heap with heapq.
        self._bid_heap: list[Decimal] = []
        self._offer_heap: list[Decimal] = []
        self._ref_bid_heap: list[Decimal] = []
        self._ref_offer_heap: list[Decimal] = []

        # Count of non-pegged orders at each price level for O(1) reference tracking.
        self._non_pegged_bid_counts: dict[Decimal, int] = {}
        self._non_pegged_offer_counts: dict[Decimal, int] = {}

    def _levels_for(self, side: Side) -> dict[Decimal, dict[int, Order]]:
        return self._bids if side == Side.BUY else self._offers

    def _non_pegged_counts_for(self, side: Side) -> dict[Decimal, int]:
        return self._non_pegged_bid_counts if side == Side.BUY else self._non_pegged_offer_counts

    def add_order(self, order: Order) -> None:
        """Insert a resting order at the back of its price level queue."""
        if order.price is None:
            raise ValueError("Cannot add an order without a price to the order book.")
        if order.order_id in self._orders_by_id:
            raise ValueError(f"Order ID {order.order_id} already exists in the order book.")

        price = order.price
        levels = self._levels_for(order.side)
        level = levels.get(price)
        if level is None:
            level = {}
            levels[price] = level
            if order.side == Side.BUY:
                heapq.heappush(self._bid_heap, -price)
            else:
                heapq.heappush(self._offer_heap, price)

        level[order.order_id] = order
        self._orders_by_id[order.order_id] = order

        if order.is_pegged:
            self._pegged_by_id[order.order_id] = order
        else:
            ref_counts = self._non_pegged_counts_for(order.side)
            prev_count = ref_counts.get(price, 0)
            ref_counts[price] = prev_count + 1
            if prev_count == 0:
                if order.side == Side.BUY:
                    heapq.heappush(self._ref_bid_heap, -price)
                else:
                    heapq.heappush(self._ref_offer_heap, price)

    def _untrack_order_metadata(self, order: Order) -> None:
        if order.is_pegged:
            self._pegged_by_id.pop(order.order_id, None)
        elif order.price is not None:
            ref_counts = self._non_pegged_counts_for(order.side)
            remaining = ref_counts.get(order.price, 0) - 1
            if remaining <= 0:
                ref_counts.pop(order.price, None)
            else:
                ref_counts[order.price] = remaining

    def get_order(self, order_id: int) -> Order | None:
        """Look up a resting order by ID in O(1) time."""
        return self._orders_by_id.get(order_id)

    def remove_order(self, order_id: int) -> Order | None:
        """Remove a resting order by ID in O(1) time, returning it if found."""
        order = self._orders_by_id.pop(order_id, None)
        if order is None or order.price is None:
            return None

        levels = self._levels_for(order.side)
        level = levels.get(order.price)
        if level is not None:
            level.pop(order_id, None)
            if not level:
                del levels[order.price]

        self._untrack_order_metadata(order)
        return order

    def prune_empty_level(self, side: Side, price: Decimal) -> None:
        """Self-heal by removing a price level if its queue is empty."""
        levels = self._levels_for(side)
        level = levels.get(price)
        if level is not None and not level:
            del levels[price]

    def front_order(self, side: Side, price: Decimal) -> Order | None:
        """Return the oldest resting order at a given side and price in O(1) time."""
        level = self._levels_for(side).get(price)
        if not level:
            return None
        return next(iter(level.values()))

    def remove_front_order(self, side: Side, price: Decimal) -> Order:
        """Pop the oldest order at the given side and price level in O(1) time."""
        levels = self._levels_for(side)
        level = levels[price]
        oldest_id = next(iter(level))
        order = level.pop(oldest_id)
        self._orders_by_id.pop(order.order_id, None)
        if not level:
            del levels[price]
        self._untrack_order_metadata(order)
        return order

    def best_bid_price(self) -> Decimal | None:
        """Return the highest bid price currently in the book in amortized O(1) time."""
        while self._bid_heap:
            price = -self._bid_heap[0]
            level = self._bids.get(price)
            if level:
                return price
            self._bids.pop(price, None)
            heapq.heappop(self._bid_heap)
        return None

    def best_offer_price(self) -> Decimal | None:
        """Return the lowest offer price currently in the book in amortized O(1) time."""
        while self._offer_heap:
            price = self._offer_heap[0]
            level = self._offers.get(price)
            if level:
                return price
            self._offers.pop(price, None)
            heapq.heappop(self._offer_heap)
        return None

    def best_opposite_price(self, side: Side) -> Decimal | None:
        """Return the best available price on the opposite side of the book."""
        if side == Side.BUY:
            return self.best_offer_price()
        return self.best_bid_price()

    def best_reference_price(self, reference: PegReference) -> Decimal | None:
        """Return the best non-pegged price on the requested reference side in amortized O(1).

        Ignoring pegged orders prevents circular self-reference when the
        non-pegged reference order is cancelled or filled.
        """
        if reference == PegReference.BID:
            while self._ref_bid_heap:
                price = -self._ref_bid_heap[0]
                if self._non_pegged_bid_counts.get(price, 0) > 0:
                    return price
                heapq.heappop(self._ref_bid_heap)
            return None

        while self._ref_offer_heap:
            price = self._ref_offer_heap[0]
            if self._non_pegged_offer_counts.get(price, 0) > 0:
                return price
            heapq.heappop(self._ref_offer_heap)
        return None

    def has_pegged_orders(self) -> bool:
        """Return True if at least one pegged order is resting in the book (O(1))."""
        return bool(self._pegged_by_id)

    def pegged_orders(self, reference: PegReference | None = None) -> list[Order]:
        """Return resting pegged orders ordered by arrival timestamp."""
        if not self._pegged_by_id:
            return []
        orders = [
            order
            for order in self._pegged_by_id.values()
            if reference is None or order.peg_reference == reference
        ]
        orders.sort(key=lambda order: order.timestamp)
        return orders

    def orders_at(self, side: Side, price: Decimal) -> dict[int, Order] | None:
        """Return the FIFO-ordered mapping of resting orders at a given side and price."""
        return self._levels_for(side).get(price)

    def bid_orders(self) -> list[Order]:
        """Return all resting buy orders sorted by price-time priority."""
        return [
            order
            for price in sorted(self._bids, reverse=True)
            for order in self._bids[price].values()
        ]

    def offer_orders(self) -> list[Order]:
        """Return all resting sell orders sorted by price-time priority."""
        return [order for price in sorted(self._offers) for order in self._offers[price].values()]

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
