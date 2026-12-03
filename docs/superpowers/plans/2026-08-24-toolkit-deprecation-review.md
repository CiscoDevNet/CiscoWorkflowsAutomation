# Mandatory Toolkit Deprecation Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a partner-safe fixed deprecation registry and make its deterministic evaluation an unavoidable part of every Toolkit `prepare-review` run without stopping the remaining seven-category review.

**Architecture:** A focused registry module loads and validates the packaged JSON artifact. A separate evaluator scans the parent and every embedded workflow for registry-backed and inline deprecations, then `prepare_review()` includes those high-severity approval blockers in its normal payload and instructs the agent to continue and merge the rest of the review. No runtime path, flag, service, or internal repository is involved.

**Tech Stack:** Python 3.9+, standard-library `json`, `dataclasses`, `pathlib`, `re`, `unittest`, Hatchling packaging, Markdown skill documentation.

---

## File Structure

- Create `Toolkit/cli/src/workflow_review/data/deprecations.json`: public fixed registry with 3 workflows, 34 atomics, and 3 activities.
- Create `Toolkit/cli/src/workflow_review/registry.py`: packaged registry location, schema validation, duplicate rejection, and immutable indexed result.
- Create `Toolkit/cli/src/workflow_review/deprecations.py`: export traversal, inline-marker detection, registry matching, deduplication, and finding creation.
- Create `Toolkit/cli/tests/test_registry.py`: registry integrity and validation tests.
- Create `Toolkit/cli/tests/test_deprecations.py`: deterministic evaluator tests for parent, embedded, references, activity types, inline markers, and continued traversal.
- Create `Toolkit/cli/tests/test_review.py`: mandatory `prepare-review` integration and combined-review-contract tests.
- Modify `Toolkit/cli/src/workflow_review/review.py`: always load the registry, run the evaluator, summarize findings, and retain the seven categories.
- Modify `Toolkit/cli/README.md`: document mandatory offline deprecation evaluation and the result fields.
- Modify `Toolkit/skills/exchange-review/SKILL.md`: require deterministic findings to be preserved and merged with the full review.
- Modify `Toolkit/skills/exchange-review/reference.md`: classify deprecation as high and approval-blocking while requiring review continuation.
- Modify `Toolkit/README.md`: describe the packaged registry as part of the public CLI layer.

### Task 1: Add and validate the packaged registry

**Files:**
- Create: `Toolkit/cli/src/workflow_review/data/deprecations.json`
- Create: `Toolkit/cli/src/workflow_review/registry.py`
- Create: `Toolkit/cli/tests/test_registry.py`

- [ ] **Step 1: Write the failing registry tests**

Create `Toolkit/cli/tests/test_registry.py`:

```python
from __future__ import annotations

import unittest

from workflow_review.registry import _validate_registry, load_deprecation_registry


class RegistryTests(unittest.TestCase):
    def test_packaged_registry_has_expected_version_and_counts(self) -> None:
        registry = load_deprecation_registry()
        self.assertEqual(registry.catalog_version, "2026-08-24")
        self.assertEqual(len(registry.workflows), 3)
        self.assertEqual(len(registry.atomics), 34)
        self.assertEqual(len(registry.activities), 3)

    def test_expected_activity_types_are_packaged(self) -> None:
        registry = load_deprecation_registry()
        self.assertEqual(
            set(registry.activities),
            {
                "activity.openai_structured_output_agent",
                "task.approval_request",
                "task.wait_for_event",
            },
        )

    def test_rejects_unsupported_schema_version(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported deprecation registry schema_version: 2"):
            _validate_registry(
                {
                    "schema_version": 2,
                    "catalog_version": "test",
                    "workflows": [],
                    "atomics": [],
                    "activities": [],
                }
            )

    def test_rejects_duplicate_identity(self) -> None:
        entry = {"unique_name": "duplicate", "name": "Duplicate", "message": "Deprecated."}
        with self.assertRaisesRegex(ValueError, "Duplicate workflows identity: duplicate"):
            _validate_registry(
                {
                    "schema_version": 1,
                    "catalog_version": "test",
                    "workflows": [entry, dict(entry)],
                    "atomics": [],
                    "activities": [],
                }
            )

    def test_rejects_missing_reviewer_message(self) -> None:
        with self.assertRaisesRegex(ValueError, "workflows\[0\].message must be a non-empty string"):
            _validate_registry(
                {
                    "schema_version": 1,
                    "catalog_version": "test",
                    "workflows": [{"unique_name": "old", "name": "Old", "message": ""}],
                    "atomics": [],
                    "activities": [],
                }
            )


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the registry test to verify it fails**

Run:

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_registry -v
```

Expected: `ERROR` with `ModuleNotFoundError: No module named 'workflow_review.registry'`.

- [ ] **Step 3: Create the registry loader and validator**

Create `Toolkit/cli/src/workflow_review/registry.py`:

