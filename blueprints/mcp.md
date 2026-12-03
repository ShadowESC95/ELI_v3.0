# MCP — Model Context Protocol

> **Updated for 3.0.128.** MCP tools join the same router/executor surface as the 242
> manifest capabilities; cognition upgrades (gradient orchestrator) apply to MCP-backed turns.

ELI works both directions here, deliberately separated: it **gains** tools from MCP
servers you configure, and it **offers** its own actions to any other MCP client. The
first grows ELI's capability surface without a code change; the second is what makes it
a platform rather than an application.

Code lives in `eli/integrations/mcp/` (`client.py`, `server.py`), the action surface in
`eli/execution/effectors/mcp_tools.py`, and there is a dedicated page in ELI's own web
server at **`/mcp`** — linked from the sidebar — showing live connection state,
discovered tools, and the real reason for anything that failed.

---

### ELI as host (client)

Configured servers are launched on demand and spoken to over stdio JSON-RPC. Their
tools become available through three actions:

| Action | Phrase |
|---|---|
| `MCP_STATUS` | "what MCP servers do I have" |
| `MCP_TOOLS` | "list my MCP tools" |
| `MCP_CALL` | "run mcp tool files.read_file" |

Config lives at `config/mcp_servers.json` (see `mcp_servers.example.json`) and uses the
familiar `mcpServers` shape, so a server already running elsewhere can be pasted in.

Discovered tools deliberately do **not** each become an entry in `SUPPORTED_ACTIONS`:
the action surface would then differ per machine and the capability manifest could never
be checked against source. One action dispatches by tool name instead.

### ELI as server

```
python -m eli.integrations.mcp.server
```

exposes ELI's own action surface to any MCP client. This is the half that makes ELI a
platform rather than an application.

A client gets the read-only actions (the registry's `open`) and nothing else until the owner grants more,
a catalogue category at a time or by name (Extensions ▸ Settings ▸ What MCP clients may do, saved as
`mcp_grants`). An action ELI takes only from the owner's own words (`explicit`: renaming the user,
changing ELI's setup or code, erasing data) and one in no category (`COMPUTER_USE`) are granted by name
only. The server's process acts as the `mcp` caller of the authority gate (`eli/runtime/authority_gate`),
so every action and every step of SEQUENCE or MULTI_COMMAND is checked against the grants where it runs,
and recorded. `ELI_MCP_ALLOW_CONTROL=0` takes every grant away; `=1` no longer grants anything.

### Why stdio only

An MCP server is a local subprocess, so tool use stays inside the offline-by-default
posture and never touches netguard's network surface. Remote (HTTP/SSE) transports are
absent **by choice** — adding one would route around the process-wide socket guard, and
that is a decision to make deliberately rather than inherit from a convenience feature.

---

## Failure reporting

A server that will not start, a tool that errors, a call that times out — each returns
its real reason rather than an empty success. A tool call that silently returns "done"
is the confabulation failure mode with someone else's process attached.

Every wait is bounded (`client.Session`, which the install probe runs too): the server's output is read on
a thread of its own, each write is watched, and a server that does not answer within the call timeout (or
`mcp_start_timeout` for the handshake) is stopped with everything it started
(`subprocess_sandbox.terminate_tree`: its process group, or its job object on Windows) and the failure
carries what it last printed to stderr. A blocking `readline()` used to hold ELI past any timeout.

## Containment

`subprocess_sandbox.build_command` says how much a launch isolates: **full** (Linux bubblewrap; macOS
Seatbelt through `sandbox-exec`: no IP network unless declared, `$HOME` unreadable except the runtime and
declared paths, writes only to declared paths and a private temp folder, no AppleEvents, no clipboard),
**network** only (Linux `unshare -n`), or **none** (Windows; a host that forbids namespaces). A server below
full containment starts only under the owner's own exception, asked for separately from adding or enabling
it and recorded in the authority record; it names what is missing and is void once the server's command,
arguments, permissions, paths, environment or OS change (`mcp.allow_uncontained`, `revoke_uncontained`,
`containment_needed`). On Windows the child runs in a job object, so it and everything it starts end with
ELI.

## The web page

`GET /mcp` on ELI's built-in server (`api/server.py`) serves a dedicated page backed by
two read-only JSON endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /v1/mcp/status` | configured servers, connection state, real failure reasons |
| `GET /v1/mcp/tools?refresh=1` | every discovered tool across every server |

Both sit behind the same token gate as the rest of `/v1` — tokenless on loopback, token
required over `--lan`, matching the server's existing posture. The page itself is served
unauthenticated like the chat UI, and reports the gate plainly if the data is refused.


## The GUI

The desktop app carries the same thing in the **🔌 Extensions** tab
(`eli/gui/tabs/extensions_tab.py`), on the **MCP servers** page: the configured
servers, whether each is enabled, whether each is *verified*, how many tools it
offers, and **Re-check**, which is `doctor()` with each server's exact fault printed.

**➕ Add server…** is the way in that did not exist — the pane could enable, disable
and remove servers but never add one, so the only routes were a chat action or
hand-editing JSON. The dialog accepts either a pasted config or a filled-in form:

* **Paste** takes the whole `mcpServers` block, a bare name→spec mapping, or a single
  server object, because all three shapes appear in READMEs and accepting only the
  canonical one rejects most of what people actually copy. Multi-server blocks offer
  a picker.
* **Form** takes name, command, arguments (shell-quoted, so a path with a space
  survives), `KEY=VALUE` environment pairs, and a *needs network* box that maps to the
  `network` permission — leaving it unticked is what puts the server in an empty
  network namespace where this machine can enforce that.

Either way the entry goes through `install_server` on a worker thread: validate,
runtime preflight, real handshake, then write. A server that fails never reaches the
config, and the operator is told which of those stages failed.

### Settings that are actually read

| Setting | Read by | Effect |
|---|---|---|
| `mcp_start_timeout` | `eli.plugins.mcp.start_timeout()`, `eli.integrations.mcp.client` | seconds a server gets to start and answer the handshake. Read **per server start**, not captured at import — the operator raises it *because* a server timed out, so requiring a restart would defeat it. An explicit argument from a caller still wins. |
| `mcp_grants` | `eli.runtime.authority_gate.mcp_grants()` | `{"categories": [...], "actions": [...]}`: what ELI-as-a-server offers and runs beyond its read-only actions. Read per request from the saved settings, which reach a server another app launched. `ELI_MCP_ALLOW_CONTROL=0` takes every grant away in that process; the Settings boxes disable themselves and say so. (`mcp_expose_control`, one switch for every action, is no longer read.) |
