---
type: Architecture
title: Dual-Backend Architecture
description: Two sandbox backends behind a single unified Sandbox entry point that auto-routes code.
tags:
  - backyard
  - architecture
  - monty
  - container
---

# Dual-Backend Architecture

## Overview

Backyard provides secure, stateful Python code execution for AI coding agents through
two sandbox backends behind one public entry point:

- **MontySandbox** (`monty_sandbox.py`) — a lightweight, ultra-fast sandbox built on
  `pydantic-monty`, a minimal Python interpreter written in Rust. Supports a limited
  subset of Python (stdlib modules, no classes, no `match`, no `del`).
- **ContainerSandbox** (`container_sandbox.py`) — a Docker/Podman container with full
  Python support, third-party packages via `uv`, and OS-level isolation (optionally
  gVisor).

The unified `Sandbox` (`sandbox.py`) auto-routes each code block to the cheapest backend
that can run it and transparently converts to the container when unsupported features are
detected. See [Monty Routing](routing.md).

```mermaid
flowchart LR
    A["AI Agent / Client"] --> B["Sandbox (unified)"]
    B -->|"compatible code"| C["MontySandbox<br/>(Rust interpreter)"]
    B -->|"unsupported features"| D["ContainerSandbox<br/>(Docker/Podman)"]
    C -.->|"transparent upgrade"| D
```

## Design decisions

1. **Efficiency by default.** Monty has no container overhead (startup under ~10 ms) and
   handles ~90% of common code, so most executions never touch the container.
2. **Full isolation when needed.** The container supports any Python package and provides
   OS-level isolation. gVisor is auto-detected and used when available.
3. **Transparent upgrade.** Code seamlessly moves from Monty to the container when
   unsupported features are detected, replaying prior state. See
   [History Replay](history-replay.md).
4. **Stateful, sequential execution.** Both backends keep a persistent namespace across
   calls, mimicking a Jupyter notebook cell model: a session designed for an agent
   building up state step by step, not a stateless environment designed for
   evaluations.
5. **Lazy container creation.** The unified `Sandbox` does not construct a
   `ContainerSandbox` until the first container run or conversion, avoiding an eager
   runtime-detection subprocess at construction.
6. **Per-backend config dicts.** `Sandbox` keeps separate config dicts for each backend
   since they accept different parameter sets (e.g. `enable_network` is container-only).
   Explicit constructor arguments take precedence over `BACKYARD_*` environment
   variables, which take precedence over defaults. See
   [Sandbox API](sandbox-api.md).
7. **Sync wrappers over async.** `run()` and `close()` delegate to their async
   counterparts via `run_sync()`, which runs coroutines on a shared background event
   loop (`utils/async_utils.py`).

## Source layout

```
src/backyard/
├── __init__.py            # Public API exports
├── sandbox.py             # Unified Sandbox with Monty→Container routing
├── monty_sandbox.py       # MontySandbox (pydantic-monty)
├── container_sandbox.py   # ContainerSandbox (container lifecycle)
├── types.py               # SandboxConfig, SandboxInput, SandboxExecution, ...
├── errors.py              # SandboxError hierarchy
├── tui/                   # Textual TUI
├── container/             # Daemon + relay (deployed INSIDE container)
│   ├── daemon.py          # Unix socket server (SandboxShell)
│   ├── relay.py           # stdin/stdout → Unix socket bridge
│   └── Dockerfile         # Container image
└── utils/                 # logging, runtime detection, files, dependencies, config
```

`ContainerSandbox` uses a relay/daemon architecture — see
[Daemon Protocol](../execution/daemon-protocol.md).

## See also

- [Sandbox API](sandbox-api.md) — the unified entry point
- [Monty Routing](routing.md) — how code is assigned to a backend
- [MontySandbox](../execution/monty-sandbox.md) — the lightweight backend
- [ContainerSandbox](../execution/container-sandbox.md) — the full-featured backend
- [Security Model](security-model.md) — what each backend isolates
- [Limitations](../operations/limitations.md) — what the architecture intentionally does not do
