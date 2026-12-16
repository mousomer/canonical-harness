# Numeric ownership candidate

The shared pack checks syntax and declared relationships. Projects own product
semantics and retain stricter gates. The candidate runs during gov check,
including summary mode. Ship only after reviewing the inventory and routing
every applicable CI lane through the check. The active release stays pinned.

Use config/governance/numeric_ownership.json. Example for a Python application
with a module constant and a propagation test

```json
{
  "roots": ["src", "tests"],
  "owners": {
    "camera.pitch": {
      "path": "src/config.py",
      "symbol": "LIMIT",
      "consumers": [
        {"path": "src/view.py", "expression": "pitch = config.LIMIT", "reference": "config.LIMIT"},
        {"path": "tests/test_view.py", "expression": "assert pitch == config.LIMIT", "reference": "config.LIMIT"}
      ]
    }
  },
  "classes": [],
  "baseline": [],
  "exceptions": [],
  "exclusions": {}
}
```

Declare exact syntax nodes including the assignment or assertion. Reference
the owner symbol directly or through qualification. A function owner may
return a numeric literal directly. Expressions match exact node text, including internal spacing. Each expression must match once. These bindings check syntax, not
runtime dispatch, control flow, imports or C++ macro expansion. Verify actual
propagation with product mutation tests. Keep independent expectations sourced.

All other literals require review. Classes contain path, expression, kind
(math, index, schema, protocol, contract or fixture) and source. Expressions
identify a single literal or its enclosing expression. Exclusions map exact
files to generated or vendor. Git-visible Python, GDScript and C++ files outside the shared pack are inventoried. The src, tests, godot and include trees are also walked directly, along with declared roots. Declare every additional product root. Unknown code under
a root fails. Keep assets outside source roots or classify exclusions.
Treat changes to roots, classifications, bindings and exclusions as policy
changes requiring owner review.

Baseline entries contain fingerprint and reviewer. Exceptions contain
fingerprint, rationale, owner, review_date (ISO date) and evidence. Each
entry covers one occurrence. Copy identities from diagnostics only after
review. Retire stale entries in the same change. The gate never writes debt.
Protect the manifest through required review in CI.

Install parser versions from config/ci/requirements.txt for applicable languages.
A missing parser or incomplete parse blocks coverage. Do not activate until
the consumer verifier and CI have demonstrated failure and repair.

## Configuration and classification

For a config-backed owner, path and symbol name the accessor. Add a source
object with path and key. For project.godot the key includes its section,
for example tet4d/camera/outer_pitch_limit_rad. Require the accessor to return
ProjectSettings.get_setting with that exact key. For JSON use a slash path,
for example /settings/@settled_cells.opacity/min. The @ segment selects a
unique object by id. Declare the receiver as well, for example spec.data.
The accessor must read that field from that receiver. A registry selector
may link the id to a second JSON file through selector_path and selector_key.
A record with min, max and default must have finite ordered bounds and an
in-range default. Numeric values stay in product config. Syntax checks do
not establish which runtime object supplied a receiver.

Automatic classifications are deliberately narrow. Direct integer subscripts,
dividing pi by two, and literal process exit codes in recognized calls are
structural. An equal number in a tuning assignment still requires an owner.
Schema and protocol constants need a named declaration and reviewed source.
Independent contract and fixture classifications are confined to tests.
Classify the full expression so a change invalidates the review.

Godot extension descriptors, engine import metadata, cache products and
compiled framework binaries are data. Source files remain visible inside
cache directories. Unknown source, shaders without an adapter, parse errors
and unsupported macro bodies block verification alongside numeric findings.
Do not retire fingerprints on an incomplete scan.

## P1 review workflow

Run `./gov check --numeric-inventory --json` for a deterministic review report.
A nonzero exit means outstanding findings or validation failures. Group open
sites by subsystem, path and rule. Inspect the literal, line and fingerprint.
Role and confidence describe syntax evidence. Neither grants an exemption.
Avoid exposing raw source lines in reports. Store reports outside the consumer.

C++ supports pragma once, expression macros and empty braced parameter defaults.
The Godot extension export marker is a declaration annotation. The scanner
does not expand macros. Unsupported bodies and malformed syntax fail coverage.
GLSL parsing covers Godot shader files and includes. Normalize supported
uniform hints without dropping their numeric arguments. The grammar provides
numeric syntax coverage only. Compile and render through the product gate.

