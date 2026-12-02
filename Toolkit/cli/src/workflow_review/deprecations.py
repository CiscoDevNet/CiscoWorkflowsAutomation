"""Evaluate workflow exports against the packaged deprecation registry.

This module does not populate or update ``deprecations.json``. The JSON file is
the maintained fixed list; ``registry.py`` loads it, and this module applies it
to the parent and every embedded workflow while also detecting inline markers.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator

from workflow_review.enumerate import (
    classify_workflows,
    format_path,
    iter_workflows,
    load_json_file,
)
from workflow_review.registry import DeprecationRegistry


WORKFLOW_TOKEN = re.compile(
    r"\$workflow\.([^\.\s$]+)\.(?:input|local|output|static)\.[^\.\s$]+\$"
)
DEPRECATED_LINE = re.compile(r"^\*\*Deprecated\*\*(?![\w])", re.UNICODE)
WARNING_MARKER = "⚠️"


def _nonblank(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _safe_sentence(value: Any, fallback: str) -> str:
    if not _nonblank(value):
        return fallback
    normalized = " ".join(value.split()).strip()
    return normalized[:240] if normalized not in {".", ":"} else fallback


def _workflow_label(workflow: dict[str, Any]) -> str:
    properties = workflow.get("properties") or {}
    for value in (
        properties.get("display_name"),
        workflow.get("name"),
        workflow.get("title"),
        workflow.get("unique_name"),
    ):
        if _nonblank(value):
            return _safe_sentence(value, "Unnamed Workflow")[:120]
    return "Unnamed Workflow"


def _activity_label(activity: dict[str, Any]) -> str:
    properties = activity.get("properties") or {}
    for value in (
        properties.get("display_name"),
        activity.get("name"),
        activity.get("unique_name"),
        activity.get("type"),
    ):
        if _nonblank(value):
            return _safe_sentence(value, "Unnamed Activity")[:120]
    return "Unnamed Activity"


def _deprecated_line(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return next(
        (line for line in value.splitlines() if DEPRECATED_LINE.match(line)), None
    )


def _inline_deprecation(
    subject: dict[str, Any], base_path: str, include_display_name: bool = True
) -> tuple[str, str] | None:
    properties = subject.get("properties") or {}
    for value, path in (
        (subject.get("description"), f"{base_path}.description"),
        (properties.get("description"), f"{base_path}.properties.description"),
    ):
        line = _deprecated_line(value)
        if line:
            hint = re.sub(r"^\*\*Deprecated\*\*:?\s*", "", line)
            return path, _safe_sentence(hint, "Marked deprecated.")
    direct_fields = ["name", "title"]
    if include_display_name:
        direct_fields.append("display_name")
    for field in direct_fields:
        if WARNING_MARKER in str(subject.get(field, "")):
            return (
                f"{base_path}.{field}",
                "Marked deprecated by the warning symbol.",
            )
    if WARNING_MARKER in str(properties.get("display_name", "")):
        return (
            f"{base_path}.properties.display_name",
            "Marked deprecated by the warning symbol.",
        )
    return None


def _iter_actions(
    actions: Any, base_path: str
) -> Iterator[tuple[dict[str, Any], str]]:
    """Walk executable action/block arrays without entering embedded workflows."""

    if not isinstance(actions, list):
        return
    for index, activity in enumerate(actions):
        path = f"{base_path}[{index}]"
        if not isinstance(activity, dict):
            continue
        yield activity, path
        for key in ("actions", "blocks"):
            yield from _iter_actions(activity.get(key), f"{path}.{key}")


def _iter_strings(
    node: Any, path: list[Any], root: bool = False
) -> Iterator[tuple[str, str]]:
    if isinstance(node, dict):
        if not root and node.get("object_type") == "definition_workflow":
            return
        for key, value in node.items():
            yield from _iter_strings(value, [*path, key])
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _iter_strings(value, [*path, index])
    elif isinstance(node, str):
        yield node, format_path(path)


def _remediation(entry: dict[str, Any], kind: str) -> str:
    replacement = entry.get("replacement")
    if _nonblank(replacement):
        return f"Replace the deprecated {kind} with '{replacement}'."
    return f"Replace the deprecated {kind} with a supported alternative."


def _finding(
    *,
    rule_id: str,
    workflow: dict[str, Any],
    workflow_type: str,
    json_path: str,
    component_kind: str,
    identity: str,
    message: str,
    remediation: str,
    catalog_version: str,
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "severity": "high",
        "approval_blocking": True,
        "workflow_name": _workflow_label(workflow),
        "workflow_type": workflow_type,
        "json_path": json_path,
        "component_kind": component_kind,
        "identity": identity,
        "message": _safe_sentence(message, "Deprecated component detected."),
        "remediation": remediation,
        "catalog_version": catalog_version,
    }


def evaluate_deprecations(
    workflow_path: str | Path, registry: DeprecationRegistry
) -> list[dict[str, Any]]:
    """Return all approval-blocking deprecation findings for one export."""

    _, document = load_json_file(Path(workflow_path).expanduser().resolve())
    workflows = iter_workflows(document)
    if not workflows:
        raise ValueError(
            "No definition_workflow objects found in the supplied JSON export."
        )
    classify_workflows(workflows)
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(finding: dict[str, Any]) -> None:
        key = (finding["rule_id"], finding["json_path"], finding["identity"])
        if key not in seen:
            seen.add(key)
            findings.append(finding)

    def catalog_entry(
        identity: Any, kind: str
    ) -> tuple[str, dict[str, Any]] | None:
        if not _nonblank(identity):
            return None
        if kind in {"workflow", "union"} and identity in registry.workflows:
            return "workflow", dict(registry.workflows[identity])
        if kind in {"atomic", "union"} and identity in registry.atomics:
            return "atomic", dict(registry.atomics[identity])
        return None

    for item in workflows:
        workflow = item["workflow"]
        workflow_type = item["workflow_type"]
        base_path = format_path(item["path"])
        workflow_id = workflow.get("unique_name")
        own = catalog_entry(workflow_id, "union")
        if own:
            kind, entry = own
            add(
                _finding(
                    rule_id=f"deprecation.{kind}",
                    workflow=workflow,
                    workflow_type=workflow_type,
                    json_path=f"{base_path}.unique_name",
                    component_kind=kind,
                    identity=workflow_id,
                    message=(
                        f"Deprecated {kind} '{entry['name']}' must not be used. "
                        f"{entry['message']}"
                    ),
                    remediation=_remediation(entry, kind),
                    catalog_version=registry.catalog_version,
                )
            )
        else:
            inline = _inline_deprecation(workflow, base_path)
            if inline:
                path, hint = inline
                atomic = (workflow.get("properties") or {}).get("atomic") or {}
                kind = "atomic" if bool(atomic.get("is_atomic")) else "workflow"
                add(
                    _finding(
                        rule_id=f"deprecation.{kind}",
                        workflow=workflow,
                        workflow_type=workflow_type,
                        json_path=path,
                        component_kind=kind,
                        identity=workflow_id or _workflow_label(workflow),
                        message=(
                            f"Deprecated {kind} '{_workflow_label(workflow)}' "
                            f"must not be used. {hint}"
                        ),
                        remediation=(
                            f"Replace the deprecated {kind} with a supported alternative."
                        ),
                        catalog_version=registry.catalog_version,
                    )
                )

        containers = [(workflow, base_path)]
        if workflow_type == "parent" and document is not workflow:
            containers.append((document, "$"))
        for container, container_path in containers:
            for key, kind in (
                ("atomic_workflows", "atomic"),
                ("dependent_workflows", "union"),
            ):
                values = container.get(key)
                if not isinstance(values, list):
                    continue
                for index, identity in enumerate(values):
                    match = catalog_entry(identity, kind)
                    if not match:
                        continue
                    matched_kind, entry = match
                    add(
                        _finding(
                            rule_id=f"deprecation.{matched_kind}-reference",
                            workflow=workflow,
                            workflow_type=workflow_type,
                            json_path=f"{container_path}.{key}[{index}]",
                            component_kind=matched_kind,
                            identity=identity,
                            message=(
                                f"Referenced {matched_kind} '{entry['name']}' is "
                                f"deprecated. {entry['message']}"
                            ),
                            remediation=_remediation(entry, matched_kind),
                            catalog_version=registry.catalog_version,
                        )
                    )

        for activity, activity_path in _iter_actions(
            workflow.get("actions"), f"{base_path}.actions"
        ):
            activity_type = activity.get("type")
            reference_kind = {
                "workflow.atomic_workflow": "atomic",
                "workflow.sub_workflow": "workflow",
            }.get(activity_type)
            if reference_kind:
                identity = (activity.get("properties") or {}).get("workflow_id")
                match = catalog_entry(identity, reference_kind)
                if match:
                    matched_kind, entry = match
                    add(
                        _finding(
                            rule_id=f"deprecation.{matched_kind}-reference",
                            workflow=workflow,
                            workflow_type=workflow_type,
                            json_path=f"{activity_path}.properties.workflow_id",
                            component_kind=matched_kind,
                            identity=identity,
                            message=(
                                f"Referenced {matched_kind} '{entry['name']}' is "
                                f"deprecated. {entry['message']}"
                            ),
                            remediation=_remediation(entry, matched_kind),
                            catalog_version=registry.catalog_version,
                        )
                    )

            activity_entry = registry.activities.get(activity_type)
            if activity_entry:
                entry = dict(activity_entry)
                add(
                    _finding(
                        rule_id="deprecation.activity-type",
                        workflow=workflow,
                        workflow_type=workflow_type,
                        json_path=f"{activity_path}.type",
                        component_kind="activity",
                        identity=activity_type,
                        message=(
                            f"Activity type '{activity_type}' ({entry['name']}) is "
                            f"deprecated. {entry['message']}"
                        ),
                        remediation=_remediation(entry, "activity"),
                        catalog_version=registry.catalog_version,
                    )
                )
            else:
                inline = _inline_deprecation(activity, activity_path)
                if inline:
                    path, hint = inline
                    add(
                        _finding(
                            rule_id="deprecation.activity-instance",
                            workflow=workflow,
                            workflow_type=workflow_type,
                            json_path=path,
                            component_kind="activity",
                            identity=(
                                activity.get("unique_name")
                                or activity_type
                                or _activity_label(activity)
                            ),
                            message=(
                                f"Activity instance '{_activity_label(activity)}' is "
                                f"deprecated. {hint}"
                            ),
                            remediation=(
                                "Replace the deprecated activity instance with a "
                                "supported activity."
                            ),
                            catalog_version=registry.catalog_version,
                        )
                    )

        for value, value_path in _iter_strings(
            workflow, item["path"], root=True
        ):
            for match in WORKFLOW_TOKEN.finditer(value):
                identity = match.group(1)
                if identity == workflow_id:
                    continue
                catalog_match = catalog_entry(identity, "union")
                if not catalog_match:
                    continue
                matched_kind, entry = catalog_match
                add(
                    _finding(
                        rule_id=f"deprecation.{matched_kind}-reference",
                        workflow=workflow,
                        workflow_type=workflow_type,
                        json_path=value_path,
                        component_kind=matched_kind,
                        identity=identity,
                        message=(
                            f"Referenced {matched_kind} '{entry['name']}' is "
                            f"deprecated. {entry['message']}"
                        ),
                        remediation=_remediation(entry, matched_kind),
                        catalog_version=registry.catalog_version,
                    )
                )

    return findings
