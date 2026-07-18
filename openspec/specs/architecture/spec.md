# Backyard Architecture

## Status

Approved

## Context

Backyard provides secure, stateful Python code execution for AI coding agents via two sandbox backends: Monty (lightweight, zero-dependency Python-in-Python) and Container (full-isolation with Docker/Podman).

The library was originally built for RLVR/GRPO training (stateless, parallel execution) and was later repurposed for AI coding agents (stateful, sequential execution).

## Decision

### Dual-backend architecture

The library exposes a single `Sandbox` entrypoint that auto-routes code between two backends. This design was chosen because:

1. **Efficiency by default**: Monty is instant (no container overhead) and sufficient for ~90% of common code.
2. **Full isolation when needed**: Container backend supports any Python package and provides OS-level isolation.
3. **Transparent upgrade**: Code seamlessly transitions from Monty to Container when unsupported features are detected.

### Stateful, sequential execution

Both backends maintain persistent namespaces across code executions, mimicking a Jupyter notebook cell model. Batch execution (sending multiple code blocks at once) was removed because coding agents execute code incrementally.

### File layout

```
src/backyard/
├── __init__.py            # Public API exports
├── sandbox.py             # Unified Sandbox with Monty→Container routing
├── monty_sandbox.py       # MontySandbox (pydantic-monty)
├── container_sandbox.py   # ContainerSandbox (container lifecycle)
├── types.py               # SandboxExecution, SandboxConfig, errors
├── tui/                   # Textual TUI entry point
├── container/             # Daemon + relay (deployed INSIDE container)
│   ├── daemon.py          # Unix socket server
│   ├── relay.py           # stdin/stdout → Unix socket bridge
│   └── Dockerfile         # Container image
└── utils/                 # Shared utilities
    ├── runtime.py         # Container engine detection, gVisor
    ├── files.py           # Gitignore parsing, file tracking
    ├── async_utils.py     # Background event loop
    ├── dependencies.py    # Module→PyPI mapping
    └── logging.py         # Structured logging
```

Naming convention: `DockerSandbox` was renamed to `ContainerSandbox` since the implementation supports both Docker and Podman transparently.

### Consequences

- Monty must detect incompatibility at the AST level (not runtime) to trigger upgrade before execution.
- The unified `Sandbox` maintains a history of successful executions for state replay during upgrades.
- Container is lazily initialized (not created at construction time) to avoid unnecessary overhead.
