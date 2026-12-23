## ADDED Requirements

### Requirement: Repository instruction checks
The repository SHALL support offline discovery of assistant-facing files and enforce verifiable development constraints on local and CI changes.

#### Scenario: Drift in instructions or changes
- **WHEN** a registered instruction bridge becomes invalid, a documented project script no longer exists, an engineering change omits its change log, or a private runtime file enters a change
- **THEN** checks fail with bounded diagnostics and do not print private file contents
- **AND** human authorization, evidence quality and task relevance remain explicit review decisions

### Requirement: Runtime instructions do not confer privileges
The runtime SHALL verify configured prompts and per-run instruction identity separately from execution authority.

#### Scenario: Invalid preferences or frozen metadata
- **WHEN** a prompt is invalid, a present binding is corrupt, or it conflicts with its expected role or original receipt
- **THEN** verification rejects it before provider execution without disclosing prompt text
- **AND** old runs lacking a binding retain their first-preparation freeze path

#### Scenario: Restrict execution
- **WHEN** an instruction requests installation, changes to Git control state, an unassigned path or a protected file
- **THEN** the runtime guard cannot authorize the operation from a prompt
- **AND** manual setup, established server-owned operations and all three existing adapter renderings remain available

#### Scenario: Verify effective context
- **WHEN** a run selects Skills, MCP tools, a handoff or repository memory
- **THEN** validate the selected scope and frozen identities before launch, count only the instructions actually included, and keep external memory pending review
- **AND** invalid managed memory markers cannot silently replace user text
- **AND** recompilation preserves everything outside the managed block, including line endings and custom notes

#### Scenario: Edit or refine a generated profile
- **WHEN** a user edits a runtime prompt or an Agent draft
- **THEN** the browser and API enforce the same 8000 Unicode code point limit without treating a surrogate pair as two characters
- **AND** an invalid reply or unreviewed enable flag cannot replace the current draft, submit invalid instructions for refinement or auto-enable a Bot
- **AND** request validation reports the location, type and message without copying the rejected input or exception context

### Requirement: Model output cannot authorize execution
The runtime SHALL validate structured decisions independently of model instructions.

#### Scenario: Ambiguous or elevated planning
- **WHEN** a provider emits ambiguous JSON, invalid risk or approval fields, or a task plan that requests separate approval or indicates high risk
- **THEN** do not dispatch it or silently substitute an automatic rule-based task
- **AND** preserve explicit approval paths and the ordinary fallback for a missing provider or plain text with no JSON decision only when the original request independently qualifies

#### Scenario: Invalid graph
- **WHEN** a graph contains a malformed file list
- **THEN** reject the graph without skipping target, role or command checks

### Requirement: Falsifiable evidence
The audit SHALL distinguish actual offline results from predictions about model behavior.

#### Scenario: Remove or change one rule
- **WHEN** a control or instruction section is omitted on isolated inputs
- **THEN** record what the change affects and what cannot be inferred without human or provider evidence
