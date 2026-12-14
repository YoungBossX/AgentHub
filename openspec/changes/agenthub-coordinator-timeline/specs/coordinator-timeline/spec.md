## ADDED Requirements

### Requirement: Read-only coordinated attempt timeline
The system SHALL expose a bounded, non-consuming timeline only for a verified
explicit group in the requested Session. The request, plan, and all task
identities SHALL agree. Looking at the history SHALL NOT start work, approve
a prompt, retry, modify the database, or expose raw event payloads.

#### Scenario: Approval or historical failure
- **WHEN** a group task fails and its replacement is waiting for approval
- **THEN** the current task SHALL show the latest approval wait even if the caller filters history to the failed attempt.

#### Scenario: Replay, reload, and pagination
- **WHEN** a fresh reader asks for a page of historical events
- **THEN** the system SHALL return newest-first persisted events, bounded to 100 and ordered by timestamp then event ID, with no duplicate rows when newer events arrive during backward paging.

#### Scenario: Wrong scope
- **WHEN** a group, attempt or event cursor does not belong to the requested scope
- **THEN** the system SHALL refuse the request without disclosing another group's data.

#### Scenario: Preparation blocked
- **WHEN** group preparation fails before an attempt exists
- **THEN** the corresponding task SHALL show a blocker without treating an upstream attempt's event as a dispatch to another group.
