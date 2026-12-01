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


def _strip_prompt_prefix(raw_line: str) -> str:
    """Strip copy-pasted prompt prefixes like `>>> ` or `>> `."""
    cleaned = raw_line.strip()
    for prefix in (">>>", ">>"):
        if cleaned.startswith(prefix):
            return cleaned[len(prefix) :].strip()
    return cleaned


def _parse_amend_args(args: list[str]) -> tuple[int, str | None, int | None]:
    """Parse amend arguments supporting positional and key=value forms."""
    if not args:
        raise CommandParseError(
            "Usage: amend <order_id> price <new_price> | "
            "amend <order_id> qty <new_qty> | amend <order_id> <new_price> <new_qty>"
        )

    order_id = _parse_int(args[0], "order_id")
    rest = args[1:]

    if rest and all("=" in token for token in rest):
        new_price: str | None = None
        new_qty: int | None = None
        for token in rest:
            key, value = token.split("=", 1)
            key_lower = key.lower()
            if key_lower == "price" and value:
                new_price = value
            elif key_lower == "qty" and value:
                new_qty = _parse_int(value, "quantity")
            else:
                raise CommandParseError(
                    f"Invalid amend parameter {token!r}. Expected 'price=<p>' or 'qty=<q>'."
                )
        return order_id, new_price, new_qty

    if len(rest) != 2:
        raise CommandParseError(
            "Usage: amend <order_id> price <new_price> | "
            "amend <order_id> qty <new_qty> | amend <order_id> <new_price> <new_qty>"
        )

    second = rest[0].lower()
    if second == "price":
        return order_id, rest[1], None
    if second == "qty":
        return order_id, None, _parse_int(rest[1], "quantity")
    return order_id, rest[0], _parse_int(rest[1], "quantity")


def execute_command(engine: MatchingEngine, raw_line: str) -> list[str]:
    """Parse and execute a single CLI command, returning output lines."""
    tokens = _strip_prompt_prefix(raw_line).split()
    if not tokens:
        return []

    cmd = tokens[0].lower()

    if cmd in {"help", "?"}:
        return [HELP_TEXT]

    if (cmd == "print" and len(tokens) == 2 and tokens[1].lower() == "book") or (
        cmd == "book" and len(tokens) == 1
    ):
        return [engine.format_book()]

    if cmd == "limit":
        if len(tokens) != 4:
            raise CommandParseError("Usage: limit <buy|sell> <price> <qty>")
        side = _parse_side(tokens[1])
        price = tokens[2]
        qty = _parse_int(tokens[3], "quantity")
        order, trades = engine.submit_limit(side, price, qty)
        lines = [trade.format() for trade in trades]
        if order.qty > 0 and engine.book.get_order(order.order_id) is not None:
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
        if order.qty > 0 and engine.book.get_order(order.order_id) is not None:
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
        order_id, new_price, new_qty = _parse_amend_args(args)
        order, trades = engine.amend_order(order_id, new_price=new_price, new_qty=new_qty)
        lines = [trade.format() for trade in trades]
        if (
            order.qty > 0
            and order.price is not None
            and engine.book.get_order(order.order_id) is not None
        ):
            lines.append(
                f"Order amended: {order.side.value} {order.qty} "
                f"@ {format_price(order.price)} {order.order_id}"
            )
        return lines

    raise CommandParseError(f"Unknown command: {raw_line.strip()!r}. Type 'help' for usage.")


def _write_lines(out_stream: TextIO, lines: Sequence[str]) -> bool:
    """Write output lines safely, returning False if the output pipe is closed."""
    try:
        for line in lines:
            out_stream.write(f"{line}\n")
        out_stream.flush()
    except BrokenPipeError:
        logger.info("Output pipe closed while writing; exiting CLI cleanly")
        return False
    return True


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
                _write_lines(out_stream, [""])
            break
        except UnicodeDecodeError:
            logger.warning("Skipped undecodable input bytes")
            if not _write_lines(out_stream, ["Error: invalid text encoding in input."]):
                break
            continue
        except BrokenPipeError:
            logger.info("Output pipe closed; exiting CLI cleanly")
            break

        if not line:
            break

        stripped = _strip_prompt_prefix(line)
        if not stripped:
            continue
        if stripped.lower() in {"exit", "quit"}:
            break

        try:
            outputs = execute_command(active_engine, stripped)
        except MatchingEngineError as exc:
            logger.warning("Command failed (%s): %s", stripped, exc)
            if not _write_lines(out_stream, [f"Error: {exc}"]):
                break
            continue
        except Exception:
            logger.exception("Unexpected error while executing command: %s", stripped)
            if not _write_lines(
                out_stream,
                ["Error: an unexpected error occurred. Check logs for details."],
            ):
                break
            continue

        if outputs and not _write_lines(out_stream, outputs):
            break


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
