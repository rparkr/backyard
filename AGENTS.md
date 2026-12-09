# Backyard — AI Agent Orientation

## Project Overview

Backyard provides secure, stateful Python sandboxes for AI coding agents. It has two backends, each of which is set up to behave like a REPL or IPython notebook:

- **MontySandbox** (`src/backyard/monty_sandbox.py`) — Lightweight, ultra-fast Python sandbox that supports a limited subset of Python features along with external functions (defined outside of the sandbox). Uses the `pydantic-monty` library, a minimal Python interpreter written in Rust.
- **ContainerSandbox** (`src/backyard/container_sandbox.py`) — Docker/Podman container with full Python support including third-party packages and network access (if enabled).

The unified **Sandbox** (`src/backyard/sandbox.py`) auto-routes code between them.

## Directory Layout

```
src/backyard/
├── __init__.py              # Public API exports
├── sandbox.py               # Unified Sandbox with Monty→Container routing
├── monty_sandbox.py         # MontySandbox (pydantic-monty REPL)
├── container_sandbox.py     # ContainerSandbox (Docker/Podman lifecycle)
├── types.py                 # Dataclasses (SandboxConfig, SandboxInput, etc.)
├── errors.py                # Error class hierarchy (SandboxError, etc.)
├── py.typed                 # PEP 561 marker
├── tui/
│   ├── __init__.py
│   ├── __main__.py          # Textual TUI entry point
│   ├── app.py               # SandboxApp Textual app
│   ├── sandbox_manager.py   # SandboxManager wrapper
│   ├── screens/
│   │   ├── __init__.py
│   │   ├── main.py          # Main screen
│   │   ├── settings.py      # Settings modal
│   │   └── dialogs.py       # Export/confirm dialogs
│   └── widgets/
│       ├── __init__.py
│       ├── cell.py          # Cell input widget
│       ├── output.py        # Output display widget
│       └── sidebar.py       # Sidebar widget
├── container/
│   ├── __init__.py
│   ├── daemon.py            # Unix socket server (runs INSIDE container)
│   ├── relay.py             # docker exec stdin/stdout → Unix socket bridge for submitting Python code
│   └── Dockerfile           # Container image definition
└── utils/
    ├── __init__.py          # Re-exports all utilities
    ├── logging.py           # Structured JSON logging
    ├── runtime.py           # Container engine detection, gVisor checks
    ├── files.py             # Gitignore parsing, file tracking, snapshots
    ├── async_utils.py       # Background event loop, run_sync()
    ├── dependencies.py      # Module→PyPI name mapping + dep detection
    ├── fetch_mapping.py     # Fetch module mapping from Marimo source
    ├── config.py            # BACKYARD_* env var config helpers
    └── module_mapping.json  # Module→PyPI package name mapping data; sourced from Marimo

tests/
├── conftest.py                           # Shared fixtures & mocks
├── test_sandbox.py                       # Unified Sandbox routing tests
├── test_sandbox_edge_cases.py            # Execution props, Monty compat, type checking
├── test_monty_restricted_os.py           # RestrictedOSAccess tests
├── test_container_sandbox_unit.py        # ContainerSandbox unit tests
├── test_daemon_edge_cases.py             # Daemon handler edge cases
├── test_utils_dependencies.py            # Dependency detection tests
├── test_utils_files.py                   # File ops, gitignore, snapshots
├── test_utils_runtime.py                 # Runtime detection + gVisor tests
├── monty/
│   ├── test_monty_sandbox.py             # MontySandbox integration tests
│   ├── test_readonly.py                  # Read-only mode tests
│   └── test_monty_host_sync.py           # Host filesystem sync tests
├── container/
│   ├── test_container_sandbox.py         # Container integration tests (real Docker/Podman)
│   ├── test_daemon.py                    # Daemon: ShellResult, SandboxShell, DaemonHandler
│   └── test_relay.py                     # Relay: _exchange, main()
└── tui/
    └── test_tui.py                       # TUI lifecycle & widget tests
```

## Key Architecture

### Sandbox routing (`sandbox.py`)

`_resolve_target_type(code)` checks:
1. If `sandbox_type` is `CONTAINER` → Container
2. If already using Container → Container
3. If `sandbox_type` is `MONTY` → Monty (or raises error on incompatible code)
4. If `sandbox_type` is `AUTO` → Run `_can_run_in_monty(code)` AST analysis → Monty or Container (only if no file changes)

### Monty compatibility (`sandbox.py`)

Code is incompatible with Monty if it uses:
- Lines > 65,535 characters
- Modules not in `MONTY_SUPPORTED_MODULES` (the `pydantic-monty` 1.7 module set — see `sandbox.py`)
- Explicit metaclasses or method decorators (`@classmethod`/`@staticmethod`/`@property`); class definitions, inheritance from sandbox classes, pattern matching, class/function decorators, and native `@dataclass` stay in Monty
- Delete statements (`ast.Delete`), `async with`/`async for`, `yield`, exception groups (`ast.TryStar`), or PEP 695 type aliases (`ast.TypeAlias`)

