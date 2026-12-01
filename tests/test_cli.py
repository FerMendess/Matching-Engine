import io

import pytest

from matching_engine.cli import execute_command, run_cli
from matching_engine.engine import MatchingEngine


def test_cli_prompt_trades_example_end_to_end() -> None:
    commands = "\n".join(
        [
            "limit buy 10 100",
            "limit sell 20 100",
            "limit sell 20 200",
            "market buy 150",
            "market buy 200",
            "market sell 200",
            "quit",
        ]
    )
    output = io.StringIO()
    run_cli(input_stream=io.StringIO(commands), output_stream=output)

    assert output.getvalue().splitlines() == [
        "Order created: buy 100 @ 10 1",
        "Order created: sell 100 @ 20 2",
        "Order created: sell 200 @ 20 3",
        "Trade, price: 20, qty: 150",
        "Trade, price: 20, qty: 150",
        "Trade, price: 10, qty: 100",
    ]


def test_cli_cancel_amend_peg_and_print_book() -> None:
    engine = MatchingEngine()

    assert execute_command(engine, "limit buy 10 200") == ["Order created: buy 200 @ 10 1"]
    assert execute_command(engine, "limit buy 9.99 100") == ["Order created: buy 100 @ 9.99 2"]
    assert execute_command(engine, "limit sell 10.5 100") == ["Order created: sell 100 @ 10.5 3"]

    assert execute_command(engine, "peg bid buy 150") == ["Order created: buy 150 @ 10 4"]
    assert execute_command(engine, "limit buy 10.1 300") == ["Order created: buy 300 @ 10.1 5"]

    book_lines = execute_command(engine, "print book")[0].splitlines()
    assert "300 @ 10.1" in book_lines[2]
    assert "150 @ 10.1" in book_lines[3]

    assert execute_command(engine, "amend 1 price 9.98") == ["Order amended: buy 200 @ 9.98 1"]
    assert execute_command(engine, "amend order 2 qty 80") == ["Order amended: buy 80 @ 9.99 2"]
    assert execute_command(engine, "amend 2 9.97 90") == ["Order amended: buy 90 @ 9.97 2"]

    assert execute_command(engine, "cancel order 5") == ["Order cancelled"]
    assert execute_command(engine, "cancel 999") == ["Order not found"]


def test_cli_help_empty_lines_and_error_handling() -> None:
    commands = "\n".join(
        [
            "",
            "help",
            "unknown cmd",
            "limit buy 10",
            "market hold 50",
            "peg invalid buy 50",
            "cancel order abc",
            "amend 999 qty 10",
            "exit",
        ]
    )
    output = io.StringIO()
    run_cli(input_stream=io.StringIO(commands), output_stream=output)
    text = output.getvalue()

    assert "Available commands:" in text
    assert "Error: Unknown command:" in text
    assert "Error: Usage: limit <buy|sell> <price> <qty>" in text
    assert "Error: Invalid side 'hold'" in text
    assert "Error: Invalid peg reference 'invalid'" in text
    assert "Error: Invalid order_id 'abc'" in text
    assert "Error: Order 999 not found." in text


def test_execute_command_validation_errors() -> None:
    engine = MatchingEngine()
    assert execute_command(engine, "   ") == []

    with pytest.raises(ValueError, match="Usage: market"):
        execute_command(engine, "market buy")

    with pytest.raises(ValueError, match="Usage: peg"):
        execute_command(engine, "peg bid buy")

    with pytest.raises(ValueError, match="Usage: cancel"):
        execute_command(engine, "cancel order 1 extra")

    with pytest.raises(ValueError, match="Usage: amend"):
        execute_command(engine, "amend 1 10")


def test_cli_commands_are_case_insensitive() -> None:
    commands = "\n".join(
        [
            "LIMIT BUY 10 200",
            "Limit Sell 10.5 100",
            "PEG BID BUY 150",
            "PRINT BOOK",
            "AMEND ORDER 1 PRICE 9.98",
            "Amend 1 Qty 180",
            "MARKET BUY 50",
            "CANCEL ORDER 1",
            "HELP",
            "QUIT",
        ]
    )
    output = io.StringIO()
    run_cli(input_stream=io.StringIO(commands), output_stream=output)
    text = output.getvalue()

    assert "Order created: buy 200 @ 10 1" in text
    assert "Order created: sell 100 @ 10.5 2" in text
    assert "Order created: buy 150 @ 10 3" in text
    assert "Ordens de Compra" in text
    assert "Order amended: buy 200 @ 9.98 1" in text
    assert "Order amended: buy 180 @ 9.98 1" in text
    assert "Trade, price: 10.5, qty: 50" in text
    assert "Order cancelled" in text
    assert "Available commands:" in text


def test_cli_does_not_print_order_created_when_peg_is_auto_cancelled() -> None:
    engine = MatchingEngine()
    assert execute_command(engine, "limit sell 10.5 100") == ["Order created: sell 100 @ 10.5 1"]

    # Consumes the only offer (100 @ 10.5); remaining 50 is auto-cancelled because no offer remains.
    assert execute_command(engine, "peg offer buy 150") == ["Trade, price: 10.5, qty: 100"]
    assert engine.book.bid_orders() == []
    assert engine.book.offer_orders() == []
