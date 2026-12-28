# Proposal

## Why

LangSmith Cloud removes its v1 run endpoints on 2027-02-15 (moved from 2027-01-31), and its changelog warns that some calls start failing on weekdays from 2027-01-11. `judge_golden.py` still reads and fills its annotation queues through two of the methods being removed, so `queue` and `export` would stop working, and with them the golden set check that every judge change depends on.

## What Changes

- `judge_golden.py` uses the annotation queue items API instead of `add_runs_to_annotation_queue` and `list_runs_from_annotation_queue`. The commands, their arguments, the queues, the golden set and its labels stay the same. (Decided 2026-12-27.)
- The locked `langsmith` SDK goes from 0.14.4 to 0.18.3, the latest release on 2026-12-27. The replacement methods already exist in 0.14.4. The upgrade is included so the migration is written and checked once, against the current SDK. (Decided 2026-12-27.)
- `export` reports a queued run that LangSmith no longer returns as unfinished, by its run id. The new API lists only a run's keys, so such a run can now be in the queue without its example being known. (Decided 2026-12-27.)
- Out of scope (Decided 2026-12-27): the judge, its prompt, the labels and the labeling guide; `run_evals.py`, whose calls are not deprecated; other LangSmith features added since 0.14.4.

Target: finished before 2027-01-11, because the comparison between the old and new reads needs the old endpoints to answer.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. The golden set is offline eval tooling that no spec names, and no API, page or answer behavior changes. The change sets `skip_specs: true`, like `add-judge-golden-set`.

## Impact

- `backend/evals/judge_golden.py`: the queue reads and writes.
- `backend/poetry.lock`: `langsmith` 0.18.3 and `meteorjson`, a new transitive dependency of it. `pyproject.toml` does not change.
- The chatbot: no code change. It sends its traces through the same SDK, so the upgrade reaches it, and tracing is checked once after it. Sending traces is not part of the removal.
- Cost: up to 48 agent runs for the `run_evals` check (OpenAI and one trace each), plus a handful of traces for the queue checks.
