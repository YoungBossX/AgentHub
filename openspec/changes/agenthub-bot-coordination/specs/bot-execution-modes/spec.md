## ADDED Requirements

### Requirement: Bot execution mode is a persisted routing decision
The system SHALL support a per-message choice of single-Bot or coordinator-led
execution without changing the original request or the existing provider and
permissions model. A client omitting the field SHALL retain the legacy routing.

#### Scenario: Assign a single execution Bot
- **WHEN** a user sends a direct request with exactly one enabled execution Bot
- **THEN** the system SHALL use the direct assignment path without invoking the Planner and keep the existing task-start rules.

#### Scenario: Reject ambiguous direct routing
- **WHEN** a direct request does not identify exactly one available execution Bot
- **THEN** the system SHALL reject it before storing the message or its attachment bindings.

#### Scenario: Run coordinated work
- **WHEN** a user sends a coordinated request
- **THEN** the orchestrator SHALL receive it, and any explicitly selected execution Bots SHALL enter the existing validated group workflow with its dependency checks and result summary.

#### Scenario: Retain the chosen mode when regenerating
- **WHEN** a user regenerates a saved request
- **THEN** the system SHALL retain the persisted execution mode and revalidate Bot availability.

### Requirement: Workbench exposes the two execution modes
The workbench SHALL offer a labeled execution mode control and mode-specific
composer instructions. Selecting a mode SHALL NOT send a message or start a run.

#### Scenario: Send from a chosen mode
- **WHEN** a user selects a mode, then sends a request
- **THEN** the workbench SHALL send the explicit mode alongside the request, existing message references, attachments, and selected Skills.
