# Matching Engine

Simple in-memory financial order matching engine implemented in Python.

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
├── .github/workflows/ci.yml   # GitHub Actions CI (parallel quality & test jobs)
├── pyproject.toml             # Project metadata, dependencies, and tool configs
├── src/matching_engine/       # Application source code
└── tests/                     # Automated test suite
```
