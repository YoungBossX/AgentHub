## ADDED Requirements

### Requirement: Cooperative worker turns
The coordinator SHALL persist decisions and addressed messages within the authorized
group, with at most six tasks and two levels of child delegation. Only a verified
native turn can originate a worker action. Existing approval and scope checks apply.

#### Scenario: A worker needs input
- **WHEN** an enabled worker yields without changing files
- **THEN** its attempt releases execution ownership and downstream work waits
- **AND** only the current pending question accepts a reply and resumes once

#### Scenario: Delegation
- **WHEN** a writer assigns a subtask to an authorized peer on the same target
- **THEN** the child has independent execution evidence and its parent waits for completion
- **AND** cycles, out-of-group recipients and unauthorized actions are refused

#### Scenario: Operator control
- **WHEN** the operator adds an instruction during a running turn
- **THEN** it is delivered through a subsequent bounded turn with visible status
- **AND** stopping the group prevents further automatic dispatches
