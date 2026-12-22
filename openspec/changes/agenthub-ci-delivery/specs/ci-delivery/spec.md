## ADDED Requirements

### Requirement: Change-aware checks
CI SHALL validate actual changes on maintained branch pushes and pull requests. It SHALL keep manual full verification.

#### Scenario: Pure presentation change
- **WHEN** every changed path is a recognized documentation file or every path is a published homepage asset
- **THEN** only the appropriate fast checks run, including the interactive examples for README and homepage changes

#### Scenario: Full verification
- **WHEN** code, CI, mixed or uncertain inputs change, or a manual check is requested
- **THEN** both Ubuntu and Windows checks run with the existing platform and nine-scenario browser gates
- **AND** each Linux API case belongs to exactly one group, including new modules, and one group observes all frozen Agent Eval cases
- **AND** a failed, cancelled or unexpectedly skipped required job cannot qualify for deployment

### Requirement: Verified Pages delivery
The homepage SHALL be published only from the same successful, current V1 commit using the explicit public file list.

#### Scenario: Failed or obsolete change
- **WHEN** the required checks fail, the head advances, or the event is a pull request or another branch
- **THEN** the workflow does not publish

#### Scenario: Eligible change
- **WHEN** the current V1 push affects the site or a manual full verification explicitly requests publishing
- **THEN** the workflow packages only the existing approved homepage and images and grants deployment permissions only for publishing
- **AND** container qualification is never started by this delivery path
