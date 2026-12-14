## ADDED Requirements

### Requirement: Supervised local desktop development
AgentHub SHALL provide a Windows x64 Electron development entry point that uses
the installed local services and the existing browser workbench.

#### Scenario: Open the same coding session in both clients
- **WHEN** the desktop launcher has verified both owned services over loopback
- **THEN** the sandboxed desktop window loads the existing workbench
- **AND** the browser action opens the same local instance and current session
- **AND** both clients can inspect the same TaskRun and its real Git Diff

#### Scenario: Startup failure and closure
- **WHEN** a selected port is occupied, a service fails startup, or a different HTTP server responds
- **THEN** the desktop does not load the unverified page and reports the failure
- **AND** the launcher stops only its own children
- **AND** standard shutdown allows the API to clean up before bounded termination
- **AND** a restart retains stored sessions and worktrees

#### Scenario: Desktop renderer boundary
- **WHEN** the workbench requests a top-level navigation or a new window
- **THEN** the desktop window remains on the verified local Web origin
- **AND** the renderer has no direct Node, file system or process access
- **AND** existing sandboxed local preview frames can load on their assigned port
