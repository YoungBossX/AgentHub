## ADDED Requirements

### Requirement: Select a preview element for a scoped modification request
A healthy local Demo preview SHALL offer an explicit pick mode without expanding iframe capabilities.

#### Scenario: Pick and preview
- **WHEN** the user activates picking and clicks a supported element
- **THEN** the element is highlighted without activating its normal click
- **AND** the user can try bounded colors, font size and radius, reset styles or cancel

#### Scenario: Draft a request
- **WHEN** the user adds a modification request to the conversation
- **THEN** only a validated structural locator, bounded geometry and style hints plus user-entered requirements are appended to that Session draft
- **AND** the preview resets and no message, model request or source edit is triggered automatically

#### Scenario: Lost context
- **WHEN** the preview reloads, changes, times out or closes
- **THEN** stale or unsolicited results cannot target another frame or draft
- **AND** unsupported previews retain their ordinary sandboxed behavior
