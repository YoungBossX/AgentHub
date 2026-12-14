## Why

AgentHub needs a Windows desktop development entry point. The desktop window and
browser should use the same supervised local workspace and execution history.

## Scope

Add a Windows x64 Electron development shell and reuse the installed API/Web
startup. Verify each owned service before loading the workbench and preserve
per-session results, local permissions and browser access. This task delivers a
development window. Windows installers, mobile access and remote networking are
separate stages.
