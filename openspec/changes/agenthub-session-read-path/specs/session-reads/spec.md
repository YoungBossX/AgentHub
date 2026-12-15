## ADDED Requirements

### Requirement: Session refresh preserves evidence with bounded reads
The service SHALL preserve ordered, session-scoped events, messages, attachments, and artifact versions without retaining an idle request connection or issuing a query per artifact or regenerated attachment source in a bounded page.

#### Scenario: Reconnect to a long active session
- **WHEN** a client reconnects near the end of the global event history
- **THEN** high-water and bounded replay use indexed reads with timestamp and ID ordering
- **AND** sparse sessions still receive all their events through the captured cursor

#### Scenario: Read a conversation with versions and regenerated messages
- **WHEN** a client opens a session
- **THEN** the service keeps version order, redaction, attachment ownership, page boundaries and isolation even when a parent is outside the current page


#### Scenario: Clients distinguish streaming contracts
- **WHEN** clients generate code from the local OpenAPI document
- **THEN** all operations have distinct stable IDs, including the unsupported GET and DELETE methods on the read-only document gateway
- **AND** those two methods continue to return 405 and allow only POST
