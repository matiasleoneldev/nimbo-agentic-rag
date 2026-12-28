"""The judge golden set: `python -m evals.judge_golden <command>` (run from backend/).

Human labels per judge criterion on frozen agent answers, used to measure the eval judge.
The labeling rules are in evals/LABELING.md. Commands:

- `queue --runs <file>`: one source run per line, `<source experiment> <run id> <group>`.
  Copies each run into the golden set and queues an echo run of it in `judge-golden`
  (one trace per row, no OpenAI call). Runs already in the golden set are skipped.
- `queue --recheck N`: queues echo runs of blind copies of N labeled examples (dataset
  `support-chat-judge-golden-recheck`) in `judge-golden-recheck`.
- `export`: writes the finished labels of `judge-golden` to the examples (never overwriting
  labels) and prints the recheck's self-agreement.
- `check [--model M] [--effort E]`: runs a judge on the labeled examples (one OpenAI call
  each) and prints its agreement with the labels.
"""

import argparse
import asyncio
import random
import time
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime, timedelta
from itertools import batched
from pathlib import Path
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from dotenv import load_dotenv
from langsmith import Client
from langsmith.schemas import Example, FeedbackCategory

from evals.run_evals import (
    JUDGE_MODEL,
    JUDGE_PROMPT_VERSION,
    JUDGE_REASONING_EFFORT,
    Verdict,
    make_judge,
)
from nimbo.config import ENV_FILE

DATASET = "support-chat-judge-golden"
QUEUE = "judge-golden"
RECHECK_QUEUE = "judge-golden-recheck"
RECHECK_DATASET = "support-chat-judge-golden-recheck"
CRITERIA = ("grounded", "correct_language", "voseo", "plain_text", "meets_expectation")
GROUPS = ("a", "b", "c")
NOTE_KEY = "human_note"
# Category score -> (label shown in the queue, label stored on the example).
CATEGORIES = {
    1: ("Pass", "pass"),
    0: ("Fail", "fail"),
    2: ("Not applicable", "n/a"),
    3: ("Unsure", "unsure"),
}
ECHOED = ("answer", "sources", "cited_documents")
Outcome = Literal["agree", "false_pass", "false_fail"]


def compare(labels: Mapping[str, str], verdicts: Mapping[str, bool]) -> dict[str, Outcome]:
    """Each counted criterion's outcome: the judge's verdict against the human label.

    `n/a` and `unsure` labels are not counted, nor is a criterion the judge skipped
    (`voseo` on a non-Spanish answer).
    """
    outcomes: dict[str, Outcome] = {}
    for criterion in CRITERIA:
        label = labels.get(criterion)
        if label not in ("pass", "fail") or criterion not in verdicts:
            continue
        if verdicts[criterion] == (label == "pass"):
            outcomes[criterion] = "agree"
        else:
            outcomes[criterion] = "false_pass" if verdicts[criterion] else "false_fail"
    return outcomes


def _queue_id(client: Client, name: str) -> UUID:
    """The queue's id, creating it and its rubric's feedback configs when missing."""
    for queue in client.list_annotation_queues(name=name):
        if queue.name == name:
            return queue.id
    categories = [FeedbackCategory(value=v, label=shown) for v, (shown, _) in CATEGORIES.items()]
    for criterion in CRITERIA:
        client.create_feedback_config(
            f"human_{criterion}",
            feedback_config={"type": "categorical", "categories": categories},
        )
    client.create_feedback_config(NOTE_KEY, feedback_config={"type": "freeform"})
    rubric: list[Any] = [
        {
            "feedback_key": f"human_{criterion}",
            "description": f"{Verdict.model_fields[criterion].description} See LABELING.md.",
            "is_required": True,
        }
        for criterion in CRITERIA
    ]
    rubric.append(
        {
            "feedback_key": NOTE_KEY,
            "description": "Why, when a label needed a decision.",
            "is_required": False,
        }
    )
    return client.create_annotation_queue(
        name=name,
        rubric_instructions="Read backend/evals/LABELING.md first. Label blind: do not open the "
        "source experiments or any judge result.",
        rubric_items=rubric,
    ).id


def _echo(inputs: dict[str, Any]) -> dict[str, Any]:
    return {key: inputs[key] for key in ECHOED}


