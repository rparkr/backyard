# Execution

- [MontySandbox](monty-sandbox.md) - The lightweight Rust-interpreter backend: subprocess pool, session lifecycle, and per-execution timeouts.
- [RestrictedOSAccess](restricted-os-access.md) - The filesystem enforcement layer for the Monty backend.
- [ContainerSandbox](container-sandbox.md) - The container backend: lifecycle, image management, run flags, and execution flow.
- [Daemon Protocol](daemon-protocol.md) - Newline-delimited JSON protocol between the host and the in-container daemon.
- [SandboxShell](sandbox-shell.md) - The zero-dependency stdlib REPL inside the daemon.
- [Container Image](image.md) - The container image definition: base, uv, non-root user, and environment.
- [Package Management](package-management.md) - PyPI package installation via uv and the package cache.
