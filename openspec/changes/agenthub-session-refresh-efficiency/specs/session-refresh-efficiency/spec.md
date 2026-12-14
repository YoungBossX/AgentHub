## ADDED Requirements

### Requirement: Session events refresh affected data

The workbench SHALL keep output and heartbeat records visible in the execution timeline without reloading tasks, messages, or artifacts. It SHALL serialize and merge pending refreshes. Terminal, approval, and unrecognized events SHALL continue to reconcile Session data through the existing endpoints. The browser SHALL retain durable replay cursors and bounded refresh retries.

#### Scenario: Agent output arrives during a run

- **WHEN** multiple `message.delta` or `task.heartbeat` events arrive
- **THEN** the execution timeline receives those events and the cursor advances
- **AND THEN** the workbench makes no task, message, or artifact request for them.

#### Scenario: Run state and artifact updates arrive

- **WHEN** an ordinary nonterminal run-state event arrives
- **THEN** the workbench refreshes its tasks.
- **WHEN** an artifact event arrives
- **THEN** the workbench refreshes tasks and artifacts without reloading chat history.
