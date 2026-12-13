# Bot execution modes in the workspace

Turn the existing chat toggle into a per-message execution choice. Keep the
existing providers, Agent profiles, target rules, task/run graph and SSE. Do not
introduce another Agent runtime or duplicate the scheduler.

- Single Bot: an explicit, enabled execution Bot gets the existing direct
  assignment. Unclear or multiple recipients are rejected before persistence.
- Coordinated: the orchestrator owns the request. It can plan without explicit
  Worker mentions; selected Workers go through the existing validated group
  planner, scheduler, and result summary. The same profile can be used in both.
- Show the mode and recipient guidance near the workspace composer. A mode
  selection alone must not send or schedule anything.
- Preserve legacy API behavior if the mode field is omitted. Preserve attached
  files, Skills, review bindings and the original text. Persist the selected
  mode with the message so regeneration cannot silently change routing.

Existing serialized writes, target lock, approval and retry semantics continue.
Remote Workers, Bot connectors, timers and unrestricted nested delegation are
outside this change. See [Orca Orchestration](https://orca.dev/docs/cli/orchestration)
for the coordinator/worker workflow reference.
