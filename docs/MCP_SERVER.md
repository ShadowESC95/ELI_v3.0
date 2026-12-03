# Using ELI from other apps (ELI as an MCP server)

ELI can run as an MCP server, so an editor or desktop assistant that speaks the
protocol can call ELI's actions (search notes, read the time, query memory, and so on).
Everything runs locally over stdin/stdout; nothing is opened on the network.

## Connect an app

1. Open **Marketplace, MCP servers** and copy the config shown under
   "Use ELI from other apps". Or print it: `eli --mcp-config`
   (add `--allow-control` for the control scope below).
2. Paste it into the other app's MCP servers config. It looks like:

```json
{ "mcpServers": { "eli": { "command": "/path/to/ELI.AppImage", "args": ["--mcp-server"] } } }
```

A source install uses `python -m eli.integrations.mcp.server` (or the `eli-mcp`
script) instead. The right form is chosen for you.

## What is exposed

- **Default: safe actions only.** Anything that drives the machine, runs code, changes
  ELI itself, deletes, installs or sends is withheld.
- **More is granted by you, in ELI**, a category at a time or by name, under
  Extensions ▸ Settings ▸ What MCP clients may do. Nothing in the client's own config can
  grant anything. Actions ELI takes only from your own words (renaming you, changing its
  setup or code, erasing data) are granted by name only, never with a category.
- Every action the client runs, and every step inside a SEQUENCE or MULTI_COMMAND, is
  checked against those grants and recorded in ELI's signed audit record.
- `ELI_MCP_ALLOW_CONTROL=0` in the server's environment takes every grant away.
- A caller gets ELI's actions, not a free-text prompt into the assistant.

## Technical notes

- Transport: line-delimited JSON-RPC 2.0 on stdin/stdout, protocol version 2024-11-05,
  `initialize`, `tools/list`, `tools/call`, `ping`.
- Stdout carries only protocol traffic; all logging and library output goes to stderr.
