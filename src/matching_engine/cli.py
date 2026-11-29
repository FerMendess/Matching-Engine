"""Interactive command-line interface for the matching engine."""

import argparse
import logging
import sys
from collections.abc import Sequence
from typing import TextIO

from matching_engine.engine import MatchingEngine
from matching_engine.exceptions import CommandParseError, MatchingEngineError
from matching_engine.models import PegReference, Side, format_price

logger = logging.getLogger(__name__)

HELP_TEXT = """Available commands:
  limit <buy|sell> <price> <qty>           Submit a limit order
  market <buy|sell> <qty>                  Submit a market order
  peg <bid|offer> <buy|sell> <qty>         Submit a pegged order
  cancel order <order_id>                  Cancel a resting order
  amend <order_id> price <new_price>       Amend a resting order's price
  amend <order_id> qty <new_qty>           Amend a resting order's quantity
  amend <order_id> <new_price> <new_qty>   Amend both price and quantity
  print book                               Display the current order book
  help                                     Show this help message
  exit | quit                              Exit the interactive session"""


def configure_logging(level: str = "WARNING", stream: TextIO | None = None) -> None:
    """Configure package logging to stderr (never polluting stdout command output)."""
    pkg_logger = logging.getLogger("matching_engine")
    pkg_logger.setLevel(getattr(logging, level.upper(), logging.WARNING))

    target_stream = stream if stream is not None else sys.stderr
    handler = logging.StreamHandler(target_stream)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    pkg_logger.handlers = [handler]
    pkg_logger.propagate = False


def _parse_side(token: str) -> Side:
    try:
        return Side(token.lower())
    except ValueError as exc:
        raise CommandParseError(f"Invalid side {token!r}. Expected 'buy' or 'sell'.") from exc


def _parse_peg_reference(token: str) -> PegReference:
    try:
        return PegReference(token.lower())
    except ValueError as exc:
        raise CommandParseError(
            f"Invalid peg reference {token!r}. Expected 'bid' or 'offer'."
        ) from exc


def _parse_int(token: str, field_name: str) -> int:
    try:
        return int(token)
    except ValueError as exc:
        raise CommandParseError(f"Invalid {field_name} {token!r}. Expected an integer.") from exc


def execute_command(engine: MatchingEngine, raw_line: str) -> list[str]:
    """Parse and execute a single CLI command, returning output lines."""
    tokens = raw_line.strip().split()
    if not tokens:
        return []

    cmd = tokens[0].lower()

    if cmd == "help":
        return [HELP_TEXT]

    if cmd == "print" and len(tokens) == 2 and tokens[1].lower() == "book":
        return [engine.format_book()]

    if cmd == "limit":
        if len(tokens) != 4:
            raise CommandParseError("Usage: limit <buy|sell> <price> <qty>")
        side = _parse_side(tokens[1])
        price = tokens[2]
        qty = _parse_int(tokens[3], "quantity")
        order, trades = engine.submit_limit(side, price, qty)
        lines = [trade.format() for trade in trades]
        if order.qty > 0:
            lines.append(order.format_created())
        return lines

    if cmd == "market":
        if len(tokens) != 3:
            raise CommandParseError("Usage: market <buy|sell> <qty>")
        side = _parse_side(tokens[1])
        qty = _parse_int(tokens[2], "quantity")
        trades = engine.submit_market(side, qty)
        return [trade.format() for trade in trades]

    if cmd == "peg":
        if len(tokens) != 4:
            raise CommandParseError("Usage: peg <bid|offer> <buy|sell> <qty>")
        reference = _parse_peg_reference(tokens[1])
        side = _parse_side(tokens[2])
        qty = _parse_int(tokens[3], "quantity")
        order, trades = engine.submit_peg(reference, side, qty)
        lines = [trade.format() for trade in trades]
        if order.qty > 0:
            lines.append(order.format_created())
        return lines

    if cmd == "cancel":
        if len(tokens) == 3 and tokens[1].lower() == "order":
            id_token = tokens[2]
        elif len(tokens) == 2:
            id_token = tokens[1]
        else:
            raise CommandParseError("Usage: cancel order <order_id>")
        order_id = _parse_int(id_token, "order_id")
        removed = engine.cancel_order(order_id)
        return ["Order cancelled"] if removed is not None else ["Order not found"]

    if cmd == "amend":
        args = tokens[2:] if len(tokens) >= 2 and tokens[1].lower() == "order" else tokens[1:]
        if len(args) != 3:
            raise CommandParseError(
                "Usage: amend <order_id> price <new_price> | "
                "amend <order_id> qty <new_qty> | amend <order_id> <new_price> <new_qty>"
            )
        order_id = _parse_int(args[0], "order_id")
        second = args[1].lower()
        if second == "price":
            order, trades = engine.amend_order(order_id, new_price=args[2])
        elif second == "qty":
            order, trades = engine.amend_order(order_id, new_qty=_parse_int(args[2], "quantity"))
        else:
            order, trades = engine.amend_order(
                order_id,
                new_price=args[1],
                new_qty=_parse_int(args[2], "quantity"),
            )
        lines = [trade.format() for trade in trades]
        if order.qty > 0 and order.price is not None:
            lines.append(
                f"Order amended: {order.side.value} {order.qty} "
                f"@ {format_price(order.price)} {order.order_id}"
            )
        return lines

    raise CommandParseError(f"Unknown command: {raw_line.strip()!r}. Type 'help' for usage.")


def run_cli(
    input_stream: TextIO | None = None,
    output_stream: TextIO | None = None,
    engine: MatchingEngine | None = None,
    prompt: str = ">>> ",
) -> None:
    """Run the interactive REPL loop with graceful error and interrupt handling."""
    in_stream = input_stream if input_stream is not None else sys.stdin
    out_stream = output_stream if output_stream is not None else sys.stdout
    active_engine = engine if engine is not None else MatchingEngine()
    interactive = in_stream.isatty()

    while True:
        try:
            if interactive:
                out_stream.write(prompt)
                out_stream.flush()
            line = in_stream.readline()
        except (KeyboardInterrupt, EOFError):
            logger.info("CLI session interrupted by user")
            if interactive:
                out_stream.write("\n")
                out_stream.flush()
            break

        if not line:
            break

        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower() in {"exit", "quit"}:
            break

        try:
            outputs = execute_command(active_engine, stripped)
        except MatchingEngineError as exc:
            logger.warning("Command failed (%s): %s", stripped, exc)
            out_stream.write(f"Error: {exc}\n")
            out_stream.flush()
            continue
        except Exception:
            logger.exception("Unexpected error while executing command: %s", stripped)
            out_stream.write("Error: an unexpected error occurred. Check logs for details.\n")
            out_stream.flush()
            continue

        for output in outputs:
            out_stream.write(f"{output}\n")
        out_stream.flush()


def main(argv: Sequence[str] | None = None) -> None:
    """Entrypoint for `python -m matching_engine` and the `matching-engine` script."""
    parser = argparse.ArgumentParser(
        prog="matching-engine",
        description="Interactive single-asset in-memory financial order matching engine.",
    )
    parser.add_argument(
        "--log-level",
        default="WARNING",
        type=str.upper,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity sent to stderr (default: WARNING).",
    )
    parsed = parser.parse_args(argv)
    configure_logging(level=parsed.log_level)
    run_cli()
