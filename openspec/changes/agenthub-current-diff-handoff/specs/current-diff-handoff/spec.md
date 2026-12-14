## ADDED Requirements

### Requirement: The current upstream write owns the review handoff

Dependency context SHALL use the current completed attempt of each same-session dependency. A native group review with a same-target writer dependency SHALL bind its review input and result to that writer's ready, versioned Diff. Missing or changed evidence SHALL fail closed.

#### Scenario: A writer is retried

- **WHEN** a writer has an older completed run and a newer queued or unsuccessful attempt
- **THEN** the older handoff is excluded from dependency context.
- **AND THEN** after the retry completes, the downstream review receives only the retry's current Diff for that dependency.
