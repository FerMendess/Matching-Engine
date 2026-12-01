import io
import logging
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from matching_engine import (
    CommandParseError,
    InvalidOrderError,
    MatchingEngine,
    MatchingEngineError,
    NoReferencePriceError,
    OrderNotFoundError,
    PegReference,
    Side,
)
from matching_engine.cli import configure_logging, execute_command, run_cli


def test_domain_exception_hierarchy() -> None:
    engine = MatchingEngine()

    with pytest.raises(InvalidOrderError) as exc_qty:
        engine.submit_limit(Side.BUY, "10", 0)
    assert isinstance(exc_qty.value, MatchingEngineError)
    assert isinstance(exc_qty.value, ValueError)

    with pytest.raises(NoReferencePriceError) as exc_ref:
        engine.submit_peg(PegReference.BID, Side.BUY, 50)
    assert isinstance(exc_ref.value, InvalidOrderError)
    assert isinstance(exc_ref.value, MatchingEngineError)

    with pytest.raises(OrderNotFoundError) as exc_missing:
        engine.amend_order(999, new_qty=10)
    assert isinstance(exc_missing.value, MatchingEngineError)
    assert isinstance(exc_missing.value, KeyError)
    assert str(exc_missing.value) == "Order 999 not found."

    with pytest.raises(CommandParseError) as exc_cmd:
        execute_command(engine, "bogus")
    assert isinstance(exc_cmd.value, MatchingEngineError)


@pytest.mark.parametrize("bad_price", ["NaN", "Infinity", "-Infinity", Decimal("NaN")])
def test_non_finite_prices_are_rejected(bad_price: str | Decimal) -> None:
    engine = MatchingEngine()
    with pytest.raises(InvalidOrderError, match="finite"):
        engine.submit_limit(Side.BUY, bad_price, 100)


def test_engine_emits_structured_logs(caplog: pytest.LogCaptureFixture) -> None:
    engine = MatchingEngine()

    with caplog.at_level(logging.INFO, logger="matching_engine.engine"):
        buy_order, _ = engine.submit_limit(Side.BUY, "10", 100)
        engine.submit_peg(PegReference.BID, Side.BUY, 50)
        engine.submit_limit(Side.BUY, "10.5", 200)
        engine.submit_market(Side.SELL, 200)
        engine.cancel_order(buy_order.order_id)
        engine.cancel_order(999)

    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "Resting limit order" in messages
    assert "Resting peg order" in messages
    assert "Repriced peg order" in messages
    assert "Executed trade price=10.5 qty=200" in messages
    assert "Auto-cancelled peg order" in messages
    assert "Cancel ignored: order id=999 not found" in messages


def test_configure_logging_writes_to_custom_stream() -> None:
    log_stream = io.StringIO()
    configure_logging(level="INFO", stream=log_stream)

    engine = MatchingEngine()
    engine.submit_limit(Side.BUY, "10", 100)

    assert "Resting limit order id=1 side=buy qty=100 price=10" in log_stream.getvalue()

    # Restore NullHandler so other tests stay clean.
    pkg_logger = logging.getLogger("matching_engine")
    pkg_logger.handlers = [logging.NullHandler()]
    pkg_logger.propagate = True


def test_cli_handles_keyboard_interrupt_gracefully() -> None:
    interrupted_stream = MagicMock(spec=io.StringIO)
    interrupted_stream.isatty.return_value = True
    interrupted_stream.readline.side_effect = KeyboardInterrupt
    output = io.StringIO()

    run_cli(input_stream=interrupted_stream, output_stream=output)
    assert output.getvalue() == ">>> \n"


def test_cli_fallback_catches_unexpected_errors_without_crashing_session() -> None:
    failing_engine = MagicMock(spec=MatchingEngine)
    failing_engine.submit_market.side_effect = RuntimeError("simulated internal failure")
    failing_engine.format_book.return_value = "BOOK_OK"

    commands = "market buy 10\nprint book\nquit\n"
    output = io.StringIO()
    run_cli(
        input_stream=io.StringIO(commands),
        output_stream=output,
        engine=failing_engine,
    )

    lines = output.getvalue().splitlines()
    assert lines[0] == "Error: an unexpected error occurred. Check logs for details."
    assert lines[1] == "BOOK_OK"


def test_comma_decimal_and_bool_inputs_return_clear_errors() -> None:
    engine = MatchingEngine()

    with pytest.raises(InvalidOrderError, match=r"Use '\.' as the decimal separator"):
        engine.submit_limit(Side.BUY, "10,5", 100)

    with pytest.raises(InvalidOrderError, match="quantity"):
        engine.submit_limit(Side.BUY, "10.5", True)

    with pytest.raises(InvalidOrderError, match="Invalid price"):
        engine.submit_limit(Side.BUY, True, 100)


def test_cli_self_heals_prompt_prefixes_shorthands_and_key_value_amend() -> None:
    engine = MatchingEngine()

    assert execute_command(engine, ">>> limit buy 10 200") == ["Order created: buy 200 @ 10 1"]
    assert execute_command(engine, ">> peg bid buy 150") == ["Order created: buy 150 @ 10 2"]
    assert "200 @ 10" in execute_command(engine, "book")[0]
    assert "Available commands:" in execute_command(engine, "?")[0]

    assert execute_command(engine, "amend 1 price=9.98 qty=180") == [
        "Order amended: buy 180 @ 9.98 1"
    ]
    with pytest.raises(CommandParseError, match="Invalid amend parameter"):
        execute_command(engine, "amend 1 foo=10")


def test_cli_handles_broken_pipe_and_unicode_decode_error() -> None:
    bad_input = MagicMock(spec=io.StringIO)
    bad_input.isatty.return_value = False
    bad_input.readline.side_effect = [
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid byte"),
        "quit\n",
    ]
    output = io.StringIO()
    run_cli(input_stream=bad_input, output_stream=output)
    assert "Error: invalid text encoding in input." in output.getvalue()

    broken_output = MagicMock(spec=io.StringIO)
    broken_output.write.side_effect = BrokenPipeError
    run_cli(input_stream=io.StringIO("help\n"), output_stream=broken_output)

    # Also verify BrokenPipeError while writing an Error line exits cleanly.
    run_cli(input_stream=io.StringIO("unknown command\n"), output_stream=broken_output)


def test_book_self_heals_empty_level_during_matching() -> None:
    import heapq

    engine = MatchingEngine()
    engine.submit_limit(Side.SELL, "11", 100)
    # Simulate a corrupted empty price level at a better price (10).
    engine.book._offers[Decimal("10")] = {}
    heapq.heappush(engine.book._offer_heap, Decimal("10"))

    trades = engine.submit_market(Side.BUY, 50)
    assert len(trades) == 1
    assert trades[0].price == Decimal("11")
    assert trades[0].qty == 50
    assert Decimal("10") not in engine.book._offers