def _queue_echo_runs(client: Client, examples: list[Example], queue: str) -> None:
    """Runs the echo target on the examples (no model call) and adds the runs to the queue."""
    queue_id = _queue_id(client, queue)
    results = client.evaluate(_echo, data=examples, experiment_prefix=f"{queue}-echo")
    wanted = [str(row["run"].id) for row in results]
    client.flush()
    # The returned runs carry no session_id (Spike findings, (c)), and the queue only finds a run
    # by its stored start time once it is uploaded, so the runs are read back from the server.
    project = client.read_project(project_name=results.experiment_name)
    for _ in range(12):
        stored = _query_runs(client, results.experiment_name, wanted, ["ID", "START_TIME"])
        if len(stored) == len(wanted):
            break
        time.sleep(5)
    else:
        raise SystemExit(f"{results.experiment_name}: runs not uploaded yet; run `queue` again")
    _add_to_queue(client, queue_id, project.id, list(stored.values()))
    queued = len(_queue_items(client, queue_id, "open"))
    print(f"{len(wanted)} echo runs of {results.experiment_name} added; {queue} holds {queued}")


def _add_to_queue(client: Client, queue_id: UUID, project_id: UUID, runs: list[Any]) -> None:
    async def add() -> None:
        for batch in batched(runs, 100, strict=False):  # The API takes at most 100 items per call.
            await client.annotation_queues.items.create(
                str(queue_id),
                items=[
                    {
                        "item_type": "RUN",
                        "run_id": str(run.id),
                        "project_id": str(project_id),
                        "start_time": run.start_time,
                    }
                    for run in batch
                ],
            )

    asyncio.run(add())


def _query_runs(
    client: Client, experiment: str, run_ids: list[str], selects: list[Any]
) -> dict[str, Any]:
    """An experiment's runs by id, read with `client.runs.query()` (async)."""
    project = client.read_project(project_name=experiment)

    async def query() -> dict[str, Any]:
        return {
            str(run.id): run
            async for run in client.runs.query(
                project_ids=[str(project.id)],
                ids=run_ids,
                # A run can start some milliseconds before its project does.
                min_start_time=project.start_time - timedelta(days=1),
                selects=selects,
            )
        }

    return asyncio.run(query())


def _queue_items(
    client: Client, queue_id: UUID, status: Literal["open", "archived"]
) -> dict[UUID, UUID | None]:
    """The queue's run ids with their example, or None when LangSmith no longer has the run.

    `open` items still wait for a review; `archived` ones are reviewed.
    """

    async def read() -> dict[UUID, UUID | None]:
        items = [
            item
            async for item in client.annotation_queues.items.list(
                str(queue_id), status=status, item_type="RUN", page_size=100
            )
        ]
        found: dict[UUID, UUID | None] = {UUID(item.run_id): None for item in items if item.run_id}
        if not found:
            return found
        # An item carries only its run's keys, so the examples are read from the runs.
        async for run in client.runs.query(
            project_ids=list({item.project_id for item in items if item.project_id}),
            ids=[str(run_id) for run_id in found],
            min_start_time=min(
                datetime.fromisoformat(item.start_time) for item in items if item.start_time
            ),
            selects=["ID", "REFERENCE_EXAMPLE_ID"],
        ):
            if run.reference_example_id:
                found[UUID(str(run.id))] = UUID(str(run.reference_example_id))
        return found

    return asyncio.run(read())


def _queued_examples(client: Client, queue_id: UUID) -> set[UUID | None]:
    """The examples whose echo runs are in the queue, labeled or not."""
    unreviewed = _queue_items(client, queue_id, "open")
    reviewed = _queue_items(client, queue_id, "archived")
    return {*unreviewed.values(), *reviewed.values()}


def _example_id(key: str) -> UUID:
    """A fixed example id per source run (or per recheck copy), so `queue` can run again."""
    return uuid5(NAMESPACE_URL, f"{DATASET}/{key}")


def _dataset_id(client: Client, name: str, description: str) -> UUID:
    if client.has_dataset(dataset_name=name):
        return UUID(str(client.read_dataset(dataset_name=name).id))  # read_dataset is untyped
    return client.create_dataset(name, description=description).id


