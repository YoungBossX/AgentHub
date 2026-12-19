## ADDED Requirements

### Requirement: Bounded autonomous discussion
The system SHALL use distinct enabled custom CLI identities for each approved discussion, with one private text-only invocation per turn. It SHALL exclude unrelated history, files, private memory, tools and coding authority.

#### Scenario: Handoff and intervention
- **WHEN** a member requests advice or delegates analysis to an approved peer
- **THEN** the peer receives that request, a reply returns to the requester, and the operator may answer a question, steer or stop the discussion

#### Scenario: Revocation and failures
- **WHEN** a profile, room or approval changes, a turn fails, or a budget expires
- **THEN** no unapproved member, stale result, silent fallback, repeat launch or code change is allowed

### Requirement: Managed project isolation
The system SHALL allow explicitly requested independent writes to distinct verified execution worktrees bound to a clean managed project snapshot. Original project roots and ordinary external assignments stay outside parallel writes.

#### Scenario: Combine contributions
- **WHEN** the operator reviews compatible outputs and confirms delivery
- **THEN** only scope-checked current patches may reach the assigned session, without executing project code or touching the source repository

#### Scenario: Conflict
- **WHEN** outputs conflict or provenance changes
- **THEN** delivery is blocked with original files intact and the independent evidence retained

### Requirement: Competing solutions
The system SHALL support the same requirement dispatched to independent writers with no exchange of candidate patches before comparison.

#### Scenario: Choose one
- **WHEN** the operator compares current diffs and confirms one valid candidate
- **THEN** only that candidate may be delivered, once, without promoting failed, stale, missing or unselected changes

### Requirement: Usage and limits
The system SHALL expose run state and attributable usage, reserve the authorized number of calls before dispatch, and distinguish unavailable measurements from zero.

#### Scenario: Budget boundary
- **WHEN** limits are reached
- **THEN** the next automatic call is refused and the status and accounting remain visible

#### Scenario: Accounting migration and retention
- **WHEN** an operator upgrades a verified offline database
- **THEN** fixed additive revision 0004 preserves existing rows and adds session budgets and content-free service call receipts separate from existing task and discussion evidence

#### Scenario: Dispatch races
- **WHEN** a task, group, planner or discussion competes for remaining session quota
- **THEN** serialized reservations count failed attempts, isolate sessions and reject incomplete parallel admissions without charging a mock or retrying a rejected call

### Requirement: Acceptance
The system SHALL retain verifiable local evidence for direct conversation, room interventions, distinct processes, isolated projects and coordinated delivery.

#### Scenario: Evidence boundary
- **WHEN** acceptance completes
- **THEN** simulated and real results are recorded separately without model secrets or production writes

#### Scenario: Windows startup
- **WHEN** the local launcher detects a native Codex executable in an installed Windows PATH location
- **THEN** only the API receives the detected path, explicit configuration wins, and discovery never runs a command shim or starts a model

#### Scenario: Discussion to coding
- **WHEN** a final, approved participant proposes assignments for two to four distinct participants
- **THEN** a draft may prefill the explicit parallel coding form for currently eligible writers by identity, without starting any task or reusing discussion consent
