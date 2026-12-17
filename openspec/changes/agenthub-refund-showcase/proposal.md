# Change: Demonstrate order refunds and branch recovery

## Why
A refund request has observable business invariants and a failure path that readers can reproduce without accounts or paid model access.

## What Changes
- Add a standalone, loopback-only Vite React and FastAPI example with fictional orders, simulated roles and an in-memory refund ledger.
- Exercise two example modules through the existing offline parallel execution fixture. Distinguish simulated CLI output from real Git integration and historical live trials.
- Introduce the example in README and the static homepage using local screenshots.

## Impact
No changes to production adapters, permissions, databases, dependency versions, baseline demo targets or existing evaluation results. Pages ships only HTML and approved images.
