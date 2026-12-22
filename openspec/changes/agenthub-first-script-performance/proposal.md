## Why

The clean-install rehearsal took 114–176 seconds to show the first scripted
edit while the regression suite was running. Much of that time fell before
the adapter wrote a file and after the fixed build checks. A first-time user
should see a verified change sooner.

## What Changes

- Measure fresh first edits on the same Windows checkout and find the cost of
  the complete scope captures which bookend each write.
- Reduce redundant work in scope collection, keeping independent passes,
  existing authorization gates and the real preview and validation path.
- Avoid waiting on background host resolution at Windows validation browser
  shutdown. All application content is already served by intercepted routes.
- Add regression coverage and report comparable timings, evidence of output,
  responsiveness and limits of the measurement.

## Impact

- Affected specs: taskrun-scope-performance
- Affected code: API scope collector, offline browser harness and tests. No new dependencies, schema,
  adapter capabilities, external calls or changes to the worktree contents.
