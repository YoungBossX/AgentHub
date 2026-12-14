## ADDED Requirements

### Requirement: Direct coding Bot session continuity
The server SHALL keep the default temporary CLI mode and permit explicit new or
resume only for a custom direct coding Bot in its assigned built-in Demo Session.

#### Scenario: Restart
- **WHEN** a matching Bot resumes after a successful saved run and a runtime restart
- **THEN** the server supplies exactly that provider-issued UUID under the original containment options

#### Scenario: Isolation
- **WHEN** identity, provider, permissions, instructions, target or worktree do not match
- **THEN** the server rejects continuation without selecting a global latest conversation

#### Scenario: Expired session
- **WHEN** continuation fails or the provider returns a different identity
- **THEN** the attempt fails visibly without a silent new conversation or second launch
- **AND** an explicit new conversation remains possible
