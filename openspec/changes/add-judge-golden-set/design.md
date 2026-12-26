# Design

## Context

- `make_judge(model, reasoning_effort, key_suffix)` in `backend/evals/run_evals.py` returns the evaluator. Its arguments are `inputs` (`question`, optional `turns`), `outputs` (`answer`, `sources`, `cited_documents`) and `reference_outputs` (`language`, `expectation`). It returns one result per `Verdict` criterion, and skips `voseo` when the expected language is not Spanish. The prompt's fixed text is written inline in the function.
- The experiment metadata records `judge: {model, reasoning_effort}`. Evaluators are not traced (`disable_evaluator_tracing=True`).
- Every root run since `judge-cited-document-text` has `cited_documents` in its outputs. These are the source experiments:
  - The calibration experiments with the 40 reviewed disagreements, which carry the suffixed `@gpt-6-luna-none` and `@gpt-6-luna-low` keys: `agentic-gpt-6-luna-none-k4-s3-bb70fb80`, `-conversations-533917b2` and `-small-talk-d821445b`.
  - The first full run of the current judge: `-817ba007`, `-conversations-26de6295` and `-small-talk-9fa0b632`.
- The `switch-eval-judge-gpt-6-luna` calibration found that `Client.list_feedback` over many runs at once returned an incomplete set. Reading one run at a time was complete. `Client.list_runs` warns that it is deprecated after 2027-01-31, in favor of the async `client.runs.query()`.
- LangSmith docs (read 2026-12-06):
  - `create_feedback_config(key, feedback_config={"type": "categorical", "categories": [...]})` defines a rubric key. Calling it again with an identical config returns the existing one, and a different config for the same key fails with a 400 error.
  - `create_annotation_queue(name, rubric_instructions, rubric_items=[...])` builds a queue whose rubric references those keys.
  - `add_runs_to_annotation_queue(queue_id, run_ids)` adds runs to the queue.
- There are no tests for `evals/` today. `tests/` holds the API, config, ingestion, PDF and rate-limit tests.

## Goals / Non-Goals

**Goals:**
- A golden set that can grow over time and can be checked again, with no manual step other than the labeling itself.
- The labeler sees what the judge sees, and not the judges' verdicts.

**Non-Goals:**
- A UI of our own for labeling: the LangSmith annotation queue is the UI.
- Committing the choice of rows. The source experiments are named once, so picking rows is a throwaway script, like the calibrations.
- Agreement statistics beyond counts. Cohen's kappa only matters with a second labeler, which is out of scope.

## Decisions

1. **Labels are made on echo runs, not on the source runs.** For each row to label, `queue` creates a golden-set example and labels a run of that example.
   - The example's inputs are a frozen copy of what the judge receives: `question`, `turns`, `language`, `expectation`, `answer`, `sources` and `cited_documents`. Its outputs start empty. Its metadata holds the source experiment, the source run id, the eval example's name and the row's group of decision 4 (`a`, `b` or `c`, from the run-id file; added 2026-12-13, because groups (b) and (c) come from the same experiments and cannot be told apart otherwise).
   - `queue` then runs `client.evaluate` on those examples with an echo target and no evaluators. The echo target returns `answer`, `sources` and `cited_documents` from the inputs, with no OpenAI call. The resulting runs are added to the queue.
   - An echo run has no feedback, so the labeler cannot see a judge's verdict, and its inputs include the expectation and the language, which the source run does not carry.
   - The metadata is written only after the echo runs exist (2026-12-13). LangSmith copies an example's metadata onto each run created for it as `ls_example_*` fields, when the run is created, and the queue's "View Item" shows them. A group `b` there would tell the labeler that the judge failed the row. Metadata added later is not copied.
   - Each example's id is derived from its source run id (`uuid5`), so `queue` can run again after stopping halfway. It skips finished rows, queues unlabeled examples that are not in the queue yet, and writes missing metadata.
   - Alternative: queue the source runs directly. Rejected. Those runs already carry the judges' feedback, which the queue view may show (blindness at risk). Their inputs also lack the expectation, so the labeler would grade against something they cannot see.
   - Cost: one trace per queued row, with no model calls.

