# Matching Engine

Simple single-asset, in-memory financial order matching engine implemented in Python with price-time (FIFO) priority.

## Features

- **Limit & Market Orders**: submit buy/sell limit orders and immediate-execution market orders.
- **Price-Time Priority (FIFO)**: best price executes first; ties at the same price level are filled strictly in arrival order.
- **Order Book Visualization**: formatted two-column table (`Ordens de Compra | Ordens de Venda`).
- **Order Cancellation**: O(1) lookup by order ID and automatic cleanup of empty price levels.
- **Order Amendment**: modify price, quantity, or both while enforcing market-standard priority rules.
- **Pegged Orders (`peg bid` / `peg offer`)**: dynamically track the best non-pegged bid or offer price in real time.
- **Interactive CLI**: command-line interface supporting all order book operations (`python -m matching_engine`).
- **Domain Exceptions, Logging & Fallbacks**: typed exception hierarchy, non-finite price protection (`NaN`/`Infinity`), structured `logging` to `stderr` via `--log-level`, and graceful CLI error/interrupt recovery.

## Design Decisions

- **Crossing Limit Orders (Immediate Execution)**: limit orders whose price crosses the opposite best price execute immediately at the resting (maker) order's price (providing price improvement to the incoming order). Any unfilled remainder rests in the book as a passive limit order. This matches standard exchange behavior (e.g., B3, NYSE, Nasdaq).
- **Exact Decimal Pricing**: all prices use Python's `Decimal` instead of binary `float` to avoid rounding errors on tick sizes such as `9.99`, `10.1`, and `10.5`.
- **Amendment Priority Rules**:
  - **Price change** or **quantity increase**: loses time priority (re-queued at the back of the target price level with a new monotonic timestamp, and matched immediately if crossing the spread).
  - **Quantity reduction at the same price**: preserves FIFO queue priority, as it does not disadvantage orders behind it.
- **Pegged Order Rules**:
  - Reference prices are computed strictly from **non-pegged** orders to prevent circular self-reference when the top limit order is cancelled or filled.
  - When a new limit order improves the reference price, pegged orders re-price behind it (losing priority to the order that established the new level).
  - Submitting a pegged order with no reference price raises an error; if an active pegged order later loses all reference orders on its reference side, it is **automatically cancelled** so a price-follower never becomes a stale price-setter.
- **Trade Aggregation per Price Level**: when an aggressive order consumes multiple resting orders at the same price level, the volume is aggregated into a single `Trade` at that price (`Trade, price: <price>, qty: <qty>`).

## Algorithmic Complexity

Using only the Python standard library (insertion-ordered `dict` per price level + lazy-deletion `heapq` heaps + dedicated pegged-order index), where $P$ is the number of active price levels:

| Operation | Complexity | Implementation |
| :--- | :---: | :--- |
| Order lookup by ID (`get_order`) | $O(1)$ | Hash table (`_orders_by_id`) |
| Cancel / remove order (`remove_order`) | $O(1)$ | Insertion-ordered `dict[int, Order]` per price level |
| Fill oldest order (`remove_front_order`) | $O(1)$ | Front pop on insertion-ordered `dict` |
| Insert resting order (`add_order`) | $O(1)$ / $O(\log P)$ | $O(1)$ on existing price level; $O(\log P)$ on new level |
| Best bid / offer (`best_bid_price`, `best_offer_price`) | Amortized $O(1)$ | Lazy-deletion min/max heaps (`heapq`) |
| Best peg reference (`best_reference_price`) | Amortized $O(1)$ | Per-level non-pegged counters + reference heaps |
| Pegged repricing when no pegs are active | $O(1)$ | Dedicated `_pegged_by_id` index fast-path |

## Prerequisites

- Python 3.12+

## Setup

Create and activate a virtual environment, then install the package in editable mode with development dependencies:

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

## Usage

### Interactive CLI

Start the interactive session using either command:

