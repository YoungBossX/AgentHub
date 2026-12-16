## ADDED Requirements

### Requirement: Independent coding evaluation
The operator SHALL be able to check a versioned set of programming tasks against fixed behavior outside the editable repository.

#### Scenario: Offline qualification
- **WHEN** qualifying a batch
- **THEN** each starter compiles and fails behavior, each reference passes, expected values stay outside the demo, and no provider starts

#### Scenario: Paired native run
- **WHEN** an operator explicitly authorizes a qualified batch
- **THEN** run at most one invocation per task and provider in a fresh isolated repository and database, retain failures, bound each provider to twelve starts, validate the changed file independently and report coverage, success, elapsed time, manual interventions and usage without imputing missing values
