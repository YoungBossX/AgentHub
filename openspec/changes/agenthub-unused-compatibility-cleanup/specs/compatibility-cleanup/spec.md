## ADDED Requirements

### Requirement: Preserve active workspace contracts during internal cleanup

AgentHub SHALL continue serving the existing workspace API and preserve its runtime behavior when unused internal helpers and Web-only wrappers are removed.

#### Scenario: Execute and inspect a workspace task after cleanup

- **WHEN** an existing client submits or reads a workspace task
- **THEN** the active dispatcher, queue and target-lock checks continue handling the run
- **AND** the current Diff and applicable artifact history remain available through the existing API

#### Scenario: Open current workspace settings after cleanup

- **WHEN** the Web client opens the Agent directory or applies project provisioning
- **THEN** it continues using the current directory and provisioning endpoints
- **AND** the previously supported server routes remain registered
