"""The golden set's label comparison (add-judge-golden-set, design.md decision 7)."""

from evals.judge_golden import compare

ALL_PASS = {
    "grounded": True,
    "correct_language": True,
    "voseo": True,
    "plain_text": True,
    "meets_expectation": True,
}


def test_not_applicable_and_unsure_labels_are_not_counted() -> None:
    labels = {
        "grounded": "unsure",
        "correct_language": "pass",
        "voseo": "n/a",
        "plain_text": "pass",
        "meets_expectation": "unsure",
    }
    assert compare(labels, ALL_PASS) == {"correct_language": "agree", "plain_text": "agree"}


def test_false_pass_and_false_fail_are_told_apart() -> None:
    labels = {
        "grounded": "fail",
        "correct_language": "pass",
        "voseo": "pass",
        "plain_text": "fail",
        "meets_expectation": "pass",
    }
    verdicts = {**ALL_PASS, "correct_language": False, "plain_text": False}
    assert compare(labels, verdicts) == {
        "grounded": "false_pass",
        "correct_language": "false_fail",
        "voseo": "agree",
        "plain_text": "agree",
        "meets_expectation": "agree",
    }


def test_criterion_skipped_by_the_judge_is_not_counted() -> None:
    labels = {
        "grounded": "pass",
        "correct_language": "pass",
        "voseo": "pass",
        "plain_text": "pass",
        "meets_expectation": "pass",
    }
    verdicts = {k: v for k, v in ALL_PASS.items() if k != "voseo"}
    assert "voseo" not in compare(labels, verdicts)
    assert len(compare(labels, verdicts)) == 4
