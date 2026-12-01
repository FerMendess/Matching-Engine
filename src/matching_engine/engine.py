"""Core order matching engine implementing price-time priority."""

import logging
from decimal import Decimal, InvalidOperation

from matching_engine.book import OrderBook
from matching_engine.exceptions import (
    InvalidOrderError,
    NoReferencePriceError,
    OrderNotFoundError,
)
from matching_engine.models import Order, OrderType, PegReference, Side, Trade, format_price

logger = logging.getLogger(__name__)


def _validate_positive_qty(qty: int) -> None:
    if isinstance(qty, bool) or qty <= 0:
        raise InvalidOrderError("Order quantity must be positive.")


def _to_decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, bool):
        raise InvalidOrderError(f"Invalid price value: {value!r}")

    if isinstance(value, str):
        stripped = value.strip()
        if "," in stripped:
            raise InvalidOrderError(
                f"Invalid price value: {value!r}. Use '.' as the decimal separator (e.g., '10.5')."
            )
        raw: Decimal | int | str = stripped
    else:
        raw = value

    try:
        decimal_value = raw if isinstance(raw, Decimal) else Decimal(str(raw))
    except InvalidOperation as exc:
        raise InvalidOrderError(f"Invalid price value: {value!r}") from exc

    if not decimal_value.is_finite():
        raise InvalidOrderError(f"Price must be a finite number, got {value!r}.")
    return decimal_value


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
        _validate_positive_qty(qty)
        if decimal_price <= Decimal("0"):
            raise InvalidOrderError("Limit order price must be positive.")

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
            logger.info(
                "Resting limit order id=%s side=%s qty=%s price=%s",
                order.order_id,
                order.side.value,
                order.qty,
                format_price(decimal_price),
            )

        trades.extend(self._reprice_pegged_orders())
        return order, trades

    def submit_market(self, side: Side, qty: int) -> list[Trade]:
        """Submit a market order, filling at best available prices until empty."""
        _validate_positive_qty(qty)

        remaining_qty, trades = self._match(
            incoming_side=side,
            incoming_qty=qty,
            limit_price=None,
        )
        if remaining_qty > 0:
            logger.info(
                "Market order side=%s unfilled remainder=%s discarded (insufficient liquidity)",
                side.value,
                remaining_qty,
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

        Raises NoReferencePriceError if no non-pegged reference order exists on the target side.
        If an active pegged order later loses all reference orders, it is automatically
        cancelled so a price-follower never becomes a stale price-setter.
        """
        _validate_positive_qty(qty)

        ref_price = self._book.best_reference_price(reference)
        if ref_price is None:
            logger.warning(
                "Rejected peg order ref=%s side=%s qty=%s: no reference price",
                reference.value,
                side.value,
                qty,
            )
            raise NoReferencePriceError(
                f"No reference {reference.value} price available in the order book."
            )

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
            logger.info(
                "Resting peg order id=%s ref=%s side=%s qty=%s price=%s",
                order.order_id,
                reference.value,
                order.side.value,
                order.qty,
                format_price(ref_price),
            )

        trades.extend(self._reprice_pegged_orders())
        return order, trades

    def cancel_order(self, order_id: int) -> Order | None:
        """Cancel a resting order by ID, removing it from the book if present."""
        removed = self._book.remove_order(order_id)
        if removed is None:
            logger.warning("Cancel ignored: order id=%s not found", order_id)
            return None

        logger.info("Cancelled order id=%s", order_id)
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
            raise InvalidOrderError("At least one of new_price or new_qty must be provided.")

        order = self._book.get_order(order_id)
        if order is None:
            logger.warning("Amend failed: order id=%s not found", order_id)
            raise OrderNotFoundError(f"Order {order_id} not found.")
        if order.price is None:
            raise InvalidOrderError(f"Order {order_id} has no price and cannot be amended.")
        if order.is_pegged and new_price is not None:
            raise InvalidOrderError("Cannot amend price of a pegged order.")

        target_price = order.price
        if new_price is not None:
            target_price = _to_decimal(new_price)
            if target_price <= Decimal("0"):
                raise InvalidOrderError("Limit order price must be positive.")

        target_qty = order.qty
        if new_qty is not None:
            _validate_positive_qty(new_qty)
            target_qty = new_qty

        price_changed = target_price != order.price
        qty_increased = target_qty > order.qty

        if not price_changed and not qty_increased:
            order.qty = target_qty
            logger.info(
                "Amended order id=%s qty=%s (priority preserved)",
                order.order_id,
                order.qty,
            )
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
            logger.info(
                "Amended order id=%s price=%s qty=%s (re-queued)",
                order.order_id,
                format_price(target_price),
                order.qty,
            )

        trades.extend(self._reprice_pegged_orders())
        return order, trades

    def format_book(self) -> str:
        """Return a formatted text representation of the current order book."""
        return self._book.format_book()

    def _reprice_pegged_orders(self) -> list[Trade]:
        """Update resting pegged orders whenever their reference price changes."""
        if not self._book.has_pegged_orders():
            return []

        all_trades: list[Trade] = []
        max_passes = max(len(self._book.pegged_orders()) * 2 + 2, 4)

        for _ in range(max_passes):
            changed = False
            for order in self._book.pegged_orders():
                if order.peg_reference is None:
                    continue
                if self._book.get_order(order.order_id) is None:
                    continue

                ref_price = self._book.best_reference_price(order.peg_reference)
                if ref_price is None:
                    self._book.remove_order(order.order_id)
                    logger.info(
                        "Auto-cancelled peg order id=%s: no %s reference remaining",
                        order.order_id,
                        order.peg_reference.value,
                    )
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
                    logger.info(
                        "Repriced peg order id=%s to price=%s qty=%s",
                        order.order_id,
                        format_price(ref_price),
                        order.qty,
                    )

                changed = True

            if not changed:
                break
        else:
            logger.error(
                "Stopped pegged order repricing after reaching max passes (%s)", max_passes
            )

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
            if not queue:
                self._book.prune_empty_level(opposite_side, best_price)
                continue

            level_filled = 0
            while remaining > 0:
                resting_order = self._book.front_order(opposite_side, best_price)
                if resting_order is None:
                    break
                traded_qty = min(remaining, resting_order.qty)
                remaining -= traded_qty
                resting_order.qty -= traded_qty
                level_filled += traded_qty

                if resting_order.qty == 0:
                    self._book.remove_front_order(opposite_side, best_price)

            if level_filled > 0:
                trade = Trade(price=best_price, qty=level_filled)
                trades.append(trade)
                logger.info(
                    "Executed trade price=%s qty=%s",
                    format_price(trade.price),
                    trade.qty,
                )

        return remaining, trades

    @staticmethod
    def _prices_cross(incoming_side: Side, limit_price: Decimal, resting_price: Decimal) -> bool:
        if incoming_side == Side.BUY:
            return limit_price >= resting_price
        return limit_price <= resting_price
