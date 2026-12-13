## ADDED Requirements

### Requirement: Workbench actions preserve the intended session
The workbench SHALL use a newly created Session's ID when the user creates a
task workspace, and preserve session provenance when navigating to settings.

#### Scenario: Create a new task workspace with existing sessions
- **WHEN** a user requests a new task workspace
- **THEN** the workbench SHALL request a new Session and open the returned ID only after success.
- **AND** an explicitly selected but unavailable new Session SHALL NOT fall back to an old Session for sending.

#### Scenario: Follow Agent creation settings links
- **WHEN** Agent creation was opened from a specific conversation and the user visits runtime settings or returns from creation
- **THEN** the link SHALL preserve the originating conversation rather than silently switching to the workspace overview.

### Requirement: Direct Bot target checks precede message writes
The service SHALL apply the existing supported-target rule for an explicit single
Bot before accepting a request that would create an assignment.

#### Scenario: Send to an unsupported direct target with an attachment
- **WHEN** the Bot cannot execute on the current target and the request would assign work
- **THEN** the request SHALL be rejected without persisting a user message, binding its attachments, or creating a task.
