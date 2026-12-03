from __future__ import annotations

import unittest

from workflow_review.registry import _validate_registry, load_deprecation_registry


class RegistryTests(unittest.TestCase):
    def test_packaged_registry_has_expected_version_and_counts(self) -> None:
        registry = load_deprecation_registry()
        self.assertEqual(registry.catalog_version, "2026-12-02")
        self.assertEqual(len(registry.workflows), 6)
        self.assertEqual(len(registry.atomics), 39)
        self.assertEqual(len(registry.activities), 3)

    def test_october_deprecations_are_packaged_by_unique_name(self) -> None:
        registry = load_deprecation_registry()
        self.assertIn(
            "definition_workflow_02M30GYJJSYJL0wQPPnkQgIcavBkG6796mF",
            registry.workflows,
        )
        self.assertIn(
            "definition_workflow_02OARC8ZE5X4G7fPiaxDFUStzr2tQdSAQtq",
            registry.atomics,
        )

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
        with self.assertRaisesRegex(
            ValueError, "Unsupported deprecation registry schema_version: 2"
        ):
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
        entry = {
            "unique_name": "duplicate",
            "name": "Duplicate",
            "message": "Deprecated.",
        }
        with self.assertRaisesRegex(
            ValueError, "Duplicate workflows identity: duplicate"
        ):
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
        with self.assertRaisesRegex(
            ValueError, r"workflows\[0\].message must be a non-empty string"
        ):
            _validate_registry(
                {
                    "schema_version": 1,
                    "catalog_version": "test",
                    "workflows": [
                        {"unique_name": "old", "name": "Old", "message": ""}
                    ],
                    "atomics": [],
                    "activities": [],
                }
            )


if __name__ == "__main__":
    unittest.main()
