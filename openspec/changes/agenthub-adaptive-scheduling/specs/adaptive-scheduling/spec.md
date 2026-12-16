## ADDED Requirements

### Requirement: Explain an optional schedule before delivery
The workspace SHALL recommend only from explicitly selected coding Bots and reviewers. It SHALL never send messages, run models, add members or grant permissions on preview or apply.

#### Scenario: Small equivalent assignments
- **WHEN** the candidate writers share a target and a small copy or style edit has no named division of work
- **THEN** suggest one writer, using comparable successful session history when available and selection order otherwise, and disclose the resulting recipient before application

#### Scenario: Independent and dependent work
- **WHEN** explicit independent file assignments are compatible with isolated Demo worktrees
- **THEN** allow parallel scheduling, retaining serial order for dependencies, overlap, shared CLI or unavailable isolation

#### Scenario: Consultation and review
- **WHEN** the request needs consultation or sensitive changes
- **THEN** offer dynamic collaboration when supported, preserve selected reviewers and require a reviewer for sensitive changes before making an actionable recommendation

#### Scenario: Apply a draft
- **WHEN** the operator accepts the recommendation for the unchanged draft and session
- **THEN** populate ordinary composer controls without dispatch, leaving final routing, approval and scope checks to normal message submission
