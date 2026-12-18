## ADDED Requirements

### Requirement: Reproducible code search fix
The public showcase SHALL demonstrate a code editor fix with bundled fictional source files, a controlled response order and no server or provider access.

#### Scenario: A stale result arrives last
- **WHEN** a visitor compares the original and fixed implementations
- **THEN** the original displays stale hits while the fixed version preserves only the latest query results

#### Scenario: Literal code search
- **WHEN** a visitor searches for punctuation or clears the query
- **THEN** the fixed version treats punctuation literally and clears stale results on empty input

### Requirement: Evidence tied to the displayed code
The offline recovery tests SHALL verify both integration paths with the same source modules used by the page.

#### Scenario: Missing or conflicting branch
- **WHEN** the second branch omits a patch or conflicts with the first
- **THEN** the session stays unchanged until targeted recovery and joint validation and the published facts match the observed checks and Git changes
