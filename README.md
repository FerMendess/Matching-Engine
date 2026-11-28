# Matching Engine

Simple single-asset, in-memory financial order matching engine implemented in Python with price-time (FIFO) priority.

## Features Implemented

- **Limit & Market Orders**: submit buy/sell limit orders and immediate-execution market orders.
- **Price-Time Priority (FIFO)**: best price executes first; ties at the same price level are filled strictly in arrival order.
- **Order Book Visualization**: formatted two-column table (`Ordens de Compra | Ordens de Venda`).
- **Order Cancellation**: O(1) lookup by order ID and automatic cleanup of empty price levels.
- **Order Amendment**: modify price, quantity, or both while enforcing market-standard priority rules.

## Design Decisions

- **Crossing Limit Orders (Immediate Execution)**: limit orders whose price crosses the opposite best price execute immediately at the resting (maker) order's price (providing price improvement to the incoming order). Any unfilled remainder rests in the book as a passive limit order. This matches standard exchange behavior (e.g., B3, NYSE, Nasdaq).
- **Exact Decimal Pricing**: all prices use Python's `Decimal` instead of binary `float` to avoid rounding errors on tick sizes such as `9.99`, `10.1`, and `10.5`.
- **Amendment Priority Rules**:
  - **Price change** or **quantity increase**: loses time priority (re-queued at the back of the target price level with a new monotonic timestamp, and matched immediately if crossing the spread).
  - **Quantity reduction at the same price**: preserves FIFO queue priority, as it does not disadvantage orders behind it.
- **Trade Aggregation per Price Level**: when an aggressive order consumes multiple resting orders at the same price level, the volume is aggregated into a single `Trade` at that price (`Trade, price: <price>, qty: <qty>`).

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

> The matching engine core and interactive CLI will be documented here as each module is implemented.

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
├── pyproject.toml                  # Project metadata, dependencies, and tool configs
├── src/matching_engine/
│   ├── __init__.py                 # Public package exports
│   ├── models.py                   # Domain types (Side, OrderType, Order, Trade, format_price)
│   ├── book.py                     # OrderBook (FIFO price levels, O(1) ID index, book formatter)
│   └── engine.py                   # MatchingEngine (limit, market, cancel, amend)
└── tests/
    ├── test_smoke.py               # Package smoke test
    ├── test_book.py                # OrderBook and domain model unit tests
    ├── test_engine.py              # Core limit/market matching tests
    └── test_cancel_amend.py        # Cancel and amend priority tests
```
