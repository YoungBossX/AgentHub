## ADDED Requirements

### Requirement: Blind compound repairs
The developer SHALL be able to reproduce and score two-site repository repairs offline.

#### Scenario: Export a fresh exercise
- **WHEN** a new exercise is prepared
- **THEN** provide all tracked paths, sanitized test data and symptoms, without history, solution locations, evaluator files or hidden checks

#### Scenario: Qualify the exercise
- **WHEN** a corpus is qualified
- **THEN** verify that each individual fault and their combination fail, that the original reference passes, and that a separate unrelated behavioral regression blocks success

#### Scenario: Attempt a repair
- **WHEN** a candidate changes only existing source modules
- **THEN** score the full repository probe suite, record cumulative revisions and give bounded feedback for up to three attempts without launching models or executing project scripts


#### Scenario: Authorized paired trial
- **WHEN** an operator explicitly authorizes all twelve matched pairs
- **THEN** dispatch isolated workspaces through the existing adapters with a ceiling of 36 launches each, allow repairs only after complete failed behavioral grading, preserve ungraded assignments, and audit first and final outcomes separately
