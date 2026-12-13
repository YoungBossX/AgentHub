## ADDED Requirements

### Requirement: Ledger queries select bounded evidence
The ledger SHALL preserve the existing per-session summary and tie-breaking
rules without instantiating the historical Task/TaskRun collection.

#### Scenario: Rebuild a long session ledger
- **WHEN** a ledger is refreshed for a session with many tasks and runs
- **THEN** the service SHALL query the latest scoped task, run, output evidence,
  and last successful adapter without loading previous task and run records.
- **AND** the ledger SHALL preserve role ordering, behavior when evidence is
  missing, and isolation from other sessions with identical timestamps.