```python
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping


SUPPORTED_SCHEMA_VERSION = 1
REGISTRY_PATH = Path(__file__).parent / "data" / "deprecations.json"


@dataclass(frozen=True)
class DeprecationRegistry:
    catalog_version: str
    workflows: Mapping[str, Mapping[str, Any]]
    atomics: Mapping[str, Mapping[str, Any]]
    activities: Mapping[str, Mapping[str, Any]]


def _nonblank(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_collection(
    payload: dict[str, Any], collection: str, identity_field: str
) -> Mapping[str, Mapping[str, Any]]:
    entries = payload.get(collection)
    if not isinstance(entries, list):
        raise ValueError(f"{collection} must be an array")

    indexed: dict[str, Mapping[str, Any]] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"{collection}[{index}] must be an object")
        for field in (identity_field, "name", "message"):
            if not _nonblank(entry.get(field)):
                raise ValueError(
                    f"{collection}[{index}].{field} must be a non-empty string"
                )
        identity = entry[identity_field]
        if identity in indexed:
            raise ValueError(f"Duplicate {collection} identity: {identity}")
        for optional in ("replacement", "deprecated_in"):
            if optional in entry and not _nonblank(entry[optional]):
                raise ValueError(
                    f"{collection}[{index}].{optional} must be a non-empty string"
                )
        indexed[identity] = MappingProxyType(dict(entry))
    return MappingProxyType(indexed)


def _validate_registry(payload: Any) -> DeprecationRegistry:
    if not isinstance(payload, dict):
        raise ValueError("Deprecation registry must be a JSON object")
    schema_version = payload.get("schema_version")
    if schema_version != SUPPORTED_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported deprecation registry schema_version: {schema_version}"
        )
    catalog_version = payload.get("catalog_version")
    if not _nonblank(catalog_version):
        raise ValueError("catalog_version must be a non-empty string")
    return DeprecationRegistry(
        catalog_version=catalog_version,
        workflows=_validate_collection(payload, "workflows", "unique_name"),
        atomics=_validate_collection(payload, "atomics", "unique_name"),
        activities=_validate_collection(payload, "activities", "type"),
    )


def load_deprecation_registry() -> DeprecationRegistry:
    if not REGISTRY_PATH.is_file():
        raise FileNotFoundError(
            f"Packaged deprecation registry not found: {REGISTRY_PATH}"
        )
    try:
        payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            "Invalid packaged deprecation registry JSON: "
            f"line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc
    return _validate_registry(payload)
```

- [ ] **Step 4: Add the exact 40-entry public registry**

Create `Toolkit/cli/src/workflow_review/data/deprecations.json` exactly from Appendix A of this plan. Keep identities case-sensitive, retain known replacement guidance, and use `This atomic workflow is deprecated.` for the five source entries whose marker had no additional guidance.

- [ ] **Step 5: Run the registry tests**

Run:

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_registry -v
```

Expected: `Ran 5 tests` and `OK`.

- [ ] **Step 6: Commit the registry slice**

```bash
git add Toolkit/cli/src/workflow_review/data/deprecations.json \
  Toolkit/cli/src/workflow_review/registry.py \
  Toolkit/cli/tests/test_registry.py
git commit -m "feat: package workflow deprecation registry"
```

### Task 2: Implement deterministic deprecation evaluation

**Files:**
- Create: `Toolkit/cli/src/workflow_review/deprecations.py`
- Create: `Toolkit/cli/tests/test_deprecations.py`

- [ ] **Step 1: Write failing evaluator tests**

Create `Toolkit/cli/tests/test_deprecations.py` with these tests and helper. The export intentionally combines deprecations so the evaluator proves that one major finding does not stop traversal:

```python
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from workflow_review.deprecations import evaluate_deprecations
from workflow_review.registry import load_deprecation_registry


DEPRECATED_WORKFLOW = "definition_workflow_02UWUYQ9EYCL25vByBbcpEehdPs06EKQa9q"
DEPRECATED_ATOMIC = "definition_workflow_02LAQE5ST7BIZ2LzbmeEPDvxlDt0z7PM4ZB"


