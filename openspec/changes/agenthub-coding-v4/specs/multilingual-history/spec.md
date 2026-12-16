## ADDED Requirements

### Requirement: Reproducible multilingual repairs
The developer SHALL be able to reconstruct a historical failure and evaluate the upstream fix from offline data.

#### Scenario: Blind workspace
- **WHEN** a task is exported
- **THEN** only the symptom, instructions, notices and parent version source are provided, without test vectors, solution paths or Git history

#### Scenario: Independent checks
- **WHEN** a release is qualified
- **THEN** all three languages contribute ten distinct fixes each, every baseline exhibits a failing and a passing check, and every fixed case passes all checks

#### Scenario: Bounded iteration
- **WHEN** independent checks reveal a behavioral error
- **THEN** retain prior attempts, give category feedback followed by hints and stop after at most three attempts without contacting any provider in the offline workflow

#### Scenario: Operator-authorized paired measurement
- **WHEN** a developer explicitly authorizes a native evaluation
- **THEN** the existing CLI adapters operate on separate isolated Demo workspaces with the same per-task parent files, at most one launch per turn and two conditional repairs, while retaining the first score, terminal score and metered usage
