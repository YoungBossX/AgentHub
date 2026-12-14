## ADDED Requirements

### Requirement: Observe multiple Bots in one Session
The workbench SHALL provide a dockable, read-only view of separate Bot identities and their current task attempts in the selected Session.

#### Scenario: Two Bots share a role
- **WHEN** distinct profiles share an executor or name
- **THEN** their cards remain separate, and multiple tasks of the same Bot stay together
- **AND** the user can filter tasks by request and state and focus selected Bot cards

#### Scenario: Retry and observation
- **WHEN** a new attempt starts or an older event arrives
- **THEN** only the latest matching attempt contributes events and Diff links
- **AND** queueing, approvals, collaboration waits, failures and scripted execution are distinguishable from active native work
- **AND** task status is derived from the task snapshot, not inferred from event text

#### Scenario: Inspect without executing
- **WHEN** the user docks the monitor or jumps to a task or its Diff
- **THEN** the existing Session subscription, controls and inspector are reused
- **AND** monitoring starts no task, model call, polling loop or additional event stream