class DeprecationEvaluationTests(unittest.TestCase):
    def evaluate(self, workflow: dict) -> list[dict]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workflow.json"
            path.write_text(json.dumps({"workflow": workflow}), encoding="utf-8")
            return evaluate_deprecations(path, load_deprecation_registry())

    def test_reports_all_registry_backed_findings_in_one_pass(self) -> None:
        workflow = {
            "object_type": "definition_workflow",
            "unique_name": "definition_workflow_active",
            "name": "Active Parent",
            "atomic_workflows": [DEPRECATED_ATOMIC],
            "dependent_workflows": [DEPRECATED_WORKFLOW],
            "actions": [
                {
                    "object_type": "definition_activity",
                    "unique_name": "old-atomic",
                    "type": "workflow.atomic_workflow",
                    "properties": {"workflow_id": DEPRECATED_ATOMIC},
                },
                {
                    "object_type": "definition_activity",
                    "unique_name": "old-child",
                    "type": "workflow.sub_workflow",
                    "properties": {"workflow_id": DEPRECATED_WORKFLOW},
                },
                {
                    "object_type": "definition_activity",
                    "unique_name": "old-prompt",
                    "type": "activity.openai_structured_output_agent",
                    "properties": {"display_name": "Old Prompt"},
                },
                {
                    "object_type": "definition_activity",
                    "unique_name": "inline-old",
                    "type": "logic.noop",
                    "properties": {
                        "display_name": "Inline Old",
                        "description": "**Deprecated**: Use Inline New.",
                    },
                },
            ],
            "note": f"$workflow.{DEPRECATED_WORKFLOW}.output.result$",
        }
        findings = self.evaluate(workflow)
        self.assertEqual(
            {finding["rule_id"] for finding in findings},
            {
                "deprecation.workflow-reference",
                "deprecation.atomic-reference",
                "deprecation.activity-type",
                "deprecation.activity-instance",
            },
        )
        self.assertTrue(all(finding["severity"] == "high" for finding in findings))
        self.assertTrue(all(finding["approval_blocking"] for finding in findings))

    def test_reports_deprecated_embedded_workflow_and_continues_parent(self) -> None:
        workflow = {
            "object_type": "definition_workflow",
            "unique_name": "definition_workflow_active",
            "name": "Active Parent",
            "description": "The word deprecated in ordinary prose is not a marker.",
            "actions": [
                {
                    "object_type": "definition_activity",
                    "unique_name": "still-scanned",
                    "type": "task.wait_for_event",
                    "properties": {"display_name": "Still Scanned"},
                }
            ],
            "embedded": [
                {
                    "object_type": "definition_workflow",
                    "unique_name": DEPRECATED_WORKFLOW,
                    "name": "Deprecated Child",
                    "actions": [],
                }
            ],
        }
        findings = self.evaluate(workflow)
        self.assertEqual(
            [finding["rule_id"] for finding in findings],
            ["deprecation.activity-type", "deprecation.workflow"],
        )
        self.assertEqual(findings[0]["workflow_type"], "parent")
        self.assertEqual(findings[1]["workflow_type"], "embedded")

    def test_registry_guidance_deduplicates_inline_marker(self) -> None:
        workflow = {
            "object_type": "definition_workflow",
            "unique_name": DEPRECATED_WORKFLOW,
            "name": "Deprecated Parent ⚠️",
            "description": "**Deprecated**: generic inline guidance.",
            "actions": [],
        }
        findings = self.evaluate(workflow)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["rule_id"], "deprecation.workflow")
        self.assertIn("Meraki - Bounce Meraki Switch Port", findings[0]["message"])

    def test_ordinary_deprecated_prose_is_not_a_marker(self) -> None:
        workflow = {
            "object_type": "definition_workflow",
            "unique_name": "definition_workflow_active",
            "name": "Active",
            "description": "This explains how a deprecated API was migrated.",
            "actions": [],
        }
        self.assertEqual(self.evaluate(workflow), [])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the evaluator tests to verify they fail**

Run:

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_deprecations -v
```

Expected: `ERROR` with `ModuleNotFoundError: No module named 'workflow_review.deprecations'`.

- [ ] **Step 3: Implement traversal, matching, and findings**

Create `Toolkit/cli/src/workflow_review/deprecations.py`. Implement these exact public and internal contracts:

```python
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
    return next((line for line in value.splitlines() if DEPRECATED_LINE.match(line)), None)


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
            return f"{base_path}.{field}", "Marked deprecated by the warning symbol."
    if WARNING_MARKER in str(properties.get("display_name", "")):
        return (
            f"{base_path}.properties.display_name",
            "Marked deprecated by the warning symbol.",
        )
    return None