### Convert flow (`sandbox.py`)

When an unsupported feature is detected in `AUTO` mode, the sandbox transparently converts to a `ContainerSandbox`. If replay would be unsafe (file changes, prior `external_functions` use, or wrapped host-object inputs), conversion is blocked with a helpful error.

1. Lazy-create `ContainerSandbox`
2. Clear Monty REPL
3. Replay the internal replay log (`self._replay_log`: successful cells plus cells that raised after mutating state) on container via `_replay_history()`. Includes a callback for progress tracking and an estimation of time required for replay.
4. Continue executing on container

Use `sandbox.convert(SandboxType.CONTAINER)` or `sandbox.convert(SandboxType.MONTY, force=True)`
to switch backends explicitly.

### Daemon protocol (`container/daemon.py`)

Newline-delimited JSON over Unix socket (`/tmp/sandbox.sock`):

```
→ {"code": "print('hello')"}
← {"success": true, "stdout": "hello\n", "stderr": "", "result": null, "error": null}
```

Request types: `ping`, `reset`, `code`, `packages`

### Relay (`container/relay.py`)

Runs as `docker exec -i <container> python3 /sandbox/relay.py`. Reads JSON from stdin, forwards to daemon Unix socket, writes JSON response to stdout.

## Important Gotchas

- **Monty session limits**: `ResourceLimits` are set at session checkout time and immutable per session. To change limits in `MontySandbox`, the session is dumped and restored into a new checkout via `dump()`/`load_session()`; the unified `Sandbox` instead clears and replays its replay log. After a time/memory limit the session is discarded (heap guarantees lost).
- **Container restarts**: Toggling read-only mode restarts the container with different mount flags, then replays history.
- **OOM detection**: Uses `podman inspect --format '{{.State.OOMKilled}}'` (or docker equivalent).
- **`--userns=keep-id`**: Applied only for podman, not Docker (fixes volume write permissions with rootless podman).
- **gVisor**: Auto-detected and used via `--runtime runsc`; no user config needed.

## Running Tests

```shell
# All tests (omit --cov for speed)
uv run pytest

# Specific backend
uv run pytest tests/monty/
uv run pytest tests/container/

# With coverage
uv run pytest --cov

# Lint and format
uv run ruff check .
uv run ruff format --check .
# Automatically fix linting errors
uv run ruff check --fix .

# Type check
uv run ty check src/backyard/
```

## Documentation

- User docs: `docs/` (zensical — `uv run zensical serve`). `zensical` is the successor to Material for Mkdocs
- Design knowledge: `knowledge/` (Open Knowledge Format bundle — the canonical design source)
- Quickstart: `docs/quickstart.md`
- API reference: `docs/api-reference.md`
- Usage guide: `docs/usage-guide.md`
- TUI guide: `docs/tui-guide.md`

## Common Tasks

### Adding a new error type
1. Add class in `errors.py` (inherit from `SandboxError`)
2. Map in `monty_sandbox.py:_wrap_exception()`
3. Map in `container_sandbox.py:run_async()` (daemon error response)

### Adding a new config option
1. Add to `SandboxConfig` in `types.py`
2. Add to `Sandbox.__init__()` params + config dicts
3. Add to both backend init methods
4. Add property with getter/setter in `sandbox.py`

### Adding a new daemon request type
1. Add handler in `container/daemon.py:DaemonHandler.handle()`
2. Add `_handle_*` method
3. Add test in `tests/container/test_daemon.py`

## Design Knowledge (knowledge)

See `knowledge/` (Open Knowledge Format bundle) for structured design documentation:

- `architecture/` — Dual-backend architecture, sandbox API, error hierarchy, routing, security
- `execution/` — Monty + container backends, daemon protocol, sandbox shell, image, packages
- `user-interface/` — TUI application, notebook, sidebar, settings, output, export
- `operations/` — Testing, maintenance, limitations

# Coding conventions
- Use Conventional Commit message for git commits; commit messages should include a detailed description explaining _why_ the changes were made, creating a durable record that makes it easy to understand the codebase's evolution (e.g., when viewing git blame or commit history).
- Use Google-Style docstrings on all public and private methods or functions. When refering to variables, methods, or attribute names in the docstring, surround them with single backticks, like this: `method_name`. Do not use double backticks.
- Break up large changes into smaller, logically grouped commits
- Use stacked PRs to make reviews simpler, ensuring that each set of changes functions on its own. You can use the `gh stack` CLI to assist with stacked PRs:

```shell
# Check if the `gh stack` CLI is available:
gh stack --help

# If not, install it:
# gh extension install github/gh-stack

# Optional: add AI skills for a reference guide
# gh skill install github/gh-stack
```
