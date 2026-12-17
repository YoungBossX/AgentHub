## ADDED Requirements

### Requirement: Reproducible refund walkthrough
The example SHALL enforce amount, version, role and retry rules on fictional orders without initiating payments or calling providers.

#### Scenario: Split refund and retry
- **WHEN** a support operator retries an identical request and a reviewer approves it
- **THEN** only one refund is recorded and the remaining amount reflects a single deduction

#### Scenario: Invalid state
- **WHEN** an operator exceeds the remaining amount, uses the wrong role or acts on stale data
- **THEN** the ledger remains unchanged

### Requirement: Traceable showcase
The project SHALL separate offline workflow evidence, simulated payments and historical live CLI runs.

#### Scenario: Failed branch
- **WHEN** one simulated CLI fails to supply a patch
- **THEN** the isolated session remains unchanged until retrying only that branch and verifying the combined changes

#### Scenario: Static walkthrough
- **WHEN** a visitor reads the homepage on a narrow or wide screen
- **THEN** screenshots and linked instructions explain how to reproduce the local case without a public API
