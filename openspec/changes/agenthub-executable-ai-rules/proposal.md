## Why

The repository guidance repeats development commands and platform history,
while the runtime separately implements permissions. A setup-only command
appears in the execution check, prompt validation differs by input, and the
instruction renderer receives whole objects when only the final text is used.

## What Changes

- Audit repository instruction entry points, product prompts, compiled memory,
  versioned requirements, human guides, fixtures and archived evidence.
- Move deterministic repository rules to local checks and the CI change gate.
  Keep human approval, task scope, intent and evidence interpretation explicit.
- Consolidate system prompt types and frozen instruction checks, provider
  rendering, protected path classification and execution-only command checks.
- Enforce frozen Skill and MCP bindings, bounded memory reads and unambiguous
  model outputs. Keep elevated or ambiguous plans out of automatic dispatch
  and rule-based fallback, retaining the existing explicit approval routes.
- Compare the tracked web instructions to the installed Next.js generator,
  retaining its canonical block and the existing Claude bridge.
- Run offline counterexamples and controlled omissions. No model calls, new
  dependencies, storage migration, historical evidence changes or additional
  privileges.
