## Why

Dependency handoffs currently collect results from every upstream attempt. In a custom Codex-to-Claude Code group, a reviewer needs the exact Diff of the current successful write.

## What Changes

Select the current completed attempt per same-session dependency. Bind a native group review to its same-target upstream Diff and revalidate the binding before accepting the review. Reuse the existing Bot profiles, queue, read-only Claude contract, and artifact lineage.
