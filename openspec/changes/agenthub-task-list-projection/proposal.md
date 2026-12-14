# Batch the read-only Session task list

Replace repeated per-attempt diagnostic lookups on GET /sessions/{id}/tasks with
request-local, session-scoped queries. Preserve the existing public serializers,
single-task paths and live DAG evidence verification. No schema, cache, execution,
dependency, approval or client changes.