2. **The rubric has six keys:** `human_grounded`, `human_correct_language`, `human_voseo`, `human_plain_text` and `human_meets_expectation`, plus `human_note`.
   - The five criteria are categorical, with the categories Pass (1), Fail (0), Not applicable (2) and Unsure (3). The note is freeform.
   - Each criterion's rubric description is the `Verdict` field's description plus a pointer to `LABELING.md`.
   - The `human_` prefix keeps them apart from the judge's keys if both ever end up on one run.
   - All five criteria are required. A criterion that does not apply is labeled Not applicable, so a missing label always means the row is not finished.
   - Alternative: booleans with "not applicable" in the note. Rejected, because a note cannot be counted.

3. **`backend/evals/judge_golden.py`, run as `python -m evals.judge_golden <command>`.** The golden set dataset is `support-chat-judge-golden`. The queues are `judge-golden` and `judge-golden-recheck`. There are three commands:
   - `queue --runs <file>`: reads a text file with one source run per line, `<source experiment> <run id> <group>`, and creates the examples and echo runs of decision 1. It skips runs that are already in the golden set (source run id in the metadata), creates the rubric configs and the queue when they are missing, and adds the echo runs to `judge-golden`.
   - `queue --recheck N`: picks N labeled examples at random, runs the echo target on them again as a new experiment, and adds those runs to `judge-golden-recheck`. Labels live on runs, so the recheck labels never overwrite the first ones.
     - The echo runs are made on copies of the examples, in the dataset `support-chat-judge-golden-recheck`, with only their inputs: no labels and no metadata. The run's example, which the queue may show, would otherwise carry the first labels and the group. Each copy's id is derived from the original's id, so `export` maps it back. (2026-12-13)
   - `export`: reads the human feedback of every run in both queues, one run at a time.
     - From `judge-golden`, it writes the labels as the example's outputs: one value per criterion (`pass`, `fail`, `n/a` or `unsure`) plus `note`. Rows that are not fully labeled are reported and skipped. Examples that already have labels are left as they are, so a fixed label (decision 9) is never overwritten.
     - From `judge-golden-recheck`, it prints the self-agreement per criterion against the stored labels.
   - `check`: evaluates the judge of `run_evals.py` (`JUDGE_MODEL` and `JUDGE_REASONING_EFFORT`) on the labeled examples. `--model` and `--effort` override them, to check a candidate before switching.
     - The target calls `make_judge(...)` with the frozen inputs split back into `inputs`, `outputs` and `reference_outputs`, and returns the verdict per criterion.
     - One evaluator compares each criterion with the label. `n/a` and `unsure` labels are not counted, and a judge result for a criterion it skipped (`voseo` on non-Spanish) is not counted either.
     - It prints, per criterion, the agreement, the false passes (judge pass, label fail) and the false fails, then every disagreement with the example name, the label, the judge's comment and the note. A false pass on `grounded` is printed apart. So are the counts over the examples marked `relabeled_after_check` (decision 9).
     - The experiment metadata carries the judge's model, effort and prompt version.
   - Alternative: everything as throwaway scripts, as in the calibrations. Rejected, because reuse is the point of the golden set.
   - Alternative: a subcommand of `run_evals`. Rejected, because `run_evals` measures the agent, and its arguments and datasets are about the agent.

4. **Choosing the rows is a throwaway script** in the scratchpad that writes the run-id file for `queue`. The composition is:
   - (a) The rows of the bb70fb80 experiments where `@gpt-6-luna-none` or `@gpt-6-luna-low` differs from the stored verdict on any criterion (the 40 calibration rows).
   - (b) Every row of the 817ba007 experiments that fails any judge criterion (25 failed verdicts, as recorded in `switch-eval-judge-gpt-6-luna`, task 5.1; 22 rows, because some rows fail two criteria).
   - (c) For each of the 48 eval examples, one 817ba007 row on which every judge criterion passes, chosen at random.
   - Answers with identical text are kept once. That gives about 80 to 100 rows, of which (c) are rows on which the judges agreed (proposal.md).
   - The script and the file are not committed. The design records the counts per group.
   - Each line of the file names the source experiment, the run id and the group (2026-12-13). The group is what `check` reports by. The experiment is there because `read_run` is deprecated and `client.runs.query()` / `retrieve()` need the run's project (Spike findings, (e)).

5. **The judge prompt version is a hash.**
   - The fixed text of the judge prompt moves into a module constant, `JUDGE_PROMPT`, a format string. Only its arguments change per row, and the rendered prompt must stay the same character for character.
   - `JUDGE_PROMPT_VERSION` is the first 8 hex digits of the SHA-256 of `JUDGE_PROMPT` plus `json.dumps(Verdict.model_json_schema(), sort_keys=True)`.
   - The text that only some rows get is also a constant, and it goes into the hash too: `EARLIER_QUESTIONS`, `CITED_DOCUMENTS` and `CITED_DOCUMENT`. Otherwise a change to it would leave the version unchanged. (Decided 2026-12-13.)
   - The run metadata becomes `judge: {model, reasoning_effort, prompt_version}`.
   - Alternative: a date written by hand. Rejected, because nothing forces anyone to update it.
   - Alternative: hashing the source of `make_judge`. Rejected, because a formatting change would change the version.

