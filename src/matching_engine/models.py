"""Domain models for the matching engine."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


def format_price(price: Decimal) -> str:
    """Format a Decimal price without scientific notation or trailing fractional zeros."""
    formatted = f"{price:f}"
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted


class Side(StrEnum):
    """Order side in the order book."""

    BUY = "buy"
    SELL = "sell"

    @classmethod
    def _missing_(cls, value: object) -> "Side | None":
        if isinstance(value, str):
            normalized = value.strip().lower()
            for member in cls:
                if member.value == normalized:
                    return member
        return None


class OrderType(StrEnum):
    """Supported order types."""

    LIMIT = "limit"
    MARKET = "market"
    PEG = "peg"

    @classmethod
    def _missing_(cls, value: object) -> "OrderType | None":
        if isinstance(value, str):
            normalized = value.strip().lower()
            for member in cls:
                if member.value == normalized:
                    return member
        return None


class PegReference(StrEnum):
    """Reference side followed by a pegged order."""

    BID = "bid"
    OFFER = "offer"

    @classmethod
    def _missing_(cls, value: object) -> "PegReference | None":
        if isinstance(value, str):
            normalized = value.strip().lower()
            for member in cls:
                if member.value == normalized:
                    return member
        return None


@dataclass
class Order:
    """Represents an order submitted to the matching engine."""

    order_id: int
    side: Side
    order_type: OrderType
    qty: int
    price: Decimal | None
    timestamp: int
    peg_reference: PegReference | None = None

    def __post_init__(self) -> None:
        if self.qty <= 0:
            raise ValueError("Order quantity must be positive.")
        if self.order_type == OrderType.LIMIT:
            if self.price is None or self.price <= Decimal("0"):
                raise ValueError("Limit order price must be positive.")
            if self.peg_reference is not None:
                raise ValueError("Only pegged orders may specify a peg reference.")
        elif self.order_type == OrderType.PEG:
            if self.peg_reference is None:
                raise ValueError("Pegged order must specify a peg reference.")
            if self.price is None or self.price <= Decimal("0"):
                raise ValueError("Pegged order price must be positive.")
        else:
            if self.price is not None:
                raise ValueError("Market order must not specify a price.")
            if self.peg_reference is not None:
                raise ValueError("Only pegged orders may specify a peg reference.")

    @property
    def is_pegged(self) -> bool:
        """Return True if this order is a pegged order."""
        return self.order_type == OrderType.PEG

    def format_created(self) -> str:
        """Format the order creation confirmation message."""
        if self.price is None:
            raise ValueError("Cannot format creation message for an order without a price.")
        return (
            f"Order created: {self.side.value} {self.qty} "
            f"@ {format_price(self.price)} {self.order_id}"
        )


@dataclass(frozen=True)
class Trade:
    """Represents an executed trade at a specific price level."""

    price: Decimal
    qty: int

    def __post_init__(self) -> None:
        if self.price <= Decimal("0"):
            raise ValueError("Trade price must be positive.")
        if self.qty <= 0:
            raise ValueError("Trade quantity must be positive.")

    def format(self) -> str:
        """Format the trade according to the specification output."""
        return f"Trade, price: {format_price(self.price)}, qty: {self.qty}"
