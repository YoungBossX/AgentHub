## ADDED Requirements

### Requirement: Traceable decision examples
The public showcase SHALL identify the source of each decision and separate independent runs.

#### Scenario: Model planning
- **WHEN** a reader selects the task plan
- **THEN** the view distinguishes user constraints from the recorded planner rationale and shows a bounded change and a static review with no test execution

#### Scenario: Scheduling
- **WHEN** a reader selects any of the six measured cases
- **THEN** the view identifies the rule-based recommendation and shows the recorded CLI intervals relative to the measured delivery

#### Scenario: Repair
- **WHEN** a reader changes rounds
- **THEN** feedback, observed behavior and original and supplemental checks refer to the same model delivery, verified by consecutive candidate fingerprints

#### Scenario: Reproduction
- **WHEN** the archived evidence or the public record drifts
- **THEN** the offline showcase check fails without starting models or exposing workspace data
