## ADDED Requirements

### Requirement: Isolated parallel coding group
Independent writers SHALL use separate registered worktrees at one clean baseline.
The dispatcher SHALL preserve provider limits, scope checks and approvals.

#### Scenario: Same target
- **WHEN** two group members have independently verified worktrees
- **THEN** their adapter intervals may overlap even on one built-in target
- **AND** shared or unrelated writers remain excluded

#### Scenario: Join
- **WHEN** all current writer attempts complete
- **THEN** the coordinator validates combined patches before canonical promotion
- **AND** only verified integration unlocks reviews and successful summaries

#### Scenario: Failure
- **WHEN** a branch fails, a patch conflicts or validation fails
- **THEN** canonical files stay intact and independent evidence is retained
- **AND** retrying a failed branch does not restart successful siblings

#### Scenario: Recover a blocked integration
- **WHEN** a user selects a writer with the current conflict and attempt IDs
- **THEN** only that writer starts a fresh isolated attempt on the original baseline
- **AND** a stale conflict request cannot start another attempt
- **AND** retrying integration alone reuses the latest completed writer attempts

#### Scenario: Review multiple patches on the same target
- **WHEN** a native reviewer receives an integrated target
- **THEN** its input references all current branch Diffs for that target and the integration receipt
- **AND** a stale scheduler update cannot erase the recorded join outcome
