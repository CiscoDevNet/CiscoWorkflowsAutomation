"""Prepare the combined deterministic and seven-category workflow review brief.

Deprecation evaluation is mandatory here: findings are preserved in the review
payload, and the remaining judgment-based review continues instead of stopping.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from workflow_review.checklist import resolve_checklist_path
from workflow_review.deprecations import evaluate_deprecations
from workflow_review.enumerate import enumerate_workflows
from workflow_review.registry import load_deprecation_registry


def prepare_review(
    workflow_path: str,
    checklist_path: str | None = None,
    priority_focus: str | None = None,
    severity_threshold: str | None = None,
) -> dict[str, Any]:
    workflow_path = str(Path(workflow_path).expanduser().resolve())
    enumeration = enumerate_workflows(workflow_path)
    registry = load_deprecation_registry()
    deterministic_findings = evaluate_deprecations(workflow_path, registry)
    severity_counts = Counter(
        finding["severity"] for finding in deterministic_findings
    )
    rule_counts = Counter(finding["rule_id"] for finding in deterministic_findings)

    resolved_checklist = None
    checklist_error = None
    try:
        resolved_checklist = str(resolve_checklist_path(checklist_path))
    except FileNotFoundError as exc:
        checklist_error = str(exc)

    return {
        "workflow_path": workflow_path,
        "checklist_path": resolved_checklist,
        "checklist_error": checklist_error,
        "priority_focus": priority_focus,
        "severity_threshold": severity_threshold,
        "enumeration": enumeration,
        "deterministic_findings": deterministic_findings,
        "deterministic_summary": {
            "total": len(deterministic_findings),
            "by_severity": dict(sorted(severity_counts.items())),
            "by_rule": dict(sorted(rule_counts.items())),
            "approval_blocking": sum(
                1
                for finding in deterministic_findings
                if finding["approval_blocking"]
            ),
            "catalog_version": registry.catalog_version,
        },
        "review_contract": {
            "deprecation_evaluation_required": True,
            "sequence": [
                "Enumerate all workflows before review.",
                "Preserve every deterministic deprecation finding as high severity and approval-blocking.",
                "Review the parent workflow first.",
                "Review each embedded workflow across all 7 checklist categories.",
                "Continue the full seven-category review after deterministic findings.",
                "Merge deterministic and judgment findings into one severity-ordered report.",
                "Finish with an overall assessment and next steps.",
            ],
            "categories": [
                "Inputs & Parameters",
                "Targets & Target Groups",
                "Atomics & API Usage",
                "Groups & Categories",
                "Logic & Flow",
                "Error Handling",
                "Essential Hygiene & Security",
            ],
        },
    }