def queue_runs(client: Client, path: Path) -> None:
    dataset_id = _dataset_id(client, DATASET, "Human labels for the eval judge")
    existing = {e.id: e for e in client.list_examples(dataset_id=dataset_id)}
    # Rows whose example is missing or has no metadata yet (a run stopped before the end).
    wanted: dict[str, dict[str, str]] = defaultdict(dict)
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        experiment, run_id, group = line.split()
        if group not in GROUPS:
            raise SystemExit(f"line {number}: group must be one of {GROUPS}, got {group!r}")
        example = existing.get(_example_id(run_id))
        if example is None or "group" not in (example.metadata or {}):
            wanted[experiment][run_id] = group

    new = []
    metadata: dict[UUID, dict[str, Any]] = {}
    for experiment, groups in wanted.items():
        runs = _query_runs(
            client, experiment, list(groups), ["ID", "INPUTS", "OUTPUTS", "REFERENCE_EXAMPLE_ID"]
        )
        for run_id, group in groups.items():
            if run_id not in runs:
                raise SystemExit(f"run {run_id} not found in {experiment}")
            run = runs[run_id]
            reference = client.read_example(run.reference_example_id)
            assert reference.outputs is not None
            example_id = _example_id(run_id)
            metadata[example_id] = {
                "source_experiment": experiment,
                "source_run_id": run_id,
                "name": (reference.metadata or {}).get("name"),
                "group": group,
            }
            if example_id not in existing:
                inputs = {
                    "question": run.inputs["question"],
                    "turns": run.inputs.get("turns") or [],
                    "language": reference.outputs["language"],
                    "expectation": reference.outputs["expectation"],
                    **{key: run.outputs[key] for key in ECHOED},
                }
                new.append({"id": example_id, "inputs": inputs, "outputs": {}})
    if new:
        client.create_examples(dataset_id=dataset_id, examples=new)

    # New examples, plus any unlabeled one whose echo run never reached the queue.
    queued = _queued_examples(client, _queue_id(client, QUEUE))
    pending = [
        e
        for e in client.list_examples(dataset_id=dataset_id)
        if not e.outputs and e.id not in queued
    ]
    if pending:
        _queue_echo_runs(client, pending, QUEUE)
    else:
        print("Nothing to queue: every run is already in the golden set and the queue.")
    # Only now: LangSmith copies an example's metadata onto its runs as `ls_example_*` when they
    # are created, and the queue shows it. The group would tell the labeler the judge's verdict.
    for example_id, fields in metadata.items():
        client.update_example(example_id, metadata=fields)


def queue_recheck(client: Client, count: int) -> None:
    """Queues blind copies (no labels, no metadata) of N labeled examples, in their own dataset."""
    labeled = [e for e in client.list_examples(dataset_name=DATASET) if e.outputs]
    picked = {_example_id(str(e.id)): e for e in random.sample(labeled, min(count, len(labeled)))}
    dataset_id = _dataset_id(client, RECHECK_DATASET, "Blind copies for the labeling recheck")
    existing = {e.id for e in client.list_examples(dataset_id=dataset_id)}
    copies = [
        {"id": copy_id, "inputs": e.inputs, "outputs": {}}
        for copy_id, e in picked.items()
        if copy_id not in existing
    ]
    if copies:
        client.create_examples(dataset_id=dataset_id, examples=copies)
    examples = [e for e in client.list_examples(dataset_id=dataset_id) if e.id in picked]
    _queue_echo_runs(client, examples, RECHECK_QUEUE)


def _labels(client: Client, run_id: UUID) -> dict[str, str] | None:
    """A run's human labels plus `note`, or None when a criterion is not labeled."""
    labels: dict[str, str] = {}
    note = ""
    # Oldest first, so a later label for the same key wins.
    for feedback in sorted(client.list_feedback(run_ids=[run_id]), key=lambda f: f.modified_at):
        if feedback.key == NOTE_KEY:
            note = feedback.comment or ""
        elif feedback.key.removeprefix("human_") in CRITERIA and feedback.score is not None:
            labels[feedback.key.removeprefix("human_")] = CATEGORIES[int(feedback.score)][1]
    if set(labels) != set(CRITERIA):
        return None
    return {**labels, "note": note}


def export(client: Client) -> None:
    examples = {e.id: e for e in client.list_examples(dataset_name=DATASET)}

    def name(run_id: UUID, example_id: UUID | None) -> str:
        example = examples.get(example_id) if example_id else None
        return str((example.metadata or {}).get("name")) if example else f"run {run_id}"

    queue_id = _queue_id(client, QUEUE)
    written = unchanged = 0
    unfinished = [name(*item) for item in _queue_items(client, queue_id, "open").items()]
    for run_id, example_id in _queue_items(client, queue_id, "archived").items():
        example = examples.get(example_id) if example_id else None
        labels = _labels(client, run_id)
        if example is None or labels is None:
            unfinished.append(name(run_id, example_id))
        elif example.outputs:
            unchanged += 1  # Never overwrite: a label fixed after a check lives on the example.
        else:
            client.update_example(example.id, outputs=labels)
            written += 1
    print(f"{QUEUE}: {written} written, {unchanged} already labeled, {len(unfinished)} unfinished")
    for row in unfinished:
        print(f"  unfinished: {row}")
    # Also catches examples whose echo run never reached the queue.
    print(f"{sum(not e.outputs for e in examples.values()) - written} examples have no labels yet")

    agreement: dict[str, Counter[bool]] = defaultdict(Counter)
    originals = {_example_id(str(e.id)): e for e in examples.values()}
    recheck_id = _queue_id(client, RECHECK_QUEUE)
    for run_id, example_id in _queue_items(client, recheck_id, "archived").items():
        example = originals.get(example_id) if example_id else None
        labels = _labels(client, run_id)
        if example is None or not example.outputs or labels is None:
            continue
        for criterion in CRITERIA:
            agreement[criterion][labels[criterion] == example.outputs.get(criterion)] += 1
    if agreement:
        print(f"{RECHECK_QUEUE} self-agreement:")
        for criterion, counts in agreement.items():
            print(f"  {criterion}: {counts[True]}/{counts.total()}")


