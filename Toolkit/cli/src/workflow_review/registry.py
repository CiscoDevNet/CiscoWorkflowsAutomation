"""Load and validate the Toolkit's packaged fixed deprecation registry.

This module owns registry integrity and indexing. It never queries another
repository or service, and it does not inspect workflow exports.
"""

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
    """Return the validated registry shipped inside the installed Toolkit."""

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