Use `./gov check --numeric-base COMMIT` in CI with a trusted full base commit
from the target branch. Baseline additions, occurrence increases and reviewer
changes require independent review. Missing comparison evidence blocks the
comparison. The normal scan still rejects new findings and stale entries.
The comparison never writes or approves a baseline. To bootstrap, review the
inventory and land approved entries through owner-controlled policy review.

For typed JSON accessors declare receiver and getter (number, angle or integer)
on the source. A key such as /orbit/pitch becomes a call with "orbit.pitch".
Integer accessors require integral data. These are syntax contracts. Validate
the receiver implementation through the consumer tests.

Inventory priorities distinguish likely tunables, possible test contracts and
unresolved expressions. Names and call sites are clues only. Reviewers must
confirm the actual semantics before approving each fingerprint. Locations
are line-based because normalized macro and shader syntax can shift columns.

### Per-literal review priorities

Classify each literal at its nearest boundary call. Distinguish direct unit
interval endpoints, collection bounds and single lower guards from nested
coefficients and product ranges. Route shader range metadata and test
expectations to contract or fixture review. Emit a stable review_reason for
each site and aggregate reasons alongside priorities. Keep ambiguous product
ranges and arithmetic inside bounds visible for tuning review.

These hints never grant ownership. Changing priority must preserve diagnostics,
fingerprints, multiplicity, baseline comparison and exit status. Check both
endpoints and the divisor in a normalized duration expression independently.

A factor repeated as a direct bound in the same call stays in tuning review,
including in tests. A repeated offset alone does not establish that signal.

### Local arithmetic and shared ownership candidates

Use operand position and surrounding identifiers to recognize saturation,
unit conversion, geometric division, index offsets, neutral state and
guards. Keep policy defaults, arbitrary ranges and embedded coefficients
visible. These review hints confer no exemption.

Report cross-file ownership candidates separately from site priorities.
Require a common semantic identifier or configuration key, compatible units
and a matching role. Report equal values and possible conflicts separately,
with paths, lines and fingerprints for manual review. Do not equate unrelated
values by magnitude or infer authoritative settings from frequency.

The inventory adds ownership_candidates. A repeated-value group contains
sites from multiple files with one normalized literal. A possible-conflict
group highlights differing values under a shared compound name or lookup
key. These groups can overlap. A verify-normalization group connects a
duration divisor in a unit clamp to a unique matching maximum. An omitted
unit is unknown, so inspect the maximum_unit before acting. Ambiguous
maxima and mismatched explicit units do not produce that link.

### Versioned review configuration

The shared pack owns policies/numeric_review.json. Keep syntax traversal,
ownership decisions and fingerprinting in Python. Load review vocabulary,
conversion and saturation rules, semantic aliases, confidence bands and
regression targets per scan. Validate the version and shape even without
inventory output. Invalid input produces NUMERIC_COVERAGE.

Projects can extend review vocabulary in numeric_ownership.json. Extensions
are additive and scoped to one scan. They cannot change thresholds, supply
regular expressions, approve a site or change baseline comparison. Check
default parity against the previous inventory and ownership groups.

For example, add this field to config/governance/numeric_ownership.json.

```json
{
  "review_extensions": {
    "tuning_names": ["gain"],
    "fixture_directories": ["specs"],
    "clamp_calls": ["cap_value"]
  }
}
```

Other supported additions are minimum_calls, maximum_calls, contract_calls,
getters and units. Use literal identifier fragments for tuning names.
Each call name must belong to only one boundary family. Fixture directories
match complete path components. The pack maps syntax roles to scores and
applies inclusive high and medium thresholds. Confidence describes syntax,
not a probability that a value needs configuration.

For labeled replays use review.policy.regression_passes with local_recall
and actionable_recall as fractions. Compare the full set of site fingerprints
and multiplicities separately. Ordinary scans have no ground truth labels
and do not apply recall thresholds.

## Release and adoption

The 1.9.0 candidate packages runtime 1.1.0, the versioned review policy,
portable tests and distribution controls. Export and verification do not
advance the active distribution. Replay the pinned candidate before promotion.
The [release checklist](../review/harness-1.9.0.md) covers dependency checks,
inventory review, CI integration, guarded installation and rollback.
