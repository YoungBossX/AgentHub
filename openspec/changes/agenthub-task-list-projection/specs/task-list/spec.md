## ADDED Requirements

### Requirement: Read an equivalent Session task list in batches
The API SHALL preserve ordered tasks, retries, public metrics, diagnostics,
pending approvals and integration evidence while batching Session list reads.

#### Scenario: Refresh a Session containing retries
- **WHEN** timestamps tie, another Session has activity and an approval is pending
- **THEN** fields and ordering SHALL match individual reads; missing evidence
  SHALL keep its existing null or empty representation.
- **AND** with 500 tasks and three attempts each the isolated fixture SHALL use
  at least 90% fewer SQL statements and reduce p95 by at least 30%; with 20
  tasks, p95 SHALL not regress by more than the larger of 10% or 5 ms.
