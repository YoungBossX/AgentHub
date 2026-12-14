## Why

On Windows, capturing the write scope can take longer than the scripted adapter's 30-second runtime limit. The existing limit starts before the trusted scope capture and can expire before the adapter starts.

## Scope

Give the guarded pre-launch phase a server-owned deadline and start the existing adapter deadline immediately before adapter creation. Distinguish preparation expiry from execution expiry. Keep the current scope checks, execution ownership, adapter limits and Diff finalization.
