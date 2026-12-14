## ADDED Requirements

### Requirement: Explicit session source archive
The system SHALL return an archive of fixed built-in template files only from a registered canonical session HEAD. It SHALL refuse unsupported targets, missing ownership, unsafe or oversized sources, and exclude links and ignored entries. The UI SHALL disclose the limits before download and never initiate transfers on session changes.

#### Scenario: User downloads an archive after changes
- **WHEN** the user explicitly downloads a built-in target in Results
- **THEN** the ZIP identifies the session HEAD, contains only allowed tracked files from that commit, and excludes edits outside that snapshot

#### Scenario: Wrong ownership or unsupported target
- **WHEN** the session worktree binding is invalid or a non-demo target is requested
- **THEN** no archive or local path is returned
