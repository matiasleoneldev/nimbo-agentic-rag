# Design

## Context

See proposal.md for the motivation. Facts that shape the approach, checked on 2026-12-27:

- Affected calls, all in `backend/evals/judge_golden.py`: `add_runs_to_annotation_queue` in `_queue_echo_runs`, and `list_runs_from_annotation_queue` in `_queue_echo_runs`, `_queued_examples` and `export`. Reading runs already uses `client.runs.query()`.
- `client.evaluate(target, data=...)`, as both eval scripts call it, does not reach `list_runs` in 0.14.4. Only evaluating an existing experiment or comparing experiments does.
- `list_annotation_queues`, `create_annotation_queue`, `create_feedback_config`, `list_feedback`, `read_project` and the dataset and example methods are not in the migration guide's list of deprecated methods.
- The new API differs from the old one ([migration guide](https://docs.langchain.com/langsmith/smithdb-sdk-migration-feedback)):

| | Old | New (`client.annotation_queues.items`) |
|---|---|---|
| Calls | sync | async only |
| Add | any number of runs | at most 100 items per call |
| List | full runs | keys only: `run_id`, `project_id`, `start_time` |
| Status | optional, `needs_my_review` when omitted | required |
| Reviewed | `completed` | `archived` |

- No release notes were found for the SDK versions after 0.14.9. The types used here were read in the installed 0.18.3 (2026-12-28).

## Goals / Non-Goals

**Goals:**
- The same run-to-example mapping as today, shown on the real queue.

**Non-Goals:**
- Turning the script async, or a wrapper around the LangSmith client.

## Decisions

1. **One helper reads a queue.** `_queue_items(client, queue_id, status)` returns run id → example id. In a single `asyncio.run`, it lists the `RUN` items of the status and then reads `ID` and `REFERENCE_EXAMPLE_ID` with one `client.runs.query()` over the items' `project_id`s and run ids. `min_start_time` is the earliest item `start_time`, because the default is one day ago. With no items it returns empty without querying. All the reads in the table's "List" row go through it.
   - Alternative: `runs.retrieve` per item. Rejected: about 105 requests instead of a couple, and its name differs between SDK versions (`retrieve_v2` in 0.14.4).
2. **Ids are converted to `UUID` in the helper.** The new models return strings, while the examples are keyed by `UUID`. A missed conversion would match nothing without an error, and `_query_runs` returns `Any`, so mypy would not catch it.
3. **Statuses.** Unreviewed is `open`, which 0.18.3 has and 0.14.4 did not: every open item in the queue, whoever it waits on. Reviewed is `archived`. `_queued_examples` reads both, and the final count in `_queue_echo_runs` reads `open`.
   - Alternative: `needs_my_review` plus `needs_others_review`, as first planned. Both depend on whose API key makes the call, and they need two reads. (Changed 2026-12-28.)
4. **Adding in batches.** `itertools.batched(..., 100)`. The golden set was queued with 105 runs in one call, which the new API would reject. If a later batch fails, running `queue --runs` again queues only the missing examples, as today.
5. **Retention stays as it is.** `extend_trace_retention` is not passed. It defaults to false in both APIs, so the billing does not change.
6. **A run that cannot be read** maps to `None`. `export` counts it as unfinished and prints its run id. `_queued_examples` ignores it, so `queue --runs` queues its example again if it is still unlabeled: without its run, the old item cannot be labeled.
7. **Lock-only upgrade.** `poetry update langsmith` moves only `langsmith` and adds `meteorjson` (confirmed with `--dry-run`). `langsmith` stays a transitive dependency of `langchain-core`, whose range (`<1.0.0`) allows 0.18.3. `meteorjson` is required by the new SDK, not chosen here.

## Risks / Trade-offs

- [A wrong status or id mapping makes `export` skip labels silently] → Task 1.1 saves the old API's reads of the real queues, and 2.2 compares the new ones against them.
- [The old endpoints stop answering before the comparison] → Do 1.1 before 2027-01-11.
- [Repeated `asyncio.run` on one client fails after the upgrade, on Windows] → `_query_runs` already does it on 0.14.4. Task 2.3 exercises it on 0.18.3.
- [The upgrade changes tracing or evals] → Task 1.2 checks a chat trace and a small eval run. The changelog says that `create_feedback` now raises for a score outside its feedback config, so that task also checks that every metric is stored.
- [Some echo runs are no longer retrievable] → Decision 6. Labels already exported live on the examples and are not affected.

## Migration Plan

Upgrade, then migrate, in one pull request. Rollback is reverting it, which only helps while the old endpoints answer. No stored data changes format.

## Results

2026-12-28:

- 1.1: on 0.14.4, `judge-golden` had 105 reviewed runs and 0 unreviewed, and `judge-golden-recheck` was empty. `export` printed `0 written, 105 already labeled, 0 unfinished`. The first try got a 500 from the old endpoint for `status=completed`; the same request worked minutes later.
- 1.2: the lock moved only `langsmith` (0.14.4 to 0.18.3) and added `meteorjson` 3.13.0. The backend gate passed (63 tests).
- 2.2: `_queue_items` returned the same 105 run ids with the same examples, and the same empty reads elsewhere. No run was unreadable. `export` printed the same output as the baseline.
- 2.4: 101 existing echo runs went into a probe queue through `_add_to_queue`, in two calls, and the queue held 101. The probe queue was deleted.
- 1.2, tracing: the author's `.env` has `LANGSMITH_TRACING=false`, so the chat question was asked with it set to `true` for that process only. It answered 200 and its trace arrived with status `success`.
- 1.2, evals: one repetition of each dataset, in `agentic-gpt-6-luna-none-k4-s3-a3cd77fb` (25 runs), `...-conversations-4c8ae00d` (9) and `...-small-talk-dab0a59b` (14). The feedback stored per metric matches the printed counts in all three, `search_count` included. The scores are not a gate: they are one repetition.
- 2.3: `queue --runs` with 2 new runs added 2 examples and 2 items, and a second run queued nothing. After the author labeled them, `export` wrote 2 labels. `queue --recheck 1` added 1 item to `judge-golden-recheck`. The 3 items, the 2 examples and the recheck copy were deleted: the golden set has the same 105 examples and `judge-golden` the same 105 runs as the baseline. What remains is the empty dataset `support-chat-judge-golden-recheck`, which the next recheck uses, and the echo experiments. The recheck's self-agreement printout was not exercised on the new API, because no recheck row was labeled.
