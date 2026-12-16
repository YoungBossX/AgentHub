## ADDED Requirements

### Requirement: Reproducible local evaluation
The operator SHALL be able to validate a frozen split, run offline cases and inspect machine-readable and human-readable results without contacting a model.

#### Scenario: Regression gate
- **WHEN** CI or a developer runs the standard suite
- **THEN** all 310 registered cases must be collected exactly once and pass, with missing, failed and skipped cases visible, and with no reserved cases executed

#### Scenario: Reserve isolation
- **WHEN** reserve evaluation is explicitly selected
- **THEN** only the 30 reserved cases run and their score stays separate; duplicate identifiers and normalized prompt overlap are rejected

#### Scenario: Measured performance
- **WHEN** a compatible baseline is selected
- **THEN** report pass regressions and elapsed time drift, gate configured thresholds, never infer missing token counts and keep previously audited provider evidence distinct from offline scores
