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

### Requirement: Clean install and managed project delivery
The documented local setup SHALL support a new checkout and a managed session imported from a committed project without exposing the original directory through generated display metadata.

#### Scenario: Follow the README without model credentials
- **WHEN** the operator selects the scripted frontend for the built-in Demo and submits the documented Chinese button label change
- **THEN** the existing single-copy rule targets the primary button, the diff and preview show the new label, and ambiguous or compound requests do not execute as a single label
- **AND** the guidance distinguishes queue waits from preparation after pickup and points to the existing preview control after a successful Demo edit
- **AND** the frontend's non-default scripted provider warning describes its limited purpose in Chinese
- **AND** direct scripted edits, ordinary retries and actual fallback recovery are identified by the recorded adapter and fallback source, without attributing failures to a different provider

#### Scenario: Register a Windows checkout
- **WHEN** the operator selects a project folder using Windows or POSIX separators
- **THEN** generated names and slugs use only the final folder and the registration request retains the selected local path
- **AND** distinct same-named folders can be distinguished without parent paths in the identifiers, repeat registration of the same directory is prevented, and the new registration is selected for explicit import

#### Scenario: Open runtime settings from a specific session
- **WHEN** settings load or refresh a list of sessions in a different order
- **THEN** the originating or explicitly selected session stays selected if available, and a missing session requires a new selection before saving targets
- **AND** a newly imported project can be opened directly from its settings
- **AND** a pending target refresh prevents importing a stale selection

#### Scenario: Continue a project registered by an older client
- **WHEN** a managed project has a path in its legacy display name
- **THEN** generated coding instructions exclude that path, the managed root and unrelated built-in backend hints without changing the stored registration or file scope

#### Scenario: Verify a delivered patch
- **WHEN** the operator exports a local session commit
- **THEN** the patch can be checked and applied in a clean checkout of the same upstream revision, and the original checkout stays unchanged

#### Scenario: Handoff text cannot start a coding turn
- **WHEN** a proposed transfer requests only a review, defers edits or needs interactive planning
- **THEN** preview explains that a single code change is required, without issuing a confirmation ticket or dispatching a provider

### Requirement: Automated Windows and collaboration checks
Push and pull request CI SHALL retain the Ubuntu suite and run a parallel Windows job with the locked dependencies, installed sandboxed browsers and isolated test data.

#### Scenario: Windows platform coverage
- **WHEN** the Windows job runs
- **THEN** it exercises desktop tooling, browser profile isolation, Git worktrees, external project paths, target paths, file snapshots, manual edits and connection cleanup
- **AND** the only permitted skips in the focused suite are the POSIX-only case and the observation of a transient directory flag when the host does not expose it

#### Scenario: Interactive collaboration
- **WHEN** Chrome on Ubuntu or Edge on Windows exercises collaboration with local protocol fixtures
- **THEN** all nine scenarios must pass in that job's own report, including desktop and narrow layouts
- **AND** missing, duplicate, skipped or unsuccessful browser scenarios fail the job without starting real model or Docker trials
