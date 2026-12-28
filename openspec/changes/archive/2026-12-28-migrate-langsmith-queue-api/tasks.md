# Tasks

This change has no spec deltas (`skip_specs: true`), so no scenario traces to it. "Backend gate" means `poetry run ruff format . ; poetry run ruff check . ; poetry run mypy . ; poetry run pytest` in `backend/`, with `docker compose up -d db` running. Tasks marked **manual** call LangSmith (and OpenAI where they say so). The author runs them, and they never go into pytest.

## 1. Baseline and SDK upgrade

- [x] 1.1 **Manual**, before 2027-01-11 and before any other task: on `langsmith` 0.14.4, use a throwaway script in the scratchpad (not committed) to save run id → example id for `judge-golden` and `judge-golden-recheck`, per status (omitted and `completed`), read with `list_runs_from_annotation_queue`. Save the output of `export` too. Verify: the `judge-golden` ids add up to the 105 items recorded in the archived `add-judge-golden-set` design, or the difference is explained under a new `## Results` in design.md.
- [x] 1.2 In `backend/`, run `poetry update langsmith` (`poetry-2.2.1` on this machine). Verify: the `poetry.lock` diff only moves `langsmith` to 0.18.3 and adds `meteorjson`, and the backend gate passes. **Manual**: one chat question produces a trace in LangSmith, and one `run_evals` run with `--repetitions 1` (OpenAI, costs credits) stores every metric it prints as feedback. Record the experiment name under `## Results`.

## 2. Queue API migration

- [x] 2.1 In `backend/evals/judge_golden.py`, add `_queue_items` and use it in `_queue_echo_runs`, `_queued_examples` and `export`, and add runs with `annotation_queues.items.create` in batches of 100 (design.md, decisions 1 to 6). Update the comments that cite the old status behavior. Verify: the backend gate passes, and searching `backend/` source for `list_runs_from_annotation_queue` and `add_runs_to_annotation_queue` finds nothing.
- [x] 2.2 **Manual**: compare `_queue_items` with the baseline of 1.1 for both queues, reviewed and unreviewed. Verify: the same run ids and the same example per run; any run that can no longer be read is listed under `## Results`. Then run `export`. Verify: it writes 0 labels and prints the same counts and self-agreement as the baseline, except for the runs just listed.
- [x] 2.3 **Manual**: run `queue --runs` with a file of 2 runs that are not in the golden set. Verify: 2 examples and 2 items are added, and a second run queues nothing. Label both in the UI and run `export`. Verify: it writes 2 labels. Then run `queue --recheck 1`. Verify: `judge-golden-recheck` gains 1 item. Delete the 2 examples, the 3 items and the recheck copy (if this run created it) afterwards, so the golden set is unchanged.
- [x] 2.4 **Manual**: check batching without filling the real queue. With a throwaway script, add 101 existing echo runs to a probe queue through the same code path, then delete the probe queue. Verify: the queue holds 101 items.
