## ADDED Requirements

### Requirement: Read-only local database readiness
The development doctor and launcher SHALL use the selected API environment and the offline schema status contract without initializing the application, running providers, writing data or migrating on startup.

#### Scenario: Missing or current database
- **WHEN** diagnostics find a missing, empty or current database
- **THEN** the state is reported and an absent database and its parents stay absent until normal startup

#### Scenario: Existing database cannot start
- **WHEN** the database needs upgrade, is incompatible, or inspection fails
- **THEN** no services start and a bounded diagnostic distinguishes a recognized upgrade from an inspection failure without echoing credentials or private paths

### Requirement: Windows execution path readiness
The workspace SHALL preserve per-run isolation, ownership and scope verification on Windows and keep test data inside its selected temporary root.

#### Scenario: Deep temporary paths
- **WHEN** an isolated coding test uses a longer Windows temporary directory
- **THEN** representative writes and cache isolation succeed within supported bounds, with independent directories for concurrent runs

#### Scenario: Unusable execution path
- **WHEN** Git cannot safely use an allocated execution path
- **THEN** the adapter is not started, existing worktrees are preserved and the operator receives guidance to shorten the location

### Requirement: Concurrent writer completion
Split writers SHALL retain independent execution locks and one shared session ledger regardless of completion order.

#### Scenario: A reply arrives before the peer finishes writing
- **WHEN** an approved consultation completes while a peer still holds its isolated lock
- **THEN** the owner can queue one continuation without committing or rolling back another writer's transaction or taking its lock

#### Scenario: Two writers finalize a session for the first time
- **WHEN** both writers observe a missing ledger before inserting it
- **THEN** both use the same session ledger and can finish recording their own outcomes
