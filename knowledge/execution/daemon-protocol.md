---
type: Interface Contract
title: Daemon Protocol
description: Newline-delimited JSON protocol between the host and the in-container daemon.
tags:
  - backyard
  - protocol
  - daemon
  - container
---

# Daemon Protocol

The host process communicates with the in-container daemon through newline-delimited
JSON (NDJSON) over a Unix socket, bridged by the relay process.

## Data path

```mermaid
flowchart LR
    A["ContainerSandbox"] -->|"stdin: JSON line"| B["docker exec -i<br/>relay.py"]
    B -->|"Unix socket"| C["daemon.py<br/>(SandboxShell)"]
    C -->|"Unix socket"| B
    B -->|"stdout: JSON line"| A
```

- The **daemon** (`container/daemon.py`) listens on `/tmp/sandbox.sock` inside the
  container and executes code in a persistent [SandboxShell](sandbox-shell.md).
- The **relay** (`container/relay.py`) reads JSON lines from stdin, forwards each to the
  socket, and writes the response to stdout. One `docker exec` session serves many
  requests, so the container is started with `--network none` and no ports.

## Request types

| Request | Meaning |
|---|---|
| `{"type": "ping"}` | Health check → `{"success": true}` |
| `{"type": "reset"}` | Clear shell namespaces |
| `{"code": "...", "env_vars": {...}, "external_functions": {...}, "inputs": {...}, "max_output_bytes": N}` | Execute code |
| `{"packages": ["numpy"], "offline": bool}` | Install PyPI packages via `uv pip install` |

## Response format

```json
{"success": true, "stdout": "hello\n", "stderr": "", "result": null, "error": null}
```

| Field | Meaning |
|---|---|
| `success` | Whether execution completed without errors |
| `stdout` / `stderr` | Captured output (stderr gets the formatted error appended) |
| `result` | JSON-serialized value of the last expression |
| `error` | `TypeName: message` (ANSI codes stripped) when execution failed |
| `rich_outputs` | Optional list of `{"mime_type", "content"}` media |
| `truncated` / `output_file` / `truncated_bytes` | Present when the response exceeded `max_output_bytes` |

### Result serialization

The daemon serializes results by duck typing: it tries `.to_json()`, `.write_json()`,
`.as_json()`, `.json()` in order, then `json.dumps`, and falls back to `repr()`. This
lets pandas, numpy, and framework objects cross the wire as JSON.

### Output truncation

Responses larger than `max_output_bytes` (default 10 MiB) are written to a temp file
(`/tmp/sandbox_output_<id>.json` inside the container) and replaced with a truncated
response containing `"truncated": true` and the temp path, plus a `repr` of the result.
A final fallback writes a minimal error response if serialization itself fails.

## Failure handling

- **Timeouts** — the relay socket uses a 120 s socket timeout; the host wraps the relay
  read in `asyncio.wait_for(timeout=duration)`. On timeout, the host restarts the relay
  process (the container stays alive) and reports `SandboxTimeoutError` (exit 124).
- **OOM kills** — when the relay connection drops, the host checks
  `podman inspect --format '{{.State.OOMKilled}}'` (or docker equivalent). Some
  engines (e.g. Podman < 5) do not set that flag when an exec'd process is killed,
  so the host falls back to reading the cgroup v2 `oom_kill` counter via
  `exec cat /sys/fs/cgroup/memory.events` inside the container. If either check
  reports a kill, the sandbox reports `SandboxMemoryError` (exit 137) and closes the
  container.
- **Transport errors** — broken pipe / JSON decode failures become `SandboxError`
  responses rather than host exceptions.
- Administrative requests (`ping`, `reset`, `packages`) use a simpler send path without
  relay restart logic, since they cannot hang on user code.

## Why not TCP/HTTP?

| Approach | Problem |
|---|---|
| HTTP over TCP | Exposes a TCP port, breaks `--network none`, port-allocation races |
| Bind-mounted Unix socket | Fails on Windows without WSL; host→container dependency |
| **docker exec + relay** | No exposed ports, works with `--network none`, cross-platform |

## Why not JSON-RPC 2.0?

JSON-RPC 2.0 was considered and rejected: the protocol has only four message types, is
internal-only (never crossing process boundaries other than `docker exec`), and the
`{"jsonrpc": "2.0", "id": 1, "method": "...", "params": {...}}` scaffolding adds ~50
bytes per message for no benefit. If the protocol ever becomes public, a JSON-RPC 2.0
adapter can be layered on without changing the daemon.

## See also

- [SandboxShell](sandbox-shell.md) — what the daemon runs code with
- [ContainerSandbox](container-sandbox.md) — host-side lifecycle, relay spawn, and payload building
- [Error Hierarchy](../architecture/errors.md) — how responses become errors
- [Package Management](package-management.md) — the `packages` request
