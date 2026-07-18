# Monty → Container Routing

## Status

Approved

## Context

The unified `Sandbox` must decide which backend to use for each code execution. Monty supports a subset of Python (stdlib modules, no classes, no match, no del). Container supports full Python with any third-party package. The routing must be transparent and state-preserving.

## Decision

### Compatibility detection

The `_can_run_in_monty(code)` method performs AST analysis:

1. **Line length**: Lines > 65,535 chars → Container (Monty limit)
2. **Syntax parse**: If `ast.parse()` raises `SyntaxError` → Monty (errors reported at runtime)
3. **Import check**: Any first-level import not in `MONTY_SUPPORTED_MODULES` → Container
4. **Feature check**: `ast.ClassDef`, `ast.Match`, `ast.Delete` → Container

**Supported Monty modules:**
```python
MONTY_SUPPORTED_MODULES = {
    "asyncio", "datetime", "json", "math", "os",
    "pathlib", "re", "sys", "typing",
}
```

### Upgrade flow

When code is incompatible with Monty and `allow_upgrade_to_container=True`:

1. Lazy-create `ContainerSandbox` (if not already created).
2. Set active type to `CONTAINER`.
3. Clear Monty REPL.
4. Replay all successful history entries on the container via `_replay_history()`.
5. Execute the current code on the container.

### History replay

`Sandbox.history: list[SandboxExecution]` stores only successful executions. Each entry preserves its `SandboxInput` (code, env_vars, external_functions, dependencies, inputs, overrides). On upgrade, each code block is re-executed in order on the new backend, restoring session state.

```python
async def _replay_history(self, run_fn, *, log_label) -> list[SandboxExecution]:
    for exec_result in self.history:
        kwargs = self._build_replay_kwargs(exec_result)
        res = await run_fn(inp.code, max_duration_sec=inp.max_duration_sec, **kwargs)
        new_history.append(res)
    return new_history
```

### Configuration

| Mode | Behavior |
|------|----------|
| `require_container=True` | Start with Container, skip Monty entirely |
| `allow_upgrade_to_container=True` (default) | Start with Monty, auto-upgrade to Container |
| `allow_upgrade_to_container=False` | Raise `SandboxNotSupportedError` on incompatibility |

### Consequences

- History replay is also used when Monty resource limits change (REPL is recreated).
- History replay is used when read-only mode toggles in container mode (container restarted).
- `_get_repl()` uses `dump()`/`load()` to preserve state when limits change without recreating the REPL.
- Lazy container creation avoids an eager `detect_container_runtime()` subprocess at construction.
