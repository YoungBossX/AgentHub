## Why

The last green V1 push spent 1,725 of 1,849 Ubuntu job seconds in tests.
The preceding site update deployed 1,720 seconds before CI finished. The
separate Pages trigger allowed a failing candidate to reach the live site.

## What Changes

- For the three maintained branches and pull requests, classify the exact
  change with a conservative full fallback. The operator approved a fast
  path for documentation or homepage changes. This narrows the trigger in
  `agenthub-local-readiness`, preserving its full two-platform test gates for
  code, workflow, mixed, manual and ambiguous changes.
- Share locked tool setup, cache downloads and partition the Linux API suite
  by module without new dependencies. Keep the full local test entry point.
- Publish only the approved homepage files following a successful check of
  the same current V1 commit. Retain manual validation and opt-in publishing.
  Container qualification stays separate and manual. No product release.
- Use that manual workflow for both Docker suites and two offline scheduling
  comparisons. Allow either job to run independently. Check the test identities
  and the actual experiment records before reporting a pass.
