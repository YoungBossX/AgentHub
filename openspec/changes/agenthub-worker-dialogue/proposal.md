## Why

Phase two adds supervised questions, replies and subtask delegation to explicit
groups without exposing a shell, a new adapter or an arbitrary DAG editor.

## What Changes

- Opt into a persistent coordinator inbox for automatic custom coding groups.
  Permit the current native writer to yield at a verified turn boundary for
  a human answer, a peer consultation or delegated work on the same target.
- Bind continuation to the exact attempt. Keep completed evidence, task dependencies,
  ownership checks, per-target serialization and local-only request controls.
- Queue operator instructions, show receipts and allow stopping the group.
  Preserve existing single-Bot, manual, scripted, approval and review behavior.

## Capabilities

### New Capabilities
- `worker-dialogue`: bounded group collaboration and durable decisions.
