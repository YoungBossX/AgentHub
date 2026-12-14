# Inspect durable coordinator history

Add GET /sessions/{session_id}/groups/{group_id}/timeline for explicit_group_v1
assignments. The group ID is the originating user message. The request may
constrain history with runId, before (exclusive event ID), and limit (1–100,
default 30). The task summary always reflects the current group, not the filter.
Returned events are persisted lifecycle, claim, release, approval-request,
review, Diff and summary markers, not raw logs. A completion marker is not
functional acceptance. Latest task status and attention are advisory only;
all existing execution and approval checks remain authoritative.

This is an inspection projection, not a Worker inbox, acknowledgment or
permission channel. No schema change, new provider calls, or queue mutation.
The timeline excludes preparation rejection events attached to an upstream
attempt, which can belong to an earlier request. Show the blocked task instead.
