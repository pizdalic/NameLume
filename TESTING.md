# Verify before deployment

On the project archive, run `python -m pip install -r requirements-dev.txt` and
`python -m pytest -q`. The release test run passed **221 tests** locally under
CPython 3.12.16 on Linux. Tests cover the 19 predicted colors, signed wrapping,
validator, tri-state filters, masks and positional matching, the Telegram
router with a fake transport, cards and palettes, SQLite migration and backup,
per-user isolation, real search subprocesses, cancellation, continuation, and
admin permission checks. API serialization used the actual pinned aiogram
library; no Telegram account or token was used.

Run `python benchmark.py` to reproduce `BENCHMARK.json`. Long-polling latency
is excluded from this engine benchmark. An additional one-off queue load test
with 2 actual workers and 24 simultaneous local users checked **227,835**
candidate slots and returned **12,000** matches in **918 ms** total; median
time-to-result was **467 ms**, including waiting and subprocess startup.
Actual VPS speed, Telegram network latency, installed Docker version and
mobile appearance need a smoke test after deployment.
