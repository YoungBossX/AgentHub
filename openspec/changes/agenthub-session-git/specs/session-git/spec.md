## ADDED Requirements

### Requirement: Session-local Git workbench
The service SHALL allow explicit local Git actions only in the registered canonical demo Session worktree, under the Session's own branch namespace, without changing adapter permissions. It SHALL check the reviewed revision before mutation and block concurrent execution, unresolved Git operations and unsafe staged content.

#### Scenario: Save selected changes
- **WHEN** the user creates a Session branch, stages a reviewed demo file and confirms a local commit with a message
- **THEN** only the staged version is committed, unstaged edits remain and the branch and commit are visible in history

#### Scenario: Protect other work
- **WHEN** another run is pending, the reviewed snapshot changes, or a request targets another Session or protected content
- **THEN** the service refuses the unsafe operation without publishing data or changing the primary checkout

#### Scenario: Change branches
- **WHEN** the user confirms switching between Session branches
- **THEN** the switch requires a clean worktree and a bounded demo-only change, without forcing checkout or overwriting ignored files
