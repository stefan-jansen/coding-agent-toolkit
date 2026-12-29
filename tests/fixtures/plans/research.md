# Plan: does rainfall improve the harvest forecast

One question, answered in one report.

Due: 2027-03-31
Project: Workflow sandbox

**Issue 1 - Rainfall data changes the harvest forecast or not**

Key: rainfall-value
Kind: research
Priority: p2

### Question

Does rainfall in spring lower the error of the harvest forecast, and in which orchards?

### Decision

If the error falls by more than a tenth, the next milestone adds rainfall to the forecast.
Otherwise the weather subscription ends in June.

### Context

Temperature is already in the forecast. Humidity was tried in May and changed nothing.

### Expected result

A report of two pages. Lower error in orchards without irrigation; the same error there
would refute it.

### Method

Harvest table version 7, 2015 to 2024; 2023 and 2024 are set aside. At most four variants.

### Scope

- May change: `analysis/rainfall/`
- Leave alone: the forecast and its data

### Acceptance criteria and tests

- The report states the change in error with its uncertainty for both groups of orchards.
  - `python analysis/rainfall/report.py`: a figure in the report that the data does not give.

### Decisions requiring approval

- Paid weather data: ask the coordinator; the free source is enough for a first answer.

### Review evidence

- Inspect: the main table, reproduced by the command, and the number of variants tried
- Risk: the subscription ends although rainfall matters
- Size: 200

## Plan review

By `gpt-6.3-astra` on 2026-12-29, full text in `review.md`.

1. The last issue names no command that fails without it: changed. It names one now.
2. An option that no request needs: not changed. The user asked for it on 2026-12-28.
