# Bound session ledger materialization

Stop rebuilding a short summary by hydrating every historical Task and TaskRun.
Select the ordered IDs, adapter, roles, and artifact fields from the existing
SQLite tables. Preserve the message, task/run ordering and evidence contracts;
do not add schema, dependencies, cache, permissions, or an execution path.
