## ADDED Requirements

### Requirement: Bounded managed project inventory
The server SHALL accept up to 2,048 approved file candidates totalling at most
16 MiB in a managed project and reject ambiguous or oversized inventories.
The 512 KiB per-file budget, demo budgets, protected paths, plaintext checks,
and existing patch restrictions SHALL remain in effect.

#### Scenario: Large approved repository
- **WHEN** a registered repository exceeds the demo inventory limit
- **THEN** the operator can import, browse and evaluate an authorized snapshot within the project limits without modifying the source repository

#### Scenario: Concurrent writes in wide Windows directories
- **WHEN** multiple workers independently prepare large, flat checkouts
- **THEN** a capture may distribute sibling checks across the existing bounded process pool and request the slot again if a prior pass ran serially
- **AND** at most one pool is active, no capture waits for the slot, all observation barriers and preparation deadlines remain in force, and differing names, kinds or incomplete batches invalidate the capture

### Requirement: Incremental candidate checks
The server SHALL check small language groups in full. For larger groups it
SHALL prioritize changed files, contract roots, local imports, reverse
consumers and their dependencies. No project code or configuration SHALL run
in the static workers. Reports SHALL identify the checked files, their size,
the language inventory, and limitations of static resolution.

#### Scenario: Large independent or combined candidate
- **WHEN** changes affect part of a large approved snapshot
- **THEN** the compiler checks the relevant files without collecting unrelated diagnostics and a broken consumer is visible

#### Scenario: Consumers span multiple syntax batches
- **WHEN** JS or TS imports are resolved and the entire affected set fits 256 files and 2 MiB
- **THEN** the server checks types together within the same time budget after successful syntax batches of at most 64 files and 512 KiB
- **AND** exhausting the separate type budget preserves syntax results and leaves the type check incomplete

#### Scenario: Incomplete evidence
- **WHEN** the dependency index is unavailable, resolution is incomplete or a budget is exceeded
- **THEN** changed files still receive bounded syntax checks where possible, missing evidence cannot be counted as passing, and no incomplete candidate is recommended

#### Scenario: Incomplete test dependencies
- **WHEN** an affected JS/TS test imports an unavailable framework but other modules form a resolved subset within the type budget
- **THEN** the report can identify a concrete type error in that subset and names the files checked for types
- **AND** unresolved modules and their transitive callers are excluded from that subset, so a clean subset never suffices for a complete pass

### Requirement: Current evidence and human control
Reports SHALL be bound to the exact verified batch, candidate bytes, base and
policy. The server SHALL recheck this binding after evaluation. No evaluation
SHALL apply a patch, initiate an Agent run or authorize arbitrary commands.

#### Scenario: Changed inputs
- **WHEN** a branch, candidate, working snapshot or policy changes
- **THEN** a stale report cannot be published or used as a current recommendation

### Requirement: Declarative project tests
The operator SHALL be able to select project-specific behavior and regression
cases from a single bounded agenthub.tests.json in the approved baseline.
Cases SHALL be restricted to named pure functions in existing approved files,
small scalar arguments and exact expected outputs. Test results SHALL include
the manifest identity and counts, without returning test inputs or source.

#### Scenario: Project cases on candidate code
- **WHEN** the operator selects project cases for a comparison or split batch
- **THEN** the same frozen cases check the updated candidate bytes using the fixed non-executing workers

#### Scenario: Invalid, altered or unsupported tests
- **WHEN** a case is unverifiable or the candidate attempts to replace the tests
- **THEN** the report identifies unavailable or failed checks without executing arbitrary code or recommending an unchecked result

### Requirement: Explicitly authorized project test execution
Server-side project test execution SHALL be disabled by default and separate
from non-executing profiles. The only supported runners SHALL be Node built-in
tests for a managed frontend and Python standard-library unittest for a managed
backend. The server SHALL determine all test paths from the verified baseline.
It SHALL reject changed tests, oversized or empty selections, arbitrary commands,
extra flags and user-supplied paths. Source and evidence SHALL remain local.

#### Scenario: Review then run
- **WHEN** an operator opts in and requests an isolated review
- **THEN** the server returns test files, runner, limits, immutable image, candidate snapshot identities and a time-limited single-use ticket without starting a container
- **AND** a new confirmation bound to this review is required for every execution, even for the same input

#### Scenario: Disposable read-only project
- **WHEN** a matching confirmation is consumed
- **THEN** each candidate is tested in a distinct local Linux container with a pinned existing image, no network or host mounts, no extra capabilities, no writable project files for the test user and fixed time, memory, CPU, output and process limits
- **AND** project data is streamed without a host staging directory, dependencies are never installed and no native fallback is available

#### Scenario: Evidence and cleanup
- **WHEN** a test fails, times out, skips, returns empty or malformed output, or the required environment cannot be verified
- **THEN** the UI cannot represent the incomplete or failed attempt as successful and the server never publishes untrusted test output
- **AND** cleanup targets only the verified container from this attempt on the pinned daemon, including on failure
- **AND** stale receipts and project test results cannot autonomously select or apply a candidate
