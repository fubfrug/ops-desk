"""The shape of a triage result, whatever the agent actually returned.

The agent's reply is model output, so the core keeps only the five known fields, makes
`evidence` a list of strings, and fills a missing field with None. A result with a `problem`
says why the agent gave no usable answer, so the operator sees that instead of a blank.
"""

from __future__ import annotations

CONFIDENCE_LEVELS = ("low", "medium", "high")

# Each result field and what the prompt tells the agent to put in it. The prompt's key list and
# the parser both come from this one table, so they cannot drift apart.
RESULT_FIELD_DESCRIPTIONS = {
    "evidence": "a list of strings, each one fact you observed and the tool that showed it",
    "findings": "a string with what you think is happening",
    "confidence": ", ".join(f'"{level}"' for level in CONFIDENCE_LEVELS[:-1])
    + f', or "{CONFIDENCE_LEVELS[-1]}"',
    "runbook_used": "the runbook URL you followed, or null",
    "recommendation": "a string with what the operator should do next",
}
RESULT_FIELDS = tuple(RESULT_FIELD_DESCRIPTIONS)
# A triage may honestly follow no runbook, so a missing `runbook_used` is not a problem.
OPTIONAL_FIELDS = frozenset({"runbook_used"})


def normalized_result(
    raw: dict[str, object] | None, failure: str = "", overrun: str = ""
) -> dict[str, object]:
    """Return the five result fields, plus `problem` when the result is missing or partial.

    `failure` is why the session could not run at all, if it could not. `overrun` is how the
    session went over its budget, if the core stopped it. The result then keeps whatever the
    agent had found so far, and `problem` is the overrun.
    """
    if failure:
        return empty_result(f"the agent session failed: {failure}")
    if overrun:
        return empty_result(overrun) | known_fields(raw or {})
    if raw is None:
        return empty_result("the agent gave no structured result")
    result = known_fields(raw)
    missing = [
        name for name in RESULT_FIELDS if result[name] is None and name not in OPTIONAL_FIELDS
    ]
    if missing:
        result["problem"] = f"the agent's result lacks: {', '.join(missing)}"
    return result


def known_fields(raw: dict[str, object]) -> dict[str, object]:
    """The five result fields from `raw`, cleaned. A field `raw` lacks is None."""
    result = {name: raw.get(name) for name in RESULT_FIELDS}
    result["evidence"] = evidence_list(result["evidence"])
    if result["confidence"] not in CONFIDENCE_LEVELS:
        result["confidence"] = None
    return result


def evidence_list(value: object) -> list[str] | None:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(fact) for fact in value]
    return None


def empty_result(problem: str) -> dict[str, object]:
    return dict.fromkeys(RESULT_FIELDS) | {"problem": problem}