```bash
python -m matching_engine
# or with verbose diagnostic logs on stderr
python -m matching_engine --log-level INFO
# or (after `pip install -e .`)
matching-engine
```

#### Supported Commands

```text
limit <buy|sell> <price> <qty>           Submit a limit order
market <buy|sell> <qty>                  Submit a market order
peg <bid|offer> <buy|sell> <qty>         Submit a pegged order
cancel order <order_id>                  Cancel a resting order
amend <order_id> price <new_price>       Amend a resting order's price
amend <order_id> qty <new_qty>           Amend a resting order's quantity
amend <order_id> <new_price> <new_qty>   Amend both price and quantity
print book                               Display the current order book
help                                     Show available commands
exit | quit                              Exit the session
```

#### Example Session

```text
>>> limit buy 10 200
Order created: buy 200 @ 10 1
>>> limit buy 9.99 100
Order created: buy 100 @ 9.99 2
>>> limit sell 10.5 100
Order created: sell 100 @ 10.5 3
>>> peg bid buy 150
Order created: buy 150 @ 10 4
>>> limit buy 10.1 300
Order created: buy 300 @ 10.1 5
>>> print book
Ordens de Compra  | Ordens de Venda
------------------|-----------------
300 @ 10.1        | 100 @ 10.5
150 @ 10.1        |
200 @ 10          |
100 @ 9.99        |
>>> market buy 50
Trade, price: 10.5, qty: 50
>>> cancel order 1
Order cancelled
```

### Python API

```python
from matching_engine import MatchingEngine, PegReference, Side

engine = MatchingEngine()

buy_order, _ = engine.submit_limit(Side.BUY, "10", 200)
engine.submit_limit(Side.SELL, "10.5", 100)
engine.submit_peg(PegReference.BID, Side.BUY, 150)

print(engine.format_book())

for trade in engine.submit_market(Side.BUY, 50):
    print(trade.format())
```

## Testing & Quality Checks

Run the exact same checks executed by GitHub Actions CI before committing:

```bash
# 1. Check code formatting (use `ruff format .` to auto-format)
ruff format --check .

# 2. Lint and essential security rules (Bandit via Ruff)
ruff check .

# 3. Static type checking (Mypy - strict mode)
mypy src tests

# 4. Static type checking (Pyrefly)
pyrefly check

# 5. Unit tests with coverage (minimum 80%)
pytest --cov=matching_engine --cov-report=term-missing --cov-fail-under=80
```

## Project Structure

```text
.
├── .github/workflows/ci.yml        # GitHub Actions CI (4 parallel quality & test jobs)
├── pyproject.toml                  # Project metadata, dependencies, CLI script, and tool configs
├── src/matching_engine/
│   ├── __init__.py                 # Public package exports and NullHandler setup
│   ├── __main__.py                 # `python -m matching_engine` entrypoint
│   ├── exceptions.py               # Domain exception hierarchy
│   ├── models.py                   # Domain types (Side, OrderType, PegReference, Order, Trade)
│   ├── book.py                     # OrderBook (O(1) FIFO levels, lazy-deletion heaps, book formatter)
│   ├── engine.py                   # MatchingEngine (limit, market, peg, cancel, amend, logging)
│   └── cli.py                      # Interactive CLI parser, REPL loop, and defensive fallbacks
└── tests/
    ├── test_smoke.py               # Package smoke test
    ├── test_book.py                # OrderBook and domain model unit tests
    ├── test_engine.py              # Core limit/market matching tests
    ├── test_cancel_amend.py        # Cancel and amend priority tests
    ├── test_pegged.py              # Pegged order tracking and auto-cancel tests
    ├── test_cli.py                 # End-to-end CLI integration tests
    ├── test_observability.py       # Exceptions, NaN/Inf guards, logging, and CLI fallback tests
    └── test_business_scenarios.py  # Multi-step business scenarios and high-volume tests
```
