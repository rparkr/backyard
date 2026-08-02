# Architecture

- [Dual-Backend Architecture](dual-backend.md) - Two sandbox backends behind a single unified `Sandbox` entry point that auto-routes code.
- [Sandbox API](sandbox-api.md) - The unified public API: constructor, execution methods, conversion, lifecycle, and data types.
- [Error Hierarchy](errors.md) - `SandboxError` hierarchy and how backend exceptions map into typed errors.
- [Monty Routing](routing.md) - AST-based Monty compatibility detection and transparent Monty-to-Container routing.
- [History Replay](history-replay.md) - Re-issuing successful executions on a new backend to restore session state.
- [Security Model](security-model.md) - Defense-in-depth security for both backends: network, resource, and filesystem isolation.
- [Read-Only Mode](read-only-mode.md) - Dynamic read-only permission switching on both backends.
- [Filesystem Isolation](filesystem-isolation.md) - Workspace mounts, gitignore-based path hiding, and file change tracking.
- [Dependency Detection](dependency-detection.md) - Automatic detection of PyPI dependencies from code imports.