def check(client: Client, model: str, effort: str | None) -> None:
    examples = [e for e in client.list_examples(dataset_name=DATASET) if e.outputs]
    judge = make_judge(model, effort)

    def target(inputs: dict[str, Any]) -> dict[str, Any]:
        result = judge(
            {"question": inputs["question"], "turns": inputs["turns"]},
            {key: inputs[key] for key in ECHOED},
            {"language": inputs["language"], "expectation": inputs["expectation"]},
        )
        return {
            "verdicts": {r["key"]: r["score"] for r in result["results"]},
            "reasoning": result["results"][0]["comment"],
        }

    def agreement(outputs: dict[str, Any], reference_outputs: dict[str, Any]) -> dict[str, Any]:
        outcomes = compare(reference_outputs, outputs.get("verdicts") or {})
        return {
            "results": [
                {"key": f"{criterion}_agrees", "score": outcome == "agree", "comment": outcome}
                for criterion, outcome in outcomes.items()
            ]
        }

    results = client.evaluate(
        target,
        data=examples,
        evaluators=[agreement],
        experiment_prefix=f"judge-golden-{model}-{effort}",
        metadata={
            "judge": {
                "model": model,
                "reasoning_effort": effort,
                "prompt_version": JUDGE_PROMPT_VERSION,
            }
        },
        disable_evaluator_tracing=True,
        max_concurrency=4,
    )

    # Scope -> criterion -> outcome counts. Groups are reported apart (design.md, decision 4).
    tally: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    disagreements = []
    for row in results:
        example = row["example"]
        metadata = example.metadata or {}
        labels = example.outputs or {}
        outputs = row["run"].outputs or {}
        if "verdicts" not in outputs:
            print(f"judge error, not counted: {metadata.get('name')} ({example.id})")
            continue
        scopes = ["all", f"group {metadata.get('group', '?')}"]
        if metadata.get("relabeled_after_check"):
            scopes.append("relabeled_after_check")
        for criterion, outcome in compare(labels, outputs["verdicts"]).items():
            for scope in scopes:
                tally[scope][criterion][outcome] += 1
            if outcome != "agree":
                disagreements.append(
                    f"{outcome} {criterion}: {metadata.get('name')} ({example.id}) "
                    f"label={labels[criterion]} note={labels.get('note')!r}\n"
                    f"    judge: {outputs['reasoning']}"
                )

    print(f"== {results.experiment_name} (judge {model}, {effort}, prompt {JUDGE_PROMPT_VERSION})")
    for scope in sorted(tally):
        print(scope)
        for criterion, counts in tally[scope].items():
            print(
                f"  {criterion}: {counts['agree']}/{counts.total()} agree, "
                f"{counts['false_pass']} false passes, {counts['false_fail']} false fails"
            )
    grounded = [d for d in disagreements if d.startswith("false_pass grounded")]
    print(f"grounded false passes: {len(grounded)}")
    for line in grounded:
        print(f"  {line}")
    print("disagreements:")
    for line in disagreements:
        print(f"  {line}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("queue", help="queue rows for labeling")
    source = queue.add_mutually_exclusive_group(required=True)
    source.add_argument("--runs", type=Path, help="file of `<experiment> <run id> <group>` lines")
    source.add_argument("--recheck", type=int, metavar="N", help="relabel N labeled examples")
    commands.add_parser("export", help="write finished labels; print recheck self-agreement")
    checking = commands.add_parser("check", help="measure a judge against the labels")
    checking.add_argument("--model", default=JUDGE_MODEL)
    checking.add_argument(
        "--effort", default=JUDGE_REASONING_EFFORT, help="'' for no reasoning effort"
    )
    args = parser.parse_args()
    load_dotenv(ENV_FILE)
    client = Client()
    if args.command == "queue" and args.runs:
        queue_runs(client, args.runs)
    elif args.command == "queue":
        queue_recheck(client, args.recheck)
    elif args.command == "export":
        export(client)
    else:
        check(client, args.model, args.effort or None)


if __name__ == "__main__":
    main()
