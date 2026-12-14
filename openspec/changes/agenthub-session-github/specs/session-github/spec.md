## ADDED Requirements

### Requirement: Read GitHub activity for the selected Session
The service SHALL read only fixed GitHub REST endpoints for a verified configured HTTPS remote on explicit user request. It SHALL bind the selection to the Session and reviewed revision, sanitize bounded results and keep optional server credentials out of responses, errors and adapter environments.

#### Scenario: Inspect collaboration and checks
- **WHEN** the user queries a registered repository from a Session
- **THEN** the workbench separates open issues from pull requests and shows Actions for the exact Session HEAD separately from recent repository runs

#### Scenario: Unavailable information
- **WHEN** a section is inaccessible, malformed or rate-limited
- **THEN** that section indicates the failure without implying an empty list or successful checks, and other available sections remain usable

#### Scenario: Change context
- **WHEN** the selected remote or Session changes, or the reviewed Git state is stale
- **THEN** the workbench discards stale results and the service rejects mismatched requests without contacting an unverified destination
