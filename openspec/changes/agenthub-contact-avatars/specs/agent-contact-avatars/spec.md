## ADDED Requirements

### Requirement: Consistent Agent portraits

The workbench SHALL use a shared portrait style for Agent identities. Portraits
SHALL be decorative when the display name is present.

#### Scenario: Recognizing an Agent in a conversation

- **WHEN** a contact and its chat message are shown
- **THEN** the two surfaces show the same portrait
- **AND** built-in roles can be distinguished by different accents and symbols
- **AND** the portrait of a custom Agent stays stable when its display name changes

#### Scenario: Showing a message with an unknown sender

- **WHEN** a historical Agent message has no matching contact
- **THEN** the message remains readable with a neutral portrait
