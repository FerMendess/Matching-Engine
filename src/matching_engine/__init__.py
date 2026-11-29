"""In-memory financial order matching engine."""

import logging

from matching_engine.book import OrderBook
from matching_engine.engine import MatchingEngine
from matching_engine.exceptions import (
    CommandParseError,
    InvalidOrderError,
    MatchingEngineError,
    NoReferencePriceError,
    OrderNotFoundError,
)
from matching_engine.models import Order, OrderType, PegReference, Side, Trade, format_price

logging.getLogger(__name__).addHandler(logging.NullHandler())

__version__ = "0.1.0"

__all__ = [
    "CommandParseError",
    "InvalidOrderError",
    "MatchingEngine",
    "MatchingEngineError",
    "NoReferencePriceError",
    "Order",
    "OrderBook",
    "OrderNotFoundError",
    "OrderType",
    "PegReference",
    "Side",
    "Trade",
    "__version__",
    "format_price",
]
