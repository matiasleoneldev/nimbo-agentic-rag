# Tasks

Unless a task says otherwise, verify the backend tasks with `poetry run ruff format . ; poetry run ruff check . ; poetry run mypy . ; poetry run pytest` in `backend/`, with `docker compose up -d db` running. Tasks marked **manual** call LangSmith (and OpenAI where they say so). The author runs them, and they never go into pytest.

This change has no spec deltas (`skip_specs: true`). The golden set is eval tooling, so no spec scenario traces to it.

## 1. Spike (before any code change)

- [ ] 1.1 **Manual spike**: write a throwaway script in the scratchpad, not committed. Check the following on `langsmith` 0.14.4 and record the results under a new `## Spike findings` in design.md, one line per check.
  - (a) `create_feedback_config` creates a categorical key with four categories and a freeform key, and calling it again with the same config does not fail.
  - (b) `create_annotation_queue` with `rubric_items` builds a queue whose rubric shows those keys in the UI.
  - (c) An echo experiment (decision 1) over 3 real rows, from the source experiments, is added with `add_runs_to_annotation_queue`. In the queue view, the question, the expectation, the answer and the cited documents' text are readable, and no judge feedback is visible.
  - (d) Labels given in the UI are read back per run with `list_feedback`: key, score, value and comment.
  - (e) Whether `client.runs.query()` works on 0.14.4 to list an experiment's runs.
  - (f) A dataset example's outputs and metadata can be edited in the LangSmith UI, and the SDK reads the edited values back (design.md, decision 9).

  Afterwards, delete the probe queue, the probe dataset and the probe feedback configs, if the SDK allows it; otherwise use probe-only names. If (a), (b), (c), (d) or (f) fails, stop and revise proposal.md and design.md before group 2.

## 2. Judge prompt version

- [ ] 2.1 In `backend/evals/run_evals.py`, move the judge prompt's fixed text into `JUDGE_PROMPT` and add `JUDGE_PROMPT_VERSION` (design.md, decision 5). Add `prompt_version` to the `judge` metadata. Verify with the full backend gate. Also verify by rendering the prompt for one conversation row with cited documents and one small-talk row, before and after the change (a throwaway comparison, no OpenAI call): both prompts must match character for character.
- [ ] 2.2 In the eval section of `README.md`, say that the experiment metadata records the judge's prompt version. Verify that it names `JUDGE_PROMPT_VERSION`.

## 3. Golden set commands and labeling guide

- [ ] 3.1 Write `backend/evals/LABELING.md` (decision 6). It holds the dated rules of proposal.md; the use of the note, not applicable and unsure; the "same information as the judge" rule, including `unsure` plus a note when an earlier answer would be needed; how to fix a label after a check (design.md, decision 9); and the recheck procedure, with an empty "Rechecks" log. Verify that every labeling decision in proposal.md has its own rule.
- [ ] 3.2 In `backend/evals/judge_golden.py`, add the label comparison used by `check` (decision 3) as a pure function, and write `tests/test_judge_golden.py`, with `test_not_applicable_and_unsure_labels_are_not_counted`, `test_false_pass_and_false_fail_are_told_apart` and `test_criterion_skipped_by_the_judge_is_not_counted`. Verify with the full backend gate.
- [ ] 3.3 Add the commands `queue --runs`, `queue --recheck`, `export` and `check` (decisions 1 to 3), using the spike's findings for listing runs and reading feedback. Verify with the full backend gate, and **manually** with a run-id file of 2 rows:
  - `queue` creates 2 examples and 2 echo runs in `judge-golden`. Run again, it adds nothing.
  - After both rows are labeled in the UI, `export` writes their outputs. Run again, it leaves them unchanged.
  - `check --model gpt-6-luna --effort none` prints the per-criterion counts (2 OpenAI calls).
  - `queue --recheck 1` adds one echo run to `judge-golden-recheck`. After it is labeled, `export` prints the self-agreement.

  Then delete the 2 test examples and the items in both queues, so the golden set starts empty.
- [ ] 3.4 In the eval section of `README.md`, describe the golden set: what it measures, the four commands, the labeling guide, and the rule that a change to the judge's model, effort, prompt or `Verdict` is checked against it before it is adopted, with an acceptance rule that the change writes before running the check. Verify that the commands it shows match the `judge_golden` argument parser.

## 4. Building and labeling the golden set

- [ ] 4.1 **Manual**: run the throwaway selection script of decision 4 and run `queue --runs` with its file. Record under a new `## Golden set` section in design.md the number of rows per group (a, b, c), the duplicates dropped and the echo experiment's name. Verify that the queue holds that many items and that no OpenAI call was made.
- [ ] 4.2 **Manual**: label every row in `judge-golden`, blind, following `LABELING.md`. Add a rule to the guide before labeling each new kind of hard case. Then run `export`. Verify that `export` reports no unfinished row, and record under `## Golden set` the label counts per criterion (pass, fail, n/a, unsure) and the rules added to the guide.

## 5. Reference check of the current judge

- [ ] 5.1 **Manual**: run `check` with the current judge (`gpt-6-luna`, `none`). Record under `## Golden set`, per criterion and per group:
  - the agreement, the false passes and false fails, and the `grounded` false passes;
  - the experiment name and the prompt version;
  - every disagreement, marked as a judge miss or as a label to fix.

  Fix each wrong label on its example, as in design.md, decision 9, run `check` again, and record both runs and the fixed examples. The second run is the reference, not a gate (proposal.md). Verify that the counts add up to the labeled rows, and that the second run reports the `relabeled_after_check` examples apart.
