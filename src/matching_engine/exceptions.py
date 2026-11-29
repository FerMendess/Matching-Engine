"""Domain-specific exception hierarchy for the matching engine."""


class MatchingEngineError(Exception):
    """Base exception for all matching engine errors."""


class InvalidOrderError(MatchingEngineError, ValueError):
    """Raised when an order or amendment violates domain validation rules."""


class NoReferencePriceError(InvalidOrderError):
    """Raised when a pegged order cannot find a non-pegged reference price."""


class OrderNotFoundError(MatchingEngineError, KeyError):
    """Raised when an operation targets an order ID that is not active in the book."""

    def __str__(self) -> str:
        return Exception.__str__(self)


class CommandParseError(MatchingEngineError, ValueError):
    """Raised when a CLI command cannot be parsed."""
