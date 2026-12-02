# Toolkit Deprecation Review Design

Date: 2026-08-24

## Objective

Make deprecated workflow, atomic workflow, and activity usage a mandatory deterministic part of the public Toolkit's main workflow review. The review must remain fully usable by partners without access to Cisco internal repositories or services.

Deprecation findings are approval-blocking high-severity findings. They do not stop review execution: the Toolkit continues evaluating the entire export and reports deprecations together with all other findings.

## Scope

This change covers:

- a packaged, Toolkit-owned `deprecations.json` registry;
- deterministic detection of deprecated workflows, atomic workflows, and activity types;
- deterministic detection of inline deprecation markers in the supplied export;
- mandatory execution from `prepare-review`;
- deprecation results in the main review payload and agent-facing review instructions;
- tests for the registry, matching behavior, embedded workflow coverage, and combined reporting.

This change does not:

- connect the Toolkit to `cda-schemas` at runtime;
- expose an internal repository path, directory layout, or commit in the public contract;
- fetch a catalog over the network;
- add `--catalog-root`, `--catalog-file`, or a flag that disables deprecation evaluation;
- stop the remaining review when a deprecated component is found;
- automatically replace deprecated components.

## Source Inventory

The initial fixed registry is derived from a read-only inspection of the current local `cda-schemas` catalog. The inventory recognized by the existing deterministic rule contains:

- 3 deprecated composed workflows;
- 34 deprecated atomic workflows;
- 3 deprecated activity types.

Workflow and atomic deprecation is represented by a line beginning with `**Deprecated**` in the workflow description or a warning symbol (`⚠️`) in a workflow name, title, or display name. Activity-type deprecation is represented by `access_meta.deprecated` in the activity data or view schema.

The internal repository is only the source used to prepare the initial public list. The packaged registry becomes the Toolkit's runtime source of truth and contains no internal file paths.

## Packaged Registry

The Toolkit ships `Toolkit/cli/src/workflow_review/data/deprecations.json` and includes it in the Python package.

The registry has an explicit schema version and three independently keyed collections:

```json
{
  "schema_version": 1,
  "catalog_version": "2026-08-24",
  "workflows": [
    {
      "unique_name": "definition_workflow_example",
      "name": "Example workflow",
      "message": "Deprecated. Use the supported replacement.",
      "replacement": "Supported workflow name"
    }
  ],
  "atomics": [],
  "activities": [
    {
      "type": "vendor.old_activity",
      "name": "Old Activity",
      "deprecated_in": "1.0.0",
      "message": "Use the supported activity instead.",
      "replacement": "New Activity"
    }
  ]
}
```

Required identity fields are `unique_name` for workflows and atomics and `type` for activities. `name` and `message` are required reviewer-facing fields. `replacement` and `deprecated_in` are optional because the current source does not provide both for every entry.

Registry loading fails with a clear operational error when the packaged file is missing, malformed, has an unsupported schema version, contains duplicate identities, or omits required fields. The Toolkit must not silently skip mandatory deprecation review.

## Evaluation

`prepare-review` performs deprecation evaluation immediately after workflow enumeration and before preparing the semantic review contract.

The deterministic evaluator examines the parent and every embedded `definition_workflow` object. It reports:

1. A reviewed workflow whose `unique_name` matches a deprecated workflow or atomic in the packaged registry.
2. A reviewed workflow definition marked deprecated inline.
3. A `workflow.atomic_workflow` reference whose `properties.workflow_id` matches a deprecated atomic.
4. A `workflow.sub_workflow` reference whose `properties.workflow_id` matches a deprecated workflow.
5. Declared IDs in `atomic_workflows` or `dependent_workflows` that match registry entries.
6. Workflow-token references that unambiguously match a deprecated workflow or atomic.
7. Any activity whose `type` matches a deprecated activity entry.
8. Any activity instance marked deprecated inline through its description or warning-marked name, title, or display name.

Inline matching follows the existing contract:

- a description line must start with `**Deprecated**`;
- the warning marker is `⚠️`;
- messages are normalized to one safe reviewer-facing sentence;
- registry matching uses exact, case-sensitive stable identities.

Duplicate evidence for the same component and location is collapsed into one finding. Registry-backed guidance takes precedence over a generic inline message when both are available.

## Findings and Main Review Behavior

Every deprecation finding has:

- `rule_id`;
- `severity: "high"`;
- `approval_blocking: true`;
- workflow name and workflow type;
- JSON path;
- deprecated component kind and stable identity;
- reviewer-facing message;
- replacement or remediation guidance when known;
- `catalog_version`.

Rule identifiers are:

- `deprecation.workflow`;
- `deprecation.workflow-reference`;
- `deprecation.atomic`;
- `deprecation.atomic-reference`;
- `deprecation.activity-instance`;
- `deprecation.activity-type`.

`prepare-review` returns successfully after completing deterministic preparation, even when deprecations are found. Its payload includes a `deterministic_findings` collection and a summary count by severity and rule. The review contract explicitly requires the reviewing agent to preserve these findings, evaluate all seven checklist categories, merge all findings, order them by severity, and mark the export as not approval-ready while any approval-blocking finding remains.

The agent-facing `exchange-review` skill and reference documentation must state that deprecation evaluation is always included and cannot be waived by a priority focus or severity threshold.

## Data Flow

```text
workflow export
    -> parse and enumerate parent plus embedded workflows
    -> load packaged deprecation registry
    -> run deterministic deprecation evaluation
    -> prepare the seven-category review contract
    -> complete the remaining review
    -> merge and severity-sort all findings
    -> produce one overall readiness assessment
```

An invalid workflow export or invalid packaged registry is an operational failure. A valid export containing deprecated components is a completed review with approval-blocking findings, not an operational failure.

## Testing

The implementation adds focused unit and integration coverage for:

- the exact initial registry counts: 3 workflows, 34 atomics, and 3 activities;
- registry schema validation and duplicate identity rejection;
- packaged registry availability after Python package installation;
- deprecated parent and embedded workflow detection;
- deprecated atomic and sub-workflow reference detection;
- declaration and workflow-token reference detection;
- deprecated activity-type and inline activity-instance detection;
- warning-symbol and `**Deprecated**` markers;
- no false match for ordinary prose containing the word `deprecated`;
- deduplication when inline and registry evidence overlap;
- continued review preparation after deprecations are found;
- combined deterministic findings and unchanged seven-category review contract;
- no flag or configuration path that disables deprecation evaluation.

The existing enumeration and remediation tests must continue to pass.

## Registry Maintenance

The registry is updated explicitly as part of a Toolkit change. A maintainer supplies the new public identities and guidance, increments `catalog_version`, and updates the expected-count and behavior tests in the same change.

No committed maintenance script depends on an internal checkout. Internal sources may be used to prepare a proposed update, but the resulting public registry is reviewed as an independent Toolkit artifact.

## Acceptance Criteria

- Partners can install and run the Toolkit with no access to `cda-schemas`.
- The packaged registry contains the 40 currently identified deprecated components.
- `prepare-review` always performs deprecation evaluation.
- There is no runtime catalog flag, network lookup, or deprecation opt-out.
- Deprecated workflows, atomics, references, and activity types produce high-severity approval-blocking findings.
- The remainder of the workflow review still runs and all findings are reported together.
- Parent and embedded workflows receive equivalent deterministic coverage.
- The overall assessment is not approval-ready while any deprecation finding remains.
- Tests verify registry integrity, detection, continued evaluation, and packaged operation.
