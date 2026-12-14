## ADDED Requirements

### Requirement: Explore current Session sources
The workbench SHALL offer a dockable file explorer for the registered canonical built-in Demo worktree with scoped paths and bounded text previews.

#### Scenario: Browse before an Agent run
- **WHEN** the user opens Files in a Demo Session without a Diff
- **THEN** they can expand directories, filter paths, inspect current tracked and untracked text, copy relative paths and refresh
- **AND** ignored, protected, sensitive, linked, binary, oversized and foreign sources are unavailable
- **AND** a late result cannot replace the current Session or file

#### Scenario: Change a text file
- **WHEN** a user proposes an edit, creation, copy, move or deletion with a matching completed execution Diff
- **THEN** only allowed target text in existing directories can be prepared and destinations must be absent
- **AND** exact paths and the proposed difference are presented for explicit application through bounded user edits
- **AND** changed versions, ownership or active execution prevent unsafe writes, and original Agent evidence stays immutable
