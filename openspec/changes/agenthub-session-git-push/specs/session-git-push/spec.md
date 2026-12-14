## ADDED Requirements

### Requirement: Review and publish one Session branch
The service SHALL list eligible registered GitHub HTTPS remotes locally, contact a selected remote only on explicit user request, and require a separate confirmed, time-limited review before publishing an immutable local tip. It SHALL restrict creation and fast-forward to the exact same Session branch, compare against the advertised target tip at write time, and inspect each outgoing commit relative to shared history.

#### Scenario: Publish reviewed changes
- **WHEN** a user reviews and confirms an eligible branch with a known common base and safe linear commits
- **THEN** only that branch is created or advanced, and the service verifies its remote object ID

#### Scenario: Reject unsafe publication
- **WHEN** the review has expired, the destination, local revision or remote tip changed, history diverged or any outgoing commit contains protected content
- **THEN** no unreviewed changes are sent and the UI requires a fresh review

#### Scenario: Uncertain result
- **WHEN** transport fails or the result cannot be verified
- **THEN** no credentials or raw Git diagnostics are exposed and the client never retries a push automatically
