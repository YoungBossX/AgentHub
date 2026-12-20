## ADDED Requirements

### Requirement: Durable direct follow-ups
The workspace SHALL persist ordered, editable, withdrawable follow-ups for an identified direct writer, with a fixed offline migration, version checks, explicit dispatch authority and pause on failure.

#### Scenario: Running CLI
- **WHEN** an operator adds follow-ups during a turn
- **THEN** only the next eligible item is dispatched after verified completion, or after an explicit stop and recovery decision, without claiming live delivery to a non-interactive CLI

#### Scenario: Stale owner
- **WHEN** a target, provider, identity or prior attempt changes
- **THEN** the queue stops instead of replaying a follow-up into the changed scope

#### Scenario: Private Windows workspace for the first direct turn
- **WHEN** the server creates a new managed project on Windows
- **THEN** the private directory explicitly grants the current user, local administrators and SYSTEM access to its descendants, without inheriting broad grants, changing existing paths or relaxing CLI sandbox restrictions

### Requirement: Reviewed handoff
The workspace SHALL bind a cross-provider handoff to a specific latest attempt, a bounded handoff preview and a compatible recipient.

#### Scenario: Transfer
- **WHEN** a user confirms the unchanged handoff
- **THEN** a new isolated CLI conversation receives only approved evidence and never the other provider's native session identity

#### Scenario: Earlier instructions refer to a different file
- **WHEN** the prior turn asked to modify one file but the operator assigns a different file to the recipient
- **THEN** the prior request and patch appear only in the quoted history, the new assignment is a separate final instruction, and a no-change response cannot count as a successful edit

### Requirement: Grounded discussion
The server SHALL limit discussion evidence to explicitly selected, current source ranges in the assigned managed snapshot.

#### Scenario: Change after preview
- **WHEN** a selected file changes before a turn
- **THEN** the old approval cannot send the changed content

### Requirement: Collaborative development
The workspace SHALL support identity-bound consultation, delegation and operator decisions at controlled worker boundaries without granting nested or open-ended calls.

#### Scenario: Request for help
- **WHEN** an approved split worker requests assistance
- **THEN** the owner waits for the dependency and resumes with the answer subject to limits, revocation and cycle checks

### Requirement: Local repair
The system SHALL preserve successful current peers during a separately authorized repair of a failed or conflicting split worker.

#### Scenario: Retry
- **WHEN** the operator confirms a compatible replacement and unchanged base
- **THEN** only the affected worker restarts and stale candidates cannot be applied

### Requirement: Independent evaluation
The server SHALL expose auditable checks bound to specific candidate inputs using fixed offline profiles, distinguish unavailable checks and require human delivery.

#### Scenario: Competing or composed changes
- **WHEN** the operator requests checks
- **THEN** a comparison or combined report explains verified results and any recommendation without executing repository scripts or applying the patch
