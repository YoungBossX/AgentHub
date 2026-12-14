## ADDED Requirements

### Requirement: Preview and confirm a Session merge
The service SHALL preview an existing same-Session branch or a user-requested fetch of the same named remote branch without updating the active worktree, index or refs. It SHALL require a clean idle Session, bounded safe history, an unexpired preview, unchanged inputs and an explicit decision for each conflicting file before applying a fast-forward or a two-parent merge.

#### Scenario: Fast-forward a Session branch
- **WHEN** a user confirms a reviewed incoming descendant
- **THEN** the Session branch advances to that commit without changing the primary checkout or publishing

#### Scenario: Resolve divergence
- **WHEN** two branches diverge
- **THEN** non-overlapping edits merge automatically and conflicts show the base and both versions for explicit resolution before a two-parent commit

#### Scenario: Fail closed
- **WHEN** a source changes, the worktree is busy or dirty, or either side introduces protected history
- **THEN** the service refuses to apply the review without altering the current branch or overwriting local edits

#### Scenario: Publish after integration
- **WHEN** a separate push is requested for a merged branch
- **THEN** the service validates all outgoing ancestry and retains the original remote comparison and confirmation requirements
