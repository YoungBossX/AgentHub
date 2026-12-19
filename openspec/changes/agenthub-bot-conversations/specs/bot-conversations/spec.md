## ADDED Requirements

### Requirement: Direct execution
The system SHALL offer opt-in safe auto-start for direct user messages and explicitly retained native continuity for compatible custom writers.

#### Scenario: Direct dispatch
- **WHEN** a user selects automatic execution
- **THEN** only that message's eligible direct plan can enter the scheduler, without bypassing target locks, approvals or retries

### Requirement: Bot home
The system SHALL show personal instructions, conversation history and outstanding work scoped to the selected Bot.

#### Scenario: Identity
- **WHEN** two Bots share a role
- **THEN** their work and notes remain distinct

### Requirement: Durable rooms
The system SHALL keep named rooms, membership and posts separate from coordinated tasks.

#### Scenario: Reopen
- **WHEN** a user reopens the same room
- **THEN** its history and members remain available after refresh

#### Scenario: Existing database
- **WHEN** an operator upgrades a compatible database to the fixed 0003_bot_rooms revision
- **THEN** the offline coordinator verifies a backup, rehearses the migration and preserves the existing rows, with no automatic migration on startup

#### Scenario: Session ownership
- **WHEN** a session is archived or permanently deleted through the existing confirmed flow
- **THEN** the rooms become inaccessible on archive and their records are removed on permanent deletion

### Requirement: Conversation and transfer
The system SHALL keep discussion separate from code execution, support addressed replies and quotes, and require explicit transfer confirmation.

#### Scenario: Scope
- **WHEN** a member or a source message is outside the room
- **THEN** the server refuses the operation without starting a task

#### Scenario: Explicit reply
- **WHEN** the operator previews an addressed question and confirms the provider and content
- **THEN** the selected workspace planner may answer as that role without tools, full history, personal memory or code execution

#### Scenario: Reassign a pending task
- **WHEN** the operator confirms a compatible handoff before a manual direct task starts
- **THEN** the server checks both members, target, role and task version, records the handoff and preserves the pending task ID without launching it
