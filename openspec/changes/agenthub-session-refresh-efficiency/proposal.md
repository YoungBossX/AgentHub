## Why

Each Session SSE event can reload the task list, a message page, and the artifact workbench. A local browser probe sent 12 progress frames and observed 36 reads. Adapter output and lease heartbeats can arrive without a visible change to any of those resources.

## What Changes

- Keep routine output and heartbeat events in the execution timeline without reloading API snapshots.
- Refresh tasks for ordinary running-state changes, and refresh tasks and artifacts for artifact events. Preserve full refresh for terminal, approval, and unrecognized events, and preserve summary recovery and SSE replay.
- Use the existing paged history path for all SSE message refreshes. Remove the hook's unused unpaged fallback.

## Impact

Web Session state and focused regression tests. The existing backend event contract and desktop and Web entry points continue to serve the same workbench.
