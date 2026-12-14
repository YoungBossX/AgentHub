## ADDED Requirements

### Requirement: Stable worker identity
The service SHALL deduplicate mentions by identity, route each selected worker
independently and preserve existing permission, target and dependency checks.

#### Scenario: Two writers for one target
- **WHEN** two distinct selected profiles share an execution policy
- **THEN** each receives its own task and the second waits for the first
- **AND** a target reviewer follows the most recent writer for that target

#### Scenario: Ambiguous or unsafe assignment
- **WHEN** a user selects multiple direct recipients, multiple coordinators,
  a disabled Bot or an unauthorized target
- **THEN** the system rejects the assignment without creating partial tasks

### Requirement: Independent Bot settings
Users SHALL be able to configure personal instructions, duty, memory notes and
compatible CLI settings per profile and reuse groups by stable profile ID.

#### Scenario: Identity isolation
- **WHEN** two same-duty Bots run under different configurations
- **THEN** each receives only its own private notes and launch settings
- **AND** editing an alias does not reassign another Bot's saved membership
