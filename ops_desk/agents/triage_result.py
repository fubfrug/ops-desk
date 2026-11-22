"""The shape of a triage result, whatever the agent actually returned.

The agent's reply is model output, so the core keeps only the five known fields, makes
`evidence` a list of strings, and fills a missing field with None. A result with a `problem`
says why the agent gave no usable answer, so the operator sees that instead of a blank.
"""

from __future__ import annotations

RESULT_FIELDS = ("evidence", "findings", "confidence", "runbook_used", "recommendation")
CONFIDENCE_LEVELS = ("low", "medium", "high")
# A triage may honestly follow no runbook, so a missing `runbook_used` is not a problem.
OPTIONAL_FIELDS = frozenset({"runbook_used"})


def normalized_result(raw: dict[str, object] | None, failure: str = "") -> dict[str, object]:
    """Return the five result fields, plus `problem` when the result is missing or partial.

    `failure` is why the session could not run at all, if it could not.
    """
    if failure:
        return empty_result(f"the agent session failed: {failure}")
    if raw is None:
        return empty_result("the agent gave no structured result")
    result = {name: raw.get(name) for name in RESULT_FIELDS}
    result["evidence"] = evidence_list(result["evidence"])
    if result["confidence"] not in CONFIDENCE_LEVELS:
        result["confidence"] = None
    missing = [
        name for name in RESULT_FIELDS if result[name] is None and name not in OPTIONAL_FIELDS
    ]
    if missing:
        result["problem"] = f"the agent's result lacks: {', '.join(missing)}"
    return result


def evidence_list(value: object) -> list[str] | None:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(fact) for fact in value]
    return None


def empty_result(problem: str) -> dict[str, object]:
    return dict.fromkeys(RESULT_FIELDS) | {"problem": problem}
