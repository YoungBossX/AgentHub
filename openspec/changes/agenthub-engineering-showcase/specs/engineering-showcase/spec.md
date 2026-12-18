## ADDED Requirements

### Requirement: Reproducible second-pass comparison
The showcase SHALL compare the same first candidate with its independent cross-CLI continuation and distinguish policy replay from measured runs.

#### Scenario: First delivery
- **WHEN** a case starts
- **THEN** both faults and each partial repair fail independent checks before any authorized calls and the original tree passes

#### Scenario: Handoff
- **WHEN** a first patch is eligible
- **THEN** a separate workspace starts from that exact candidate without test feedback, an unchanged review retains the first patch and missing or failed runs remain visible

#### Scenario: Public evidence
- **WHEN** a reader explores the example or changes strategy
- **THEN** the view identifies real and simulated results, scope, costs and checks, with offline verification against the recorded candidates
