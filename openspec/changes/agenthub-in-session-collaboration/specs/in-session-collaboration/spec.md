## ADDED Requirements

### Requirement: Capability-bound live input
The workspace SHALL let an operator send bounded text to the currently attached direct coding process only when the transport supports it. Process confirmation, submission, queueing and code acceptance SHALL be distinct.

#### Scenario: Live operator correction
- **WHEN** the current enabled Claude Code native writer receives a versioned operator instruction
- **THEN** one private input frame reaches only that attempt, with the original permissions and no new automatic dispatch

#### Scenario: Stale input or unsupported command
- **WHEN** the attempt, profile, version or process is stale or no input channel is available
- **THEN** no text is forwarded or silently replayed and explicit queue, pause, interruption and recovery controls remain available

### Requirement: Side conversation and restoration
The system SHALL support a separate bounded conversation from a selected historical message without modifying the original thread or allowing the discussion to write files.

#### Scenario: Return to a saved version
- **WHEN** an operator selects a saved text snapshot
- **THEN** the server previews the exact changes and restores only explicitly confirmed, unchanged, permitted existing files through the user edit flow while idle

### Requirement: Team from a working copy
The system SHALL allow a managed session to start isolated workers from a verified snapshot containing uncommitted text edits.

#### Scenario: Review a team result
- **WHEN** workers finish on the approved baseline
- **THEN** evaluation and delivery cover their incremental changes while preserving prior edits and rejecting changed inputs, unsafe paths and conflicting assignments

### Requirement: Addressed room threads
The system SHALL support directed messages between independently configured CLI Bots under a bounded, explicitly confirmed room topic.

#### Scenario: A member requests a peer
- **WHEN** a participating member addresses another approved member
- **THEN** that member can reply in the same topic within the call limit, without broadcasting unrelated history, starting a coding run or allowing recursive loops

#### Scenario: Revocation
- **WHEN** a member changes, the operator stops a topic, or the allowance runs out
- **THEN** no new unapproved turns start and late replies cannot advance the thread
