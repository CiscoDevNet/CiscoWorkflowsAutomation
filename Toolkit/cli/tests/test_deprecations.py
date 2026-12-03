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
            {
                (
                    finding["rule_id"],
                    finding["json_path"],
                    finding["identity"],
                )
                for finding in findings
            },
            {
                (
                    "deprecation.atomic-reference",
                    "$.workflow.atomic_workflows[0]",
                    DEPRECATED_ATOMIC,
                ),
                (
                    "deprecation.workflow-reference",
                    "$.workflow.dependent_workflows[0]",
                    DEPRECATED_WORKFLOW,
                ),
                (
                    "deprecation.atomic-reference",
                    "$.workflow.actions[0].properties.workflow_id",
                    DEPRECATED_ATOMIC,
                ),
                (
                    "deprecation.workflow-reference",
                    "$.workflow.actions[1].properties.workflow_id",
                    DEPRECATED_WORKFLOW,
                ),
                (
                    "deprecation.activity-type",
                    "$.workflow.actions[2].type",
                    "activity.openai_structured_output_agent",
                ),
                (
                    "deprecation.activity-instance",
                    "$.workflow.actions[3].properties.description",
                    "inline-old",
                ),
                (
                    "deprecation.workflow-reference",
                    "$.workflow.note",
                    DEPRECATED_WORKFLOW,
                ),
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

    def test_reports_top_level_activity_display_name_warning_marker(self) -> None:
        workflow = {
            "object_type": "definition_workflow",
            "unique_name": "definition_workflow_active",
            "name": "Active",
            "actions": [
                {
                    "object_type": "definition_activity",
                    "unique_name": "legacy-action",
                    "type": "logic.noop",
                    "display_name": "Legacy action ⚠️",
                    "properties": {},
                }
            ],
        }
        findings = self.evaluate(workflow)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["rule_id"], "deprecation.activity-instance")
        self.assertEqual(
            findings[0]["json_path"], "$.workflow.actions[0].display_name"
        )

    def test_reports_non_registry_workflow_and_activity_warning_markers(self) -> None:
        workflow = {
            "object_type": "definition_workflow",
            "unique_name": "definition_workflow_inline_warning",
            "name": "Inline warning workflow ⚠️",
            "actions": [
                {
                    "object_type": "definition_activity",
                    "unique_name": "inline-warning-action",
                    "type": "logic.noop",
                    "properties": {"display_name": "Inline warning action ⚠️"},
                }
            ],
        }
        findings = self.evaluate(workflow)
        self.assertEqual(
            [
                (finding["rule_id"], finding["json_path"])
                for finding in findings
            ],
            [
                ("deprecation.workflow", "$.workflow.name"),
                (
                    "deprecation.activity-instance",
                    "$.workflow.actions[0].properties.display_name",
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()
