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
        self.assertEqual(
            result["deterministic_summary"]["by_severity"], {"high": 1}
        )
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
