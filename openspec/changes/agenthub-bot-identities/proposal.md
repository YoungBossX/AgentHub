## Why

Workspace Bots sharing an execution policy currently collide during mention parsing.
Users need distinct identities, settings and handoffs within one coordinated request.

## What Changes

- Resolve explicitly selected workers by workspace profile ID, preserving built-in
  execution policies as compatibility checks and templates. Keep a single coordinator.
- Allow a free-form duty, scoped memory notes and bounded native launch options.
  Store profile settings in a reserved namespace in existing workspace runtime JSON.
- Reuse the current DAG, serialized target locks, retries and review evidence.
  Expose participants in history and allow saving local groups of profile IDs.
- Supersede same-role rejection for distinct workers in existing mention contracts.
  No new provider, database schema, external trigger, or automatic memory writer.

## Capabilities

### New Capabilities
- `bot-identities`: workspace Bot identity and same-capability execution.
