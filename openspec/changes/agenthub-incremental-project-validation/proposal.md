## Why

The room compiler currently skips every source check when a language exceeds
64 files or 512 KiB. Import also shares the smaller demo browsing limit.
The fixed search examples cannot verify a project's own behavior.

## What Changes

- Give explicitly imported managed text projects a separate bounded capacity.
  Keep the existing path, content, per-file, patch and working-copy checks.
- Index the approved candidate in isolated parsers. Check the changed roots,
  relevant consumers and dependencies under fixed budgets. Report the exact
  scope, gaps and failures, even when no full type check is possible.
- Keep the original non-executing profiles and manual delivery. Add data-only
  baseline cases without allowing a repository command in a static profile.
- The operator explicitly approved an additional, disabled-by-default, separately
  confirmed project test path. This focused exception permits baseline Node or
  Python tests on an approved candidate only inside a new, networkless,
  read-only local Docker container. No host mounts, installs, image downloads,
  custom commands, native fallback or adapter access. The existing Demo
  validation policy and its default backend stay unchanged.

## Impact

Managed project import, file inventory, room evaluation API, workbench, tests
and local usage documentation. No schema, provider, original checkout, model
permission, repository configuration, dependency or deployment changes.
