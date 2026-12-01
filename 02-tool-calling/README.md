# Tool Calling: Ops Concierge

> **Status:** 🔜 planned

An assistant that answers ops questions by calling real tools. The agent loop is written **by hand, with no framework**, so every step is visible.

## What you'll learn
- Tool definitions and JSON Schema (strict mode)
- The tool-use loop: `stop_reason == "tool_use"` → execute → `tool_result`
- Parallel tool calls (all results returned in one message)
- Tool errors (`is_error`), timeouts and retries
- Tool Runner (SDK helper) vs the manual loop

## Results
_Measured numbers will be added once the project is built._

## Manager's Lens
_See [template](../docs/manager-lens-template.md). Filled in once the project is built._