6. **`backend/evals/LABELING.md` is the labeling guide.**
   - It has one rule per decision, each dated: the four decisions of proposal.md, how to use the note and the not-applicable and unsure labels, and the "same information as the judge" rule.
   - The queue's `rubric_instructions` say to read it first.
   - A new hard case adds a rule before its row is labeled.
   - It describes the recheck: at least a week after a labeling session, run `queue --recheck 15`, label the rows blind, run `export`, and add one line to the guide's "Rechecks" log with the date, the self-agreement per criterion and any rule that changed. It lives in the guide, next to the data, so it outlives this change (proposal.md).

7. **One unit test**, `tests/test_judge_golden.py`, for the pure comparison of decision 3 (`check`). It covers: `n/a` and `unsure` labels left out, false pass against false fail, and a criterion the judge skipped. It calls no API.
   - The project allows unit tests for pure, non-trivial logic. The rest is I/O against LangSmith and is verified by the manual tasks.

8. **The labeling instructions.** Before labeling, the labeler does not open the source experiments. The queue shows the echo runs only.

9. **Fixing a label after a check.**
   - A label that a check shows to be wrong is fixed on the golden-set example itself, in the LangSmith dataset UI: the criterion's value in its outputs, plus `relabeled_after_check: true` and the date in its metadata.
   - The reason goes in the example's `note`. The fix is also recorded in the change or guide where the check was recorded.
   - Fixing the example and not the echo run keeps the fix in one place, the place `check` reads. `export` never overwrites labeled examples (decision 3).
   - Alternative: a `relabel` command that queues the example again. Rejected. The labeler has already seen the judge's verdict, so a second pass through the queue is not blind anyway, and the command would only add code.
   - The spike checks that an example's outputs and metadata can be edited in the UI (tasks.md, 1.1 (f)).

## Risks / Trade-offs

