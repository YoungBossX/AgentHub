## ADDED Requirements

### Requirement: Inspect an Agent before assigning work

The workspace SHALL show contact details in the session sidebar and offer explicit
assignment and settings actions using the existing Agent and conversation model.

#### Scenario: Inspect an assignable contact

- **WHEN** the user opens a contact in the workspace sidebar
- **THEN** its description, capabilities, declared targets and assignment state are visible
- **AND** opening the contact does not change the composer or submit a task
- **AND** choosing the assignment action stages its existing mention in the current composer
- **AND** the settings action leads to the existing runtime settings or the specific custom profile

#### Scenario: Inspect a contact that cannot receive a mention

- **WHEN** the contact is a placeholder, a service, unavailable, or there is no active session
- **THEN** the contact remains inspectable and the details explain why assignment is unavailable
- **AND** the user cannot stage a mention from that contact
