## ADDED Requirements

### Requirement: Independent preparation and execution deadlines

The run engine SHALL apply a server-owned deadline to guarded adapter preparation and start the adapter runtime budget at adapter creation after the final launch checks.

#### Scenario: Scope capture outlasts the adapter budget

- **WHEN** the engine finishes preparation within its deadline and proves current execution ownership
- **THEN** the adapter receives its full configured runtime budget
- **AND** standard scope validation and Diff finalization still apply

#### Scenario: Preparation expires

- **WHEN** the preparation deadline expires before adapter creation
- **THEN** the adapter is not launched and the owned run fails with `TASK_RUN_PREPARATION_TIMEOUT`
- **AND** diagnostics identify preparation as the timed-out phase

#### Scenario: Ownership changes during cancellation

- **WHEN** a run loses execution ownership while the timed-out operation is being drained
- **THEN** the former owner cannot write a timeout result for the replacement owner

#### Scenario: The adapter runs past its own deadline

- **WHEN** the adapter runtime deadline expires
- **THEN** the supervisor follows the existing cancellation and cleanup path
- **AND** the owned run fails with `TASK_RUN_TIMEOUT`
