## Why

Durable run scheduling, route extraction, and consolidated Web data access left private definitions with no active callers. Some of the retired client wrappers are now kept alive only by their own transport tests.

## Scope

Remove the audited unused backend definitions, private Web wrappers, their now-unused Web response types, and the tests dedicated to those wrappers. Preserve the active API routes, persisted records, scheduling and Diff behavior, and existing runtime entry points.
