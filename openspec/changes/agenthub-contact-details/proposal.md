## Why

The workspace sidebar presents Agent contacts as mention shortcuts. Users need to
understand whom they are assigning and how to reach the relevant settings.

## What Changes

- Open an inline contact detail that shows responsibilities, declared targets and
  assignment availability.
- Provide explicit actions to stage a mention in the current conversation and
  open the existing runtime settings or custom profile.

## Impact

Frontend only. Use the existing Agent contact API, composer and routing. No new
dependencies, data model, permissions or private conversation lifecycle.
