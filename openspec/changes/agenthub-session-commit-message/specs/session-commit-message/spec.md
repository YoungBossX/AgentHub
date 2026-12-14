## ADDED Requirements

### Requirement: Confirmed staged commit suggestion
The system SHALL provide an optional, version-bound no-tool Planner suggestion from
the complete visible staged Demo diff, without executing a Git mutation.

#### Scenario: User reviews a partially staged file
- **WHEN** a user previews generation on a Session branch
- **THEN** the UI shows the destination and files before sending anything
- **AND** a one-use confirmation sends only staged paths, status and diffs with fixed instructions
- **AND** the user may adopt and edit the suggestion before separately confirming a local commit

#### Scenario: Input or destination is unavailable or changes
- **WHEN** a staged set is hidden, protected, empty, too large, outside Planner scope or stale, or Planner settings change
- **THEN** generation is blocked or the late response is discarded
- **AND** a failed or malformed response never replaces manual text or triggers a retry, commit or push
