## Why
A direct coding Bot currently loses CLI context after each execution. Preserve a
conversation only when explicitly requested, without weakening execution scope.

## What Changes
- Offer new and resume for direct custom coding Bots on the canonical Demo worktree.
- Bind native continuity to successful, verified CLI identities in existing run
  evidence. Fail closed on changed scope, missing evidence or provider errors.
- Preserve the default temporary execution, existing task queue and command policies.

## Capabilities
### New Capabilities
- native-bot-sessions: server-owned continuation across direct coding requests.
