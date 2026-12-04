"""Classify independently checked CTI helper candidates from Jasper FPV reports."""

from enum import Enum
import json
from pathlib import Path
from typing import Any


class CandidateStatus(str, Enum):
    VALIDATED = "validated"
    REFUTED = "refuted"
    PENDING = "pending"
    ERROR = "error"


def property_result(report: Path, target: str, task: str) -> dict[str, Any]:
    """Read one assertion result from a specific task in an FPV JSON snapshot."""
    payload = json.loads(report.read_text(encoding="utf-8"))
    results = payload["fpv"]["task"][task]["results"]
    matches = [row for row in results if row["name"] == target and row["type"] == "assert"]
    if len(matches) != 1:
        raise ValueError(f"Expected one assertion named {target!r} in task {task!r}")
    return matches[0]


def classify_candidate(
    status: str, *, query_kind: str, independent: bool
) -> CandidateStatus:
    """Classify a helper result using its recorded query provenance.

    A proof that used the candidate as an assumption, or depended on other
    unvalidated candidates, cannot independently validate the helper.
    """
    if status == "error":
        return CandidateStatus.ERROR
    if query_kind != "initialized_proof" or not independent:
        return CandidateStatus.PENDING
    if status == "proven":
        return CandidateStatus.VALIDATED
    if status == "cex":
        return CandidateStatus.REFUTED
    return CandidateStatus.PENDING
