## ADDED Requirements

### Requirement: Independent diagnostic recheck
The operator SHALL preserve frozen scores and verify the new results independently.

#### Scenario: Qualify before execution
- **WHEN** the offline rehearsal runs
- **THEN** reference repairs pass, the two archived candidates reproduce the supplemental differences, and no CLI is contacted

#### Scenario: Run an approved recheck
- **WHEN** the qualified operator opts in outside CI
- **THEN** run at most one attempt per designated cell with fresh isolated inputs, four Claude Code launches at most with a 2.50 USD CLI parameter and two Codex launches at most, without retry or solution disclosure

#### Scenario: Distinguish failures
- **WHEN** a structured Claude result signals budget or turn exhaustion
- **THEN** retain usage and emit the corresponding stable error code without inferring the cause of historical failures from cost

#### Scenario: Assess a delivery
- **WHEN** an eligible patch is graded
- **THEN** require all original checks plus applicable precision or grayscale checks and report channel and hexadecimal deviations separately
