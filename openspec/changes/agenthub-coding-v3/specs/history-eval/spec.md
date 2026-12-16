## ADDED Requirements

### Requirement: Historical defect replay
The operator SHALL be able to measure repairs of public historical bugs without revealing fixes in the workspace.

#### Scenario: Source integrity and independent controls
- **WHEN** the offline benchmark is qualified
- **THEN** parent and fixed modules match pinned Git blobs, each parent fails behavioral tests, each upstream fix passes all checks, and no upstream build or test command is executed

#### Scenario: Independent diagnosis
- **WHEN** a candidate receives a task
- **THEN** expose symptoms and a bounded source directory with no upstream history, expected values, grader, target file hints or fixed sources, and score behavioral success separately from overlap with upstream edits

#### Scenario: Bounded feedback
- **WHEN** a complete independent check reports behavioral failures
- **THEN** allow at most two follow-ups on the same workspace with graduated feedback, retain all attempts and reject partial, repeated or out-of-budget evidence
