## ADDED Requirements

### Requirement: Verifiable recovery replay
The static product showcase SHALL distinguish failed branch retry from conflict rework, identify simulated inputs, and expose only deterministic facts from isolated runs.

#### Scenario: Missing patch
- **WHEN** the role branch does not deliver its first patch
- **THEN** the session stays unchanged until that branch alone is retried and joint checks pass

#### Scenario: Conflicting patches
- **WHEN** both branches complete but submit competing implementations of the amount module
- **THEN** the conflict blocks integration without modifying the session and an explicit rework limited to the role module allows a verified join

#### Scenario: Evidence consistency
- **WHEN** the offline tests exercise the two paths
- **THEN** the page data matches observed run states, changed files, attempts, session state and combined checks without exposing paths on the host or provider data

#### Scenario: Accessible replay
- **WHEN** a reader switches cases or navigates steps by keyboard on desktop or mobile
- **THEN** the highlighted branches, operator action and session result agree with the current step
