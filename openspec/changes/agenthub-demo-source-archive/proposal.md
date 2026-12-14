## Why
Download a reviewable, deterministic committed source snapshot for either built-in demo without exposing the host or silently including local edits.

## What Changes
- Add an explicit controlled POST and workbench download for the fixed demo template files in the selected session's HEAD.
- Keep uncommitted changes, arbitrary repository paths, external targets and sharing out of scope.

## Impact
Session routes and results UI only. No schema, adapter permission, dependencies or deployment changes.