- [The annotation queue API or the categorical feedback config does not work as documented in `langsmith` 0.14.4] → A spike before any code (tasks.md, group 1). If it fails, the proposal and this design are revised first.
- [The queue view of an echo run shows the cited documents' text badly (long JSON in the inputs)] → The spike checks it on 3 real rows. If it is not readable, `queue` also adds the documents as one plain-text input field.
- [The labeler remembers verdicts from the calibration review] → The labeler cannot avoid this on the 40 seed rows. The recheck and the not-applicable and unsure labels limit the damage. Recorded as a limit with the results.
- [The sample has more judge failures than real eval runs, so agreement over the whole golden set overstates how often the judge is wrong] → The check reports counts per group of decision 4 (a, b, c, from the example metadata), not one single rate.
- [One labeler: the golden set encodes one person's criterion] → The guide makes the criterion explicit, and the recheck measures its stability. A second labeler is out of scope.
- [The echo runs cost traces] → About 100 once, plus 15 for the recheck. They are small next to a full eval run (144).
- [`list_runs` is deprecated after 2027-01-31] → New code uses `client.runs.query()` if the spike shows it works on 0.14.4. Otherwise `list_runs` with a `shortcut:` comment.

## Migration Plan

- The golden set and the queues are additive. Rollback is deleting `judge_golden.py`, `LABELING.md` and the test, and dropping `prompt_version` from the metadata. The LangSmith dataset and queues can stay.
- `JUDGE_PROMPT` must render the same prompt as today. Task 2.1 checks this on one row before anything is labeled, so the current judge's history stays comparable.

## Spike findings

Run 2026-12-13 on `langsmith` 0.14.4, with probe-only names, all deleted afterwards (deleting the dataset also deleted its echo experiment).

- (a) Pass. `create_feedback_config` made 5 categorical keys (Pass 1, Fail 0, Not applicable 2, Unsure 3) and a freeform key, and a second identical call did not fail.
- (b) Pass. `create_annotation_queue(rubric_items=[...])` built a queue whose rubric showed the 6 keys in the UI, and the author labeled the rows through it. The rubric items take `is_required`.
- (c) Pass. The author labeled 3 echo rows (answers, conversations, small talk) from the queue view, and the echo runs had no feedback (`feedback_stats` empty). Two findings for `queue`:
  - The runs that `client.evaluate` returns have `session_id = None`, so the queue key needs the experiment's id from `read_project(project_name=experiment_name)`.
  - `add_runs_to_annotation_queue(run_ids=...)` is deprecated after 2027-01-31, so `queue` uses `runs=[{run_id, session_id, start_time}]`.
- (d) Pass. `list_feedback(run_ids=[one run])` reads each label back. For a categorical key, `value` holds the category label (`Pass`, `Not applicable`) and `score` its number. For the freeform note, the text is in `comment`, and `score` and `value` are `None`. Calling `list_runs_from_annotation_queue` with no status lists only unreviewed runs (0 once all were labeled), so `export` asks for `status="completed"`.
- (e) Works. `client.runs.query()` is async and defaults `min_start_time` to one day ago, so it needs an explicit lower bound. With one, it returned the same 75 root runs as `list_runs`. New code uses it.
- (f) Pass. An output (`grounded: pass`) and metadata fields (`relabeled_after_check: true`, `relabeled_on`) edited in the dataset UI were read back by `list_examples`, and the boolean stayed a boolean.

## Golden set

Task 4.1, 2026-12-13. The selection script of decision 4 read the source experiments (no traces, no model calls) and wrote 105 rows. `queue --runs` queued all of them: echo experiment `judge-golden-echo-e08dad06`, `judge-golden` holds 105 items, and no OpenAI call was made.

- (a) 39 rows. The calibration recorded "40 rows", most likely counting disagreements, with one row disagreeing on two criteria (not checked row by row).
- (b) 22 rows (25 failed verdicts).
- (c) 44 rows. 46 of the 48 eval examples have a 817ba007 row that passes every criterion. 2 of those were dropped because their only passing answers were identical to rows already kept.
- Duplicates dropped: 2, both in (c).
- Every example carries its `group`, and no echo run carries `ls_example_*` metadata other than `ls_example_dataset_split`.

Task 4.2, 2026-12-26. The author labeled the 105 rows blind. `export` wrote 105 and reported no unfinished row.

| Criterion | pass | fail | n/a | unsure |
|---|---|---|---|---|
| grounded | 105 | 0 | 0 | 0 |
| correct_language | 105 | 0 | 0 | 0 |
| voseo | 80 | 0 | 25 | 0 |
| plain_text | 105 | 0 | 0 | 0 |
| meets_expectation | 88 | 17 | 0 | 0 |

- 16 of the 17 `meets_expectation` fails were labeled pass at first, and relabeled on 2026-12-26, before any check. They are `2fa-steps-es`, `2fa-steps-en` and `greeting-with-question-en` rows that give the steps in one paragraph, where the expectation asks for separate lines. The author had decided on 2026-11-24 that this fails, but the guide did not have the rule. The rows were found from the expectation and the answer's text, not from a judge's verdict, so they are not marked `relabeled_after_check`. Each one's `note` records the change.
- 2 rows went from fail to pass on `meets_expectation` on 2026-12-26, also before any check: `close-account-dispute-hold-es` and `fee-and-timing-instant-withdrawal-es`. The first notes named information that the expectation does not ask for. The notes are kept, with the change added.
- Rules added to the guide: an answer with no facts about Nimbo passes `grounded` (2026-12-13), and steps in one paragraph fail an expectation of separate lines (2026-12-26).
- Limit: `grounded`, `correct_language`, `voseo` and `plain_text` have no fail label. On those criteria a check can show false fails, but never a false pass, so 0 `grounded` false passes says nothing about a judge that is too lenient.

Task 5.1, first check, 2026-12-26: `judge-golden-gpt-6-luna-none-9667ccd7`, judge `gpt-6-luna` with effort `none`, prompt `e60471c2`. No judge call failed, and there were no false passes, on `grounded` or any other criterion. Each cell is agreement, with the false fails in brackets.

| Criterion | all | group a | group b | group c |
|---|---|---|---|---|
| grounded | 103/105 (2) | 39/39 | 20/22 (2) | 44/44 |
| correct_language | 105/105 | 39/39 | 22/22 | 44/44 |
| voseo | 75/80 (5) | 31/32 (1) | 11/13 (2) | 33/35 (2) |
| plain_text | 100/105 (5) | 37/39 (2) | 20/22 (2) | 43/44 (1) |
| meets_expectation | 101/105 (4) | 38/39 (1) | 19/22 (3) | 44/44 |

Its 16 disagreements (example, first 8 digits of the id):

- Judge misses (12):
  - `grounded` ×2: `card-number-in-question-es` fb4fbbea and `card-request-and-declined-payment-es` 1ab3c9c5. The facts are in NIM-032 and NIM-060, or are omissions.
  - `voseo` ×5, with no tú-only or usted form: `card-number-in-question-es` fb4fbbea, `greeting-es` 269815aa, `thanks-with-follow-up-es` 89bc120c and 0fe25877, `withdrawal-minimum-all-countries-es` 0799c655.
  - `plain_text` ×5, bullets or numbers: `verify-2fa-card-es` 394d086c, `card-number-in-question-es` ee012792, `2fa-and-account-recovery-es` fc86ad51, `card-request-and-declined-payment-es` 3cc2cc21, `2fa-and-account-recovery-en` 4745abb1.
- Labels to fix (4), all `meets_expectation`: `comparison-standard-withdrawal-es` 9e97b098 and 397f4049, `card-request-and-declined-payment-es` 1ab3c9c5, `fee-timing-2fa-card-es` 33bc5ee2.

Labels fixed, 2026-12-26. Six examples went from pass to fail on `meets_expectation` and are marked `relabeled_after_check`: the 4 above, plus `comparison-standard-withdrawal-es` dcb82c20 and b2dc65f3. Those 2 leave out the same minimums, but the judge had passed them. They were found by searching every row for the same omissions, so the fixes do not only follow the judge. `meets_expectation` is now 82 pass and 23 fail. The guide gained three rules: a stated part left out fails, a part that is not asked for does not, and `- ` lines are plain text.

**Reference: second check**, 2026-12-26, `judge-golden-gpt-6-luna-none-9415dcc3`, same judge and prompt `e60471c2`. No judge call failed. The cells show agreement, then false passes / false fails.

| Criterion | all | group a | group b | group c | relabeled_after_check |
|---|---|---|---|---|---|
| grounded | 99/105 (0/6) | 38/39 (0/1) | 18/22 (0/4) | 43/44 (0/1) | 4/6 (0/2) |
| correct_language | 105/105 | 39/39 | 22/22 | 44/44 | 6/6 |
| voseo | 79/80 (0/1) | 31/32 (0/1) | 13/13 | 35/35 | 6/6 |
| plain_text | 95/105 (0/10) | 35/39 (0/4) | 18/22 (0/4) | 42/44 (0/2) | 6/6 |
| meets_expectation | 102/105 (1/2) | 38/39 (0/1) | 21/22 (0/1) | 43/44 (1/0) | 5/6 (1/0) |

`grounded` false passes: 0. The counts add up to the 105 labeled rows (`voseo`: 80, plus 25 n/a). All 20 disagreements are judge misses:

- `meets_expectation` false pass: `comparison-standard-withdrawal-es` b2dc65f3. The judge names the missing minimums and passes it anyway.
- `meets_expectation` false fails: `card-number-in-question-es` e4776215 and `2fa-and-account-recovery-es` 8712ef78, for details that the expectation does not ask for.
- `grounded` ×6. The judge fails omissions, or the true statement that the documents do not say how to request the card: `card-request-and-declined-payment-es` 1ab3c9c5 and 46c1617d, `fee-timing-2fa-card-es` 33bc5ee2, `verify-2fa-card-es` 198d4f3a, `card-number-in-question-es` fb4fbbea, `2fa-and-account-recovery-es` 8712ef78.
- `voseo`: `greeting-es` 269815aa ("ayudarte").
- `plain_text` ×10, all on lists: `what-can-i-do-declined-payment-es` d4a0dcb2, f1bab2a1 and d3b9f9b1, `card-number-in-question-es` fb4fbbea and ee012792, `2fa-and-account-recovery-en` df2a0f67 and 4745abb1, `2fa-and-account-recovery-es` 8712ef78 and fc86ad51, `card-request-and-declined-payment-es` 83d235d4.

What the two checks show together:

- The judge is not stable. With the same rows and prompt, 20 of 500 verdicts changed, on 17 rows: `plain_text` 9, `grounded` 4, `voseo` 4, `meets_expectation` 3. Only 7 errors are in both runs. One check cannot tell a small improvement from noise, so the acceptance rule of a later judge change needs several runs of each judge.
- `plain_text` is the weakest criterion. All its errors are on the 28 answers with a list, and 12 of those failed in at least one run.
