# Proposal

## Why

The eval judge was switched on 2026-11-24 after a calibration (`switch-eval-judge-gpt-6-luna`) in which the author reviewed only the 40 rows where the judges disagreed, while seeing the judges' verdicts, and the per-row marks were kept in a throwaway CSV. Nothing reusable is left. The next change to the judge model or to the `Verdict` wording would need the whole manual review again, and errors that the judges share are never seen. The known misses of the current judge (`grounded` failed on the chat's "cannot see your account" statement and on omissions) need a `Verdict` rewording, and that rewording cannot be validated without stored human labels. The planned guardrails change also needs a judge that can be trusted.

## What Changes

- A golden set for the judge: a LangSmith dataset whose examples are frozen answers of the agent, each with the author's verdict on every judge criterion. It measures the judge, not the agent, so it stays valid when the agent changes. (Decided 2026-11-25.)
- Labels are per criterion, using the five `Verdict` criteria: `grounded`, `correct_language`, `voseo`, `plain_text` and `meets_expectation`. Each label is pass, fail, not applicable or unsure. `voseo` on an answer that is not in Spanish is not applicable, never pass. Unsure labels are left out of the counts. (Decided 2026-11-25.)
- The labeler sees the same information as the judge: the question, the earlier questions of a conversation, the expected language, the expectation, the answer, the cited sources and the cited documents' text. The labeler labels what can be decided from that information. A criterion that cannot be decided without an earlier answer is labeled unsure, and the note says what was missing: a gap in the judge's evidence, not a label to resolve with more information than the judge has. (Decided 2026-11-25; the unsure label for this case decided 2026-12-13.)
- Labeling is blind: the judges' verdicts are not visible while labeling. (Decided 2026-11-25.)
- The author is the only labeler. A written labeling guide records every labeling decision, starting with those already taken: lines with `•` bullets or `1.` numbers are plain text; the chat saying it cannot see the account passes `grounded`; forms shared by voseo and tú (`te`, `ayudarte`, `puedas`) pass `voseo`; an omission is not an invented fact. A self-consistency recheck relabels about 15 labeled rows blind, at least a week after a labeling session, and records the agreement. (Decided 2026-11-25.) The recheck is a standing practice of the golden set, described in the guide and logged there. It is not a task of this change, so this change does not wait a week to close. (Decided 2026-12-13.)
- Labeling uses a LangSmith annotation queue, whose rubric holds the five criteria plus a free-text note. The labels are exported to the golden set. (Decided 2026-11-25.)
- About 80 to 100 rows, sampled from stored experiments, with no new agent runs. The sample includes the 40 rows reviewed in the calibration, every row that the current judge failed in its first full run, and rows on which the judges agreed, at least one per example. The 40 calibration rows are labeled again blind. Their earlier marks were made while seeing the judges' verdicts, and those marks were not kept per row. (Decided 2026-11-25; the exact composition in design.md, decision 4, decided 2026-12-13.)
- A committed command evaluates a judge against the golden set and reports, per criterion, the agreement with the human labels, the judge's false passes and false fails, and every disagreement. A false pass on `grounded` is reported apart. (Decided 2026-11-25.)
- Experiment metadata records a version of the judge prompt next to its model and effort, so a change in the prompt or in `Verdict` can be told apart in the results. (Decided 2026-11-25.)
- The first check of the current judge (`gpt-6-luna`, `none`) against the finished golden set is recorded as its reference. It is a measurement, not a gate. (Decided 2026-12-13.)
- A label that the check shows to be wrong is fixed, not kept. The fix is no longer blind, so the example is marked `relabeled_after_check` and the check reports those examples apart. (Decided 2026-12-13.)
- From then on, a change to the judge model, effort, prompt or `Verdict` is checked against the golden set before it is adopted, and the README says so. Each such change writes its own acceptance rule before running the check. This change sets no threshold, because it has no data to base one on until the reference check. (Decided 2026-12-13.)
- Out of scope (Decided 2026-11-25): changing the judge, its prompt or the `Verdict` criteria; a second labeler; labels on the agent's eval datasets; guardrails.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. The golden set and the judge check are offline eval tooling. No spec names the judge, and no API, page or answer behavior changes. The change sets `skip_specs: true`, like `switch-eval-judge-gpt-6-luna` and `judge-cited-document-text`.

## Impact

- `backend/evals/judge_golden.py` (new): commands to queue rows for labeling, export the labels and check a judge.
- `backend/evals/run_evals.py`: the judge's prompt version in the experiment metadata.
- `backend/evals/LABELING.md` (new): the labeling guide.
- `README.md`: the eval section describes the golden set, its commands and when to check a judge against it.
- LangSmith: a new dataset, two annotation queues and the feedback configs of the rubric.
- No new dependency: `langsmith` 0.14.4 is already installed and has annotation queues and feedback configs (to be confirmed by the spike).
- No app, API, page or database change.
- Cost: about 100 traces to queue the rows for labeling and about 15 more for each later recheck, with no OpenAI calls. Each check of a judge costs about 100 judge calls and about 100 traces.
- Time: the author's labeling, about one to two hours.
