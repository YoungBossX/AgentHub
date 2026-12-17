# Change: Show how AgentHub recovers a refund task

## Why
The first showcase explains one retry in text. Readers need to see why a failed task and a blocked integration require different operator actions, and what actually entered the session.

## What Changes
- Replay two deterministic cases with the same refund modules. Simulate only CLI responses and file edits, exercise actual dispatch, integration and recovery.
- Show the path from isolated starts through an unchanged session to a verified join. Validate the published summary against observed test results.
- Link the interactive replay, evidence and reproduction steps from the README.

## Impact
Static presentation and offline fixtures only. No provider calls, new dependencies, production changes, private logs or changes to the original demo.
