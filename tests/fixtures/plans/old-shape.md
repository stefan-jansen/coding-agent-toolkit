### Milestone: `0.3.0 — Borrow-rate model`

**Issue 1 — Data model and borrow-rate ingestion**

Files to touch:
- `src/roborun/backtest.py` or the existing module that defines `Backtest`, `BacktestConfig`, and dividend event ingestion.
- Any package export file that currently exposes public backtest event/config types, if needed for parity with dividend ingestion.
- `tests/test_borrow_costs.py`

Tests to add:
- Construct `BorrowRate(symbol, effective_date, annual_rate)` and verify `annual_rate=0.03` is treated as 3% per year by downstream rate selection.
- Verify `BacktestConfig.borrow_rate_default` defaults to `0.0`.
- Verify an existing backtest with no borrow-rate events and the default rate produces the same result as before borrow-rate support.
- Verify `Backtest.ingest_borrow_rates(events)` accepts an iterable of `BorrowRate` events in the same public shape as dividend ingestion.
- Verify the borrow-rate selection helper returns the most recent ingested event with `effective_date <= as_of`.
- Verify the selection helper falls back to `config.borrow_rate_default` when no applicable event exists.

Acceptance criteria satisfied:
- 1. `BorrowRate(symbol, effective_date, annual_rate)` dataclass exists and represents `annual_rate` as a fraction.
- 2. `BacktestConfig` exposes `borrow_rate_default: float = 0.0`, preserving existing behavior with no configured borrow rates.
- 3. `Backtest.ingest_borrow_rates(events: Iterable[BorrowRate])` exists and matches dividend ingestion shape.
- 6. Rate selection uses the most recent applicable ingested rate and otherwise falls back to `config.borrow_rate_default`.

**Issue 2 — Borrow-cost application, atomicity, and limitations**

Files to touch:
- `src/roborun/backtest.py` or the existing module that defines `Backtest`, positions, cash accounting, and dividend application.
- `tests/test_borrow_costs.py`
- `LIMITATIONS.md`

Tests to add:
- Verify `Backtest.apply_borrow_costs(as_of, mark_prices)` is a no-op for net long positions.
- Verify `Backtest.apply_borrow_costs(as_of, mark_prices)` is a no-op for net flat positions.
- Verify a net short position debits `cash` by `(annual_rate / 360) * abs(shares) * mark_price` at the default rate.
- Verify a net short position debits `cash` using an ingested symbol/date-specific rate.
- Verify multi-day accrual by calling `apply_borrow_costs` on multiple dates and asserting cumulative debits.
- Verify repeated calls for the same `as_of` double-debit cash.
- Verify missing mark price for any net short symbol raises `ValueError` before mutating `cash`.
- Verify most-recent-rate selection is exercised through `apply_borrow_costs`, including multiple effective dates for the same symbol.

Acceptance criteria satisfied:
- 4. `Backtest.apply_borrow_costs` debits `cash` for every net short symbol using a 360-day daily accrual.
- 5. `Backtest.apply_borrow_costs` is a no-op for net flat or net long positions.
- 6. Applied costs use the selected most recent applicable rate or the configured default.
- 7. Missing required mark prices raise `ValueError` before mutating `cash`.
- 8. Repeated calls for the same `as_of` double-debit cash.
- 9. `tests/test_borrow_costs.py` covers the required borrow-cost behaviors.
- 10. `LIMITATIONS.md` records the modeled daily 360-day borrow-rate cost and remaining gaps for hard-to-borrow tiers, rebates, and locates.
