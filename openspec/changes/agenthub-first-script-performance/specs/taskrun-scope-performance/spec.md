## ADDED Requirements

### Requirement: Faster first scripted write with complete evidence
The workbench SHALL reduce first-write latency on a large Windows checkout
without relaxing scope or validation. Every write SHALL retain independent
complete before and after snapshots, protected control checks, Git layers,
path and descriptor checks and the existing completion gates.

#### Scenario: First edit in a new session
- **WHEN** a user requests a scripted button change on the built-in demo
- **THEN** the authorized file changes and a nonempty Diff is available after validation
- **AND** the measured median time is lower than for matching baseline runs

#### Scenario: Unstable or incomplete collection
- **WHEN** an entry changes identity, a required observation fails or a pass disagrees
- **THEN** the capture is unavailable and cannot authorize successful completion

#### Scenario: Unchanged input
- **WHEN** both collectors observe the same stable worktree and control key
- **THEN** ordinary, staged, missing, untracked, empty and protected evidence agrees
- **AND** subsequent mutations must be freshly observed

#### Scenario: Offline browser validation
- **WHEN** the Windows validation browser renders the intercepted build output
- **THEN** it requests no hostname resolution and closes normally after both viewports
- **AND** attempted external HTTP or WebSocket activity still fails the checks
