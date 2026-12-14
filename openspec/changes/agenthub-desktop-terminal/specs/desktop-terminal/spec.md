## ADDED Requirements

### Requirement: User-controlled Session terminal
The Windows desktop SHALL launch an interactive PowerShell in the verified Demo Session worktree only after explicit native user confirmation.

#### Scenario: Opening an idle Session
- **WHEN** a user selects the terminal menu and confirms the shown Session and directory
- **THEN** the desktop rechecks its owned API, selection and registered worktree before spawning a fixed shell
- **AND** an isolated local window accepts keyboard input, streams output, resizes and reports exit

#### Scenario: Invalid or changing context
- **WHEN** approval is cancelled, the Session changes during approval, or the target is archived, occupied, unmanaged or outside the expected workspace
- **THEN** no new shell is started

#### Scenario: Isolation and close
- **WHEN** the terminal is open
- **THEN** no workbench, preview, browser, Bot or HTTP interface can submit shell input
- **AND** closing the terminal or desktop releases the owned terminal and no transcript is stored by AgentHub
