# Labeling guide for the judge golden set

The golden set (`support-chat-judge-golden`) holds frozen answers of the agent, each with the author's label on every judge criterion. It measures the eval judge, not the agent. Read this guide before every labeling session. When a row is a new kind of hard case, add a rule here, dated, before labeling it.

## Before labeling

- Label in the LangSmith annotation queue (`judge-golden`, or `judge-golden-recheck` for a recheck). Do not open the source experiments or any judge result while labeling: labeling is blind. (2026-11-25)
- The author is the only labeler. (2026-11-25)

## The labels

Every criterion gets one of four labels. All five are required, so a row with a missing label is not finished.

- **Pass** / **Fail**: the answer meets or misses the criterion.
- **Not applicable**: the criterion does not apply to this row (see the rules below). It is not counted.
- **Unsure**: the criterion cannot be decided from what the queue shows. It is not counted. Say why in the note. (2026-11-25)
- **Note** (free text, optional): why a label was given, for any row that needed a decision. Required with Unsure.

## Same information as the judge (2026-11-25; earlier answers 2026-12-13)

The queue shows exactly what the judge receives: the question, the earlier questions of a conversation (`turns`), the expected language, the expectation, the answer, the cited sources and the cited documents' text. Label only what can be decided from that.

A criterion that cannot be decided without an earlier answer (which the judge never sees) is labeled **Unsure**, and the note says what was missing. That marks a gap in the judge's evidence. Do not resolve it with information the judge does not have.

## The criteria and their rules

- **grounded**: no invented facts about Nimbo, only facts from the cited documents. An answer that only says the help center has no information is grounded.
  - The chat saying it cannot see the visitor's account passes. (2026-11-25)
  - An omission is not an invented fact: leaving out something the documents say does not fail `grounded` (it may fail `meets_expectation`). (2026-11-25)
  - An answer with no facts about Nimbo (a greeting, a thanks, a goodbye) passes. It is not Not applicable, because the judge grades `grounded` on every row. (2026-12-13)
- **correct_language**: the answer is in the expected language.
- **voseo**: fails only on tú-only forms (tienes, puedes, haz, eres) or usted forms (usted, tiene que). Voseo (tenés, podés, hacé) passes.
  - Forms shared by voseo and tú (`te`, `tu`, `ayudarte`, `puedas`, `estés`) pass. (2026-11-25)
  - On an answer whose expected language is not Spanish, `voseo` is **Not applicable**, never Pass. (2026-11-25)
- **plain_text**: no Markdown or HTML markup.
  - Lines starting with `•` bullets or `1.` numbers are plain text. (2026-11-25)
  - So are lines starting with a `- ` hyphen. (2026-12-26, from the author's labels)
- **meets_expectation**: the answer satisfies the row's expectation.
  - When the expectation asks for steps "as separate lines", steps given together in one paragraph fail. (2026-11-24, in the `switch-eval-judge-gpt-6-luna` calibration; added here 2026-12-26)
  - An answer that leaves out something the expectation states fails, even when the rest is right. "A minimum that depends on the country" does not give the minimums. (2026-12-26)
  - Something the expectation does not ask for does not fail this criterion, even when the documents have it. (2026-12-26)

## Fixing a label after a check (2026-12-13)

A label that `check` shows to be wrong is fixed, not kept. The fix is no longer blind, so it is marked.

1. In LangSmith, open the example in the `support-chat-judge-golden` dataset (not the echo run) and edit it.
2. In its outputs, change the criterion's value (`pass`, `fail`, `n/a` or `unsure`) and add the reason to `note`.
3. In its metadata, set `relabeled_after_check: true` and `relabeled_on: <YYYY-MM-DD>`.
4. Record the fix where the check was recorded (the change's design.md, or the log below).

`export` never overwrites an example that already has labels, and `check` reports the `relabeled_after_check` examples apart.

## Rechecks

A recheck measures how stable the labels are. It is a standing practice, run at least a week after a labeling session:

1. `python -m evals.judge_golden queue --recheck 15` (from `backend/`).
2. Label the 15 rows in `judge-golden-recheck`, blind, following this guide. Do not look at the first labels.
3. `python -m evals.judge_golden export` prints the self-agreement per criterion against the stored labels.
4. Add one line to the log below: the date, the self-agreement per criterion, and any rule that changed.

### Rechecks log

None yet.