def _iter_actions(
    actions: Any, base_path: str
) -> Iterator[tuple[dict[str, Any], str]]:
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
    *, rule_id: str, workflow: dict[str, Any], workflow_type: str,
    json_path: str, component_kind: str, identity: str, message: str,
    remediation: str, catalog_version: str,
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
    _, document = load_json_file(Path(workflow_path).expanduser().resolve())
    workflows = iter_workflows(document)
    if not workflows:
        raise ValueError("No definition_workflow objects found in the supplied JSON export.")
    classify_workflows(workflows)
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(finding: dict[str, Any]) -> None:
        key = (finding["rule_id"], finding["json_path"], finding["identity"])
        if key not in seen:
            seen.add(key)
            findings.append(finding)

    def catalog_entry(identity: Any, kind: str) -> tuple[str, dict[str, Any]] | None:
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
            add(_finding(
                rule_id=f"deprecation.{kind}", workflow=workflow,
                workflow_type=workflow_type, json_path=f"{base_path}.unique_name",
                component_kind=kind, identity=workflow_id,
                message=f"Deprecated {kind} '{entry['name']}' must not be used. {entry['message']}",
                remediation=_remediation(entry, kind),
                catalog_version=registry.catalog_version,
            ))
        else:
            inline = _inline_deprecation(workflow, base_path)
            if inline:
                path, hint = inline
                is_atomic = bool((workflow.get("properties") or {}).get("atomic", {}).get("is_atomic"))
                kind = "atomic" if is_atomic else "workflow"
                add(_finding(
                    rule_id=f"deprecation.{kind}", workflow=workflow,
                    workflow_type=workflow_type, json_path=path,
                    component_kind=kind, identity=workflow_id or _workflow_label(workflow),
                    message=f"Deprecated {kind} '{_workflow_label(workflow)}' must not be used. {hint}",
                    remediation=f"Replace the deprecated {kind} with a supported alternative.",
                    catalog_version=registry.catalog_version,
                ))

        containers = [(workflow, base_path)]
        if workflow_type == "parent" and document is not workflow:
            containers.append((document, "$"))
        for container, container_path in containers:
            for key, kind in (("atomic_workflows", "atomic"), ("dependent_workflows", "union")):
                values = container.get(key)
                if not isinstance(values, list):
                    continue
                for index, identity in enumerate(values):
                    match = catalog_entry(identity, kind)
                    if not match:
                        continue
                    matched_kind, entry = match
                    add(_finding(
                        rule_id=f"deprecation.{matched_kind}-reference",
                        workflow=workflow, workflow_type=workflow_type,
                        json_path=f"{container_path}.{key}[{index}]",
                        component_kind=matched_kind, identity=identity,
                        message=f"Referenced {matched_kind} '{entry['name']}' is deprecated. {entry['message']}",
                        remediation=_remediation(entry, matched_kind),
                        catalog_version=registry.catalog_version,
                    ))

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
                    add(_finding(
                        rule_id=f"deprecation.{matched_kind}-reference",
                        workflow=workflow, workflow_type=workflow_type,
                        json_path=f"{activity_path}.properties.workflow_id",
                        component_kind=matched_kind, identity=identity,
                        message=f"Referenced {matched_kind} '{entry['name']}' is deprecated. {entry['message']}",
                        remediation=_remediation(entry, matched_kind),
                        catalog_version=registry.catalog_version,
                    ))

            activity_entry = registry.activities.get(activity_type)
            if activity_entry:
                entry = dict(activity_entry)
                add(_finding(
                    rule_id="deprecation.activity-type", workflow=workflow,
                    workflow_type=workflow_type, json_path=f"{activity_path}.type",
                    component_kind="activity", identity=activity_type,
                    message=f"Activity type '{activity_type}' ({entry['name']}) is deprecated. {entry['message']}",
                    remediation=_remediation(entry, "activity"),
                    catalog_version=registry.catalog_version,
                ))
            else:
                inline = _inline_deprecation(activity, activity_path, include_display_name=False)
                if inline:
                    path, hint = inline
                    add(_finding(
                        rule_id="deprecation.activity-instance", workflow=workflow,
                        workflow_type=workflow_type, json_path=path,
                        component_kind="activity", identity=activity.get("unique_name") or activity_type or _activity_label(activity),
                        message=f"Activity instance '{_activity_label(activity)}' is deprecated. {hint}",
                        remediation="Replace the deprecated activity instance with a supported activity.",
                        catalog_version=registry.catalog_version,
                    ))

        for value, value_path in _iter_strings(workflow, item["path"], root=True):
            for match in WORKFLOW_TOKEN.finditer(value):
                identity = match.group(1)
                if identity == workflow_id:
                    continue
                catalog_match = catalog_entry(identity, "union")
                if not catalog_match:
                    continue
                matched_kind, entry = catalog_match
                add(_finding(
                    rule_id=f"deprecation.{matched_kind}-reference",
                    workflow=workflow, workflow_type=workflow_type,
                    json_path=value_path, component_kind=matched_kind,
                    identity=identity,
                    message=f"Referenced {matched_kind} '{entry['name']}' is deprecated. {entry['message']}",
                    remediation=_remediation(entry, matched_kind),
                    catalog_version=registry.catalog_version,
                ))

    return findings
```

- [ ] **Step 4: Run evaluator tests and fix only contract defects**

Run:

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_deprecations -v
```

Expected: `Ran 4 tests` and `OK`. If ordering differs, preserve parent-first traversal and sort only within the same workflow by JSON path; do not weaken the assertions to accept missing findings.

- [ ] **Step 5: Run registry and enumeration regression tests**

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_registry tests.test_enumerate -v
```

Expected: `Ran 7 tests` and `OK`.

- [ ] **Step 6: Commit the evaluator slice**

```bash
git add Toolkit/cli/src/workflow_review/deprecations.py \
  Toolkit/cli/tests/test_deprecations.py
git commit -m "feat: detect deprecated workflow components"
```

### Task 3: Make deprecation evaluation mandatory in `prepare-review`

**Files:**
- Create: `Toolkit/cli/tests/test_review.py`
- Modify: `Toolkit/cli/src/workflow_review/review.py:6-51`

- [ ] **Step 1: Write failing integration tests**

Create `Toolkit/cli/tests/test_review.py`:

```python
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from workflow_review.review import prepare_review


class PrepareReviewTests(unittest.TestCase):
    def prepare(self, activity_type: str, **kwargs: str) -> dict:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workflow.json"
            path.write_text(
                json.dumps(
                    {
                        "workflow": {
                            "object_type": "definition_workflow",
                            "unique_name": "definition_workflow_active",
                            "name": "Active",
                            "actions": [
                                {
                                    "object_type": "definition_activity",
                                    "unique_name": "activity-1",
                                    "type": activity_type,
                                    "properties": {"display_name": "Activity 1"},
                                }
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )
            return prepare_review(str(path), **kwargs)

    def test_prepare_review_always_includes_deprecation_findings(self) -> None:
        result = self.prepare("task.approval_request")
        self.assertEqual(result["deterministic_summary"]["total"], 1)
        self.assertEqual(result["deterministic_summary"]["by_severity"], {"high": 1})
        self.assertEqual(result["deterministic_summary"]["approval_blocking"], 1)
        self.assertEqual(
            result["deterministic_findings"][0]["rule_id"],
            "deprecation.activity-type",
        )

    def test_focus_and_threshold_do_not_waive_deprecation(self) -> None:
        result = self.prepare(
            "task.approval_request",
            priority_focus="Logic & Flow",
            severity_threshold="low",
        )
        self.assertEqual(len(result["deterministic_findings"]), 1)
        self.assertTrue(result["review_contract"]["deprecation_evaluation_required"])

    def test_review_continues_with_all_categories_after_deprecation(self) -> None:
        result = self.prepare("task.approval_request")
        self.assertEqual(len(result["review_contract"]["categories"]), 7)
        self.assertIn(
            "Continue the full seven-category review after deterministic findings.",
            result["review_contract"]["sequence"],
        )
        self.assertIn(
            "Merge deterministic and judgment findings into one severity-ordered report.",
            result["review_contract"]["sequence"],
        )

    def test_clean_export_has_empty_deterministic_summary(self) -> None:
        result = self.prepare("logic.noop")
        self.assertEqual(result["deterministic_findings"], [])
        self.assertEqual(result["deterministic_summary"]["total"], 0)
        self.assertEqual(result["deterministic_summary"]["approval_blocking"], 0)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run integration tests to verify they fail**

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_review -v
```

Expected: failures for missing `deterministic_findings`, `deterministic_summary`, and `deprecation_evaluation_required`.

- [ ] **Step 3: Integrate the evaluator and summary into `prepare_review`**

Modify imports in `Toolkit/cli/src/workflow_review/review.py`:

```python
from collections import Counter

from workflow_review.deprecations import evaluate_deprecations
from workflow_review.registry import load_deprecation_registry
```

After enumeration, always execute:

```python
    registry = load_deprecation_registry()
    deterministic_findings = evaluate_deprecations(workflow_path, registry)
    severity_counts = Counter(
        finding["severity"] for finding in deterministic_findings
    )
    rule_counts = Counter(
        finding["rule_id"] for finding in deterministic_findings
    )
```

Add these top-level fields to the returned payload:

```python
        "deterministic_findings": deterministic_findings,
        "deterministic_summary": {
            "total": len(deterministic_findings),
            "by_severity": dict(sorted(severity_counts.items())),
            "by_rule": dict(sorted(rule_counts.items())),
            "approval_blocking": sum(
                1 for finding in deterministic_findings
                if finding["approval_blocking"]
            ),
            "catalog_version": registry.catalog_version,
        },
```

Add this field to `review_contract`:

```python
            "deprecation_evaluation_required": True,
```

Replace the sequence with:

```python
            "sequence": [
                "Enumerate all workflows before review.",
                "Preserve every deterministic deprecation finding as high severity and approval-blocking.",
                "Review the parent workflow first.",
                "Review each embedded workflow across all 7 checklist categories.",
                "Continue the full seven-category review after deterministic findings.",
                "Merge deterministic and judgment findings into one severity-ordered report.",
                "Finish with an overall assessment and next steps.",
            ],
```

Do not add a CLI flag or function parameter for a registry path or for disabling evaluation. Do not return early when `deterministic_findings` is non-empty.

- [ ] **Step 4: Run the review integration tests**

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest tests.test_review -v
```

Expected: `Ran 4 tests` and `OK`.

- [ ] **Step 5: Run the complete CLI unit suite**

```bash
cd Toolkit/cli
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Expected: all 15 tests pass.

- [ ] **Step 6: Commit mandatory review integration**

```bash
git add Toolkit/cli/src/workflow_review/review.py Toolkit/cli/tests/test_review.py
git commit -m "feat: include deprecations in every workflow review"
```

### Task 4: Align public skill and CLI documentation

**Files:**
- Modify: `Toolkit/cli/README.md:3-12,53-58`
- Modify: `Toolkit/skills/exchange-review/SKILL.md:24-42`
- Modify: `Toolkit/skills/exchange-review/reference.md:21-44,97-104`
- Modify: `Toolkit/README.md:38-42,57-65`

- [ ] **Step 1: Update the CLI README with the mandatory behavior**

Add this bullet to the deterministic CLI capabilities in `Toolkit/cli/README.md`:

```markdown
- detect packaged and inline deprecated workflows, atomics, and activities during every review preparation
```

After the `prepare-review` example add:

```markdown
Every `prepare-review` run loads the packaged `deprecations.json` registry and evaluates the parent plus every embedded workflow. Deprecations are returned in `deterministic_findings` as high-severity approval blockers. They do not stop review preparation: consumers must retain them, complete all seven checklist categories, and report all findings together. There is no catalog dependency or deprecation opt-out.
```

- [ ] **Step 2: Update the exchange-review skill required flow**

After the CLI command in `Toolkit/skills/exchange-review/SKILL.md`, add these required steps and renumber the remaining steps:

```markdown
4. Preserve every entry in `deterministic_findings`; deprecation findings are high severity and approval-blocking.
5. Continue the parent and embedded workflow review across all 7 checklist categories even when deterministic findings exist.
6. Merge deterministic and judgment findings into one severity-ordered report.
```

Add these review rules:

```markdown
- Deprecation evaluation is mandatory and cannot be narrowed by priority focus or severity threshold.
- Any deprecated workflow, atomic, reference, activity type, or activity instance makes the export not approval-ready until replaced.
```

- [ ] **Step 3: Update reference severity and reminder text**

Add under `High` in `Toolkit/skills/exchange-review/reference.md`:

```markdown
- Deprecated workflows, atomics, references, activity types, and activity instances are always `High` and approval-blocking.
- A deprecation finding does not end the review; complete all categories and include every finding in the same report.
```

Add to the reminder list:

```markdown
- Preserve mandatory deterministic deprecation findings.
- Continue the complete review and report all findings together.
```

- [ ] **Step 4: Update the Toolkit layering description**

Change the Layer 1 description in `Toolkit/README.md` to include packaged deprecation evaluation, and add after the quick-start commands:

```markdown
The CLI carries its own public deprecation registry, so external reviewers receive the same mandatory deprecated-component check without access to another repository or service.
```

- [ ] **Step 5: Verify public wording and absence of forbidden options**

Run:

```bash
rg -n "deprecat|catalog-root|catalog-file|cda-schemas" Toolkit/README.md Toolkit/cli/README.md Toolkit/skills/exchange-review
```

Expected: mandatory deprecation language appears in all three documentation layers; `catalog-root`, `catalog-file`, and `cda-schemas` have no matches.

- [ ] **Step 6: Commit documentation changes**

```bash
git add Toolkit/README.md Toolkit/cli/README.md \
  Toolkit/skills/exchange-review/SKILL.md \
  Toolkit/skills/exchange-review/reference.md
git commit -m "docs: require deprecation findings in workflow reviews"
```

### Task 5: Verify partner installation and end-to-end output

**Files:**
- Verify only; no source changes expected.

- [ ] **Step 1: Run all Toolkit tests from a clean Python import path**

```bash
cd Toolkit/cli
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Expected: all 15 tests pass without creating new `__pycache__` files.

- [ ] **Step 2: Run the main review against the existing clean fixture**

```bash
cd Toolkit/cli
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m workflow_review prepare-review tests/fixtures/sample_workflow.json --json
```

Expected: JSON contains 2 enumerated workflows, 7 review categories, `deprecation_evaluation_required: true`, `deterministic_findings: []`, and `deterministic_summary.total: 0`.

- [ ] **Step 3: Run the main review against a temporary deprecated-activity export**

Create `/tmp/toolkit-deprecated-review.json` using `apply_patch` with one `task.approval_request` activity, then run:

```bash
cd Toolkit/cli
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m workflow_review prepare-review /tmp/toolkit-deprecated-review.json --json
```

Expected: exit status 0; one `deprecation.activity-type` finding with `severity: high` and `approval_blocking: true`; all 7 review categories remain present.

- [ ] **Step 4: Build a wheel without contacting another repository**

```bash
python3 -m pip wheel Toolkit/cli --no-deps --no-build-isolation --wheel-dir /tmp/toolkit-wheel
```

Expected: one `cisco_workflow_review-*.whl` is created successfully.

- [ ] **Step 5: Verify the packaged registry is in the wheel**

```bash
python3 -c 'import glob, zipfile; wheel=glob.glob("/tmp/toolkit-wheel/cisco_workflow_review-*.whl")[0]; names=zipfile.ZipFile(wheel).namelist(); assert "workflow_review/data/deprecations.json" in names; print("packaged deprecations.json verified")'
```

Expected: `packaged deprecations.json verified`.

- [ ] **Step 6: Verify repository state and commit history**

```bash
git diff --check
git status --short --branch
git log -5 --oneline
```

Expected: no whitespace errors; only pre-existing user-owned untracked files remain; four implementation commits follow the approved design and plan commits.

## Appendix A: Exact Initial `deprecations.json`

```json
{
  "schema_version": 1,
  "catalog_version": "2026-08-24",
  "workflows": [
    {"unique_name":"definition_workflow_02UWUYQ9EYCL25vByBbcpEehdPs06EKQa9q","name":"Meraki - Bounce Meraki Switch Port ⚠️","message":"Replaced by 'Meraki - Bounce Meraki Switch Port'.","replacement":"Meraki - Bounce Meraki Switch Port"},
    {"unique_name":"definition_workflow_02VGH3TZKWR2Q1mwqSVM2Zsgg5rhsnMfR1o","name":"Meraki - Update Meraki MX VLAN DHCP Lease Time ⚠️","message":"Replaced by 'Meraki - Update Meraki MX VLAN DHCP Lease Time'.","replacement":"Meraki - Update Meraki MX VLAN DHCP Lease Time"},
    {"unique_name":"definition_workflow_02VQM5V7UKGAC6sM98sAjO6Rnu6uyw3y6Mt","name":"Meraki - Enforce Root Guard on Switch Ports ⚠️","message":"Replaced by 'Meraki - Enforce Root Guard on Switch Ports'.","replacement":"Meraki - Enforce Root Guard on Switch Ports"}
  ],
  "atomics": [
    {"unique_name":"definition_workflow_02LAQE5ST7BIZ2LzbmeEPDvxlDt0z7PM4ZB","name":"Meraki - Update Network Appliance Port ⚠️","message":"Replaced by 'Meraki - Update Network Appliance Port', which provides string-based primitive inputs and outputs for improved flexibility and data modeling.","replacement":"Meraki - Update Network Appliance Port"},
    {"unique_name":"definition_workflow_02LBIUT53OC4R5RuZrZ0c1mGXdpeChLPu1v","name":"Meraki - Get Network Appliance VLAN Settings ⚠️","message":"Replaced by 'Meraki - Get Network Appliance VLANs Settings'.","replacement":"Meraki - Get Network Appliance VLANs Settings"},
    {"unique_name":"definition_workflow_02LLRIUSHK0YL1uHVucIQYg7VzilDRGugXd","name":"Meraki - Update Network Appliance VLAN Settings ⚠️","message":"Replaced by 'Meraki - Update Network Appliance VLANs Settings'.","replacement":"Meraki - Update Network Appliance VLANs Settings"},
    {"unique_name":"definition_workflow_02LLUESLVLBWO0XJqjT3yrsyUWngeFgVtDH","name":"Meraki - Get Device Switch Port ⚠️","message":"Replaced by 'Meraki - Get Device Switch Port', which provides richer string and array outputs for improved flexibility and data modeling.","replacement":"Meraki - Get Device Switch Port"},
    {"unique_name":"definition_workflow_02LMMK80ZGL4O5qaVk3L85nK7s1RsWqs02h","name":"Meraki - Get Network Wireless SSID L3 Firewall Rules ⚠️","message":"Replaced by 'Meraki - Get Network Wireless SSID Firewall L3 Firewall Rules'.","replacement":"Meraki - Get Network Wireless SSID Firewall L3 Firewall Rules"},
    {"unique_name":"definition_workflow_02LMN341L4K8G38H5p2WiZ6JDxdc9rqx54r","name":"Meraki - Update Network Wireless SSID L3 Firewall Rules ⚠️","message":"Replaced by 'Meraki - Update Network Wireless SSID Firewall L3 Firewall Rules'.","replacement":"Meraki - Update Network Wireless SSID Firewall L3 Firewall Rules"},
    {"unique_name":"definition_workflow_02NZN8FMVU8BC4WQIBWoEQxnZvdMIm0o7Pz","name":"Meraki - Get Network Appliance VPN Site To Site VPN ⚠️","message":"Replaced by 'Meraki - Get Network Appliance VPN Site To Site VPN'.","replacement":"Meraki - Get Network Appliance VPN Site To Site VPN"},
    {"unique_name":"definition_workflow_02NZN8FO4RG800AoboQAeH8Ry6WoeDfoxbd","name":"Meraki - Update Network Appliance VPN Site To Site VPN ⚠️","message":"Replaced by 'Meraki - Update Network Appliance VPN Site To Site VPN'.","replacement":"Meraki - Update Network Appliance VPN Site To Site VPN"},
    {"unique_name":"definition_workflow_02OARC8NTZX9S4yyJAMlA83c2TncT9BoRAL","name":"Meraki - Get Administered Licensing Subscription Subscriptions ⚠️","message":"Replaced by 'Meraki - Get Administered Licensing Subscription Subscriptions'.","replacement":"Meraki - Get Administered Licensing Subscription Subscriptions"},
    {"unique_name":"definition_workflow_02OARC902EL0O0Fngtfvollb7GzkQ97nBFe","name":"Meraki - Get Device Camera Analytics Live ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-march."},
    {"unique_name":"definition_workflow_02OARC90PD7I84bb1Iqq4Hz0uEbxHI1NmOt","name":"Meraki - Get Device Camera Analytics Overview ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-march."},
    {"unique_name":"definition_workflow_02OARC91G0S9C3rvhWQ8lIk3hbS3WlIQ3bB","name":"Meraki - Get Device Camera Analytics Recent ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-march."},
    {"unique_name":"definition_workflow_02OARC923L90G5xAcgd3blKgZOZVJEgfCqf","name":"Meraki - Get Device Camera Analytics Zones ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-march."},
    {"unique_name":"definition_workflow_02OARC92RLDT4131rSkZIRGtpSOXaZnvZwP","name":"Meraki - Get Device Camera Analytics Zone History ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-march."},
    {"unique_name":"definition_workflow_02OARCCWN2FUG7Ae7KK8k16I7KM2hFRM6QM","name":"Meraki - Get Network Devices ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-october."},
    {"unique_name":"definition_workflow_02OARCDMQ67BK1hapI8yBZGG6LWFn6cnYi9","name":"Meraki - Get Network Health Alerts ⚠️","message":"Replaced by 'Meraki - Get Organization Assurance Alerts', which offers more extensive filtering capabilities.","replacement":"Meraki - Get Organization Assurance Alerts"},
    {"unique_name":"definition_workflow_02OARCG0W1SI03rWS5mc5bccQGdsQ5o2XCG","name":"Meraki - Create Network Switch Stack ⚠️","message":"Replaced by 'Meraki - Create Network Switch Stack'.","replacement":"Meraki - Create Network Switch Stack"},
    {"unique_name":"definition_workflow_02OARCHCA7VPS6orpGhf4IlxPXwMBkr8emJ","name":"Meraki - Get Network Wireless Connection Stats ⚠️","message":"Replaced by 'Meraki - Get Network Wireless Connection Stats'.","replacement":"Meraki - Get Network Wireless Connection Stats"},
    {"unique_name":"definition_workflow_02OARCHME9FVC2aqndUG9RXxAkjUvsC0aSY","name":"Meraki - Get Network Wireless Failed Connections ⚠️","message":"Replaced by 'Meraki - Get Network Wireless Failed Connections'.","replacement":"Meraki - Get Network Wireless Failed Connections"},
    {"unique_name":"definition_workflow_02OARCHW70PHC5Zn2V4vIdXzGrCjeuCEKxH","name":"Meraki - Get Network Wireless SSID Firewall L7 Firewall Rules ⚠️","message":"Replaced by 'Meraki - Get Network Wireless SSID L7 Firewall Rules'.","replacement":"Meraki - Get Network Wireless SSID L7 Firewall Rules"},
    {"unique_name":"definition_workflow_02OARCHWWHOA84FshpamOOgCbbFytNP5SLi","name":"Meraki - Update Network Wireless SSID Firewall L7 Firewall Rules ⚠️","message":"Replaced by 'Meraki - Update Network Wireless SSID L7 Firewall Rules'.","replacement":"Meraki - Update Network Wireless SSID L7 Firewall Rules"},
    {"unique_name":"definition_workflow_02OARCJ5C93Y87fWrbI4zaijiJOO5jfYyFeE","name":"Meraki - Get Organization Appliance VPN Statuses ⚠️","message":"Replaced by 'Meraki - Get Organization Appliance VPN Statuses'.","replacement":"Meraki - Get Organization Appliance VPN Statuses"},
    {"unique_name":"definition_workflow_02OARCJ60UAGO6rdZFulNGiBmwBq4xtCJVt","name":"Meraki - Get Organization Appliance VPN VPN Firewall Rules ⚠️","message":"Replaced by 'Meraki - Get Organization Appliance VPN Firewall Rules'.","replacement":"Meraki - Get Organization Appliance VPN Firewall Rules"},
    {"unique_name":"definition_workflow_02OARCJ6PVYC87fWrbI4zaijiJOO5jfYyFe","name":"Meraki - Update Organization Appliance VPN VPN Firewall Rules ⚠️","message":"Replaced by 'Meraki - Update Organization Appliance VPN Firewall Rules'.","replacement":"Meraki - Update Organization Appliance VPN Firewall Rules"},
    {"unique_name":"definition_workflow_02OARCKBC1SJ46hGiySH34FAclcrWelXQlq","name":"Meraki - Get Organization Config Template Switch Profile Port ⚠️","message":"Replaced by 'Meraki - Get Organization Config Template Switch Profile Port'.","replacement":"Meraki - Get Organization Config Template Switch Profile Port"},
    {"unique_name":"definition_workflow_02OARCKCHHRY8553rJVjI6DJFrQTkrxfD40","name":"Meraki - Update Organization Config Template Switch Profile Port ⚠️","message":"Replaced by 'Meraki - Update Organization Config Template Switch Profile Port'.","replacement":"Meraki - Update Organization Config Template Switch Profile Port"},
    {"unique_name":"definition_workflow_02OARCL9B5JA06KnZkT5aMb0pN4eWWOwCEg","name":"Meraki - Create Organization Inventory Onboarding Cloud Monitoring Export Event ⚠️","message":"This atomic workflow is deprecated."},
    {"unique_name":"definition_workflow_02OARCLA078P407V22kAczZX9sqXtE69eYD","name":"Meraki - Create Organization Inventory Onboarding Cloud Monitoring Import ⚠️","message":"This atomic workflow is deprecated."},
    {"unique_name":"definition_workflow_02OARCLAPVHUG0GCSaNJuIORnvcIYrB8Wen","name":"Meraki - Get Organization Inventory Onboarding Cloud Monitoring Imports ⚠️","message":"This atomic workflow is deprecated."},
    {"unique_name":"definition_workflow_02OARCLBEIPNS4wJkjhQccJzWf0xFEmUFEA","name":"Meraki - Get Organization Inventory Onboarding Cloud Monitoring Networks ⚠️","message":"This atomic workflow is deprecated."},
    {"unique_name":"definition_workflow_02OARCLC3XR0O3wj1uMMIxknJHnSpXbvLJA","name":"Meraki - Create Organization Inventory Onboarding Cloud Monitoring Prepare ⚠️","message":"This atomic workflow is deprecated."},
    {"unique_name":"definition_workflow_02OARCM5NPTYW3mwqg96fxEd8lUqebnzfMG","name":"Meraki - Update Organization SNMP ⚠️","message":"Replaced by 'Meraki - Update Organization SNMP'.","replacement":"Meraki - Update Organization SNMP"},
    {"unique_name":"definition_workflow_02Q67N2KF61M06ClIplOCPQaiIkaNpKZlLg","name":"Meraki - Claim Into Organization ⚠️","message":"Replaced by 'Meraki - Claim Into Organization Inventory', which offers full feature parity.","replacement":"Meraki - Claim Into Organization Inventory"},
    {"unique_name":"definition_workflow_02Q67N2NH4MVC6dQmLFh1V52stoNKjb46fD","name":"Meraki - Get Organization Devices Statuses ⚠️","message":"For replacement options see https://developer.cisco.com/meraki/api-v1/deprecated-operations/#2024-october."}
  ],
  "activities": [
    {"type":"activity.openai_structured_output_agent","name":"LLM Prompt","deprecated_in":"1.0.0","message":"This action is being deprecated. Please use the new 'AI Prompt' activity instead.","replacement":"AI Prompt"},
    {"type":"task.approval_request","name":"Create Approval Request","deprecated_in":"6.33","message":"This action is being deprecated. Please use the new 'Request Approval' activity instead.","replacement":"Request Approval"},
    {"type":"task.wait_for_event","name":"Wait For Event","deprecated_in":"6.33","message":"This action is being deprecated. Please use the new 'Request Approval' activity instead.","replacement":"Request Approval"}
  ]
}
```
