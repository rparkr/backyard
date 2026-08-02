---
type: Subsystem Design
title: ContainerSandbox
description: The container backend: lifecycle, image management, run flags, and execution flow.
tags:
  - backyard
  - container
  - docker
  - podman
---

# ContainerSandbox

`ContainerSandbox` runs full Python inside a Docker or Podman container that persists
across calls. It manages the entire lifecycle: image building, container start/stop,
package installation via `uv`, and a persistent daemon for stateful execution.

## Lifecycle

- **Construction** — detects the container engine (`podman` preferred, then `docker`;
  raises if neither exists) and checks gVisor availability. No container is started.
- **First run** — lazily builds the image (if needed), creates and starts the
  container, spawns the relay, and waits for the daemon to answer `ping`.
- **Cleanup** — `close()` / `close_async()` stop and remove the container and relay;
  also registered via `atexit` and `__del__`.

```mermaid
flowchart LR
    A["init: detect runtime + gVisor"] --> B["first run: ensure image"]
    B --> C["container run --detach ..."]
    C --> D["spawn relay (docker exec -i)"]
    D --> E["wait for daemon ping"]
    E --> F["execute code via relay"]
```

## Image management

The image is built from the bundled `Dockerfile` (tagged `backyard-sandbox` by default)
and tracked with a source hash:

- `_get_image_source_hash()` computes the SHA-256 of the `Dockerfile`, `daemon.py`, and
  `relay.py` bundled into the image.
- The hash is stored as the `backyard.source_sha256` image label at build time.
- `_ensure_image()` rebuilds when the stored label differs from the current hash, so
  changes to the daemon/relay automatically trigger an image rebuild — no manual
  invalidation needed.

## Run flags

| Flag | Purpose |
|---|---|
| `--detach --name backyard-sandbox-<uuid>` | named, backgrounded container |
| `--userns=keep-id` (podman only) | maps container UID to host UID for volume writes (rootless podman) |
| `--runtime runsc` | gVisor, when detected |
| `--network none` | no network unless `enable_network=True` |
| `--memory <mb>m` | cgroup memory limit |
| `--cpus <n>` | cgroup CPU limit |
| `--volume backyard-sandbox-uv-cache:/home/sandbox/.cache/uv:z` | persistent PyPI cache |
| `--tmpfs /tmp:size=<mb>m,noexec,nosuid` | bounded in-memory scratch space |
| `--volume <workspace>:/sandbox/<name>:rw,z\|ro,z` | workspace mounts |
| `--workdir /sandbox/<first-workspace-dir>` | working directory |

After start, `docker exec -i <id> python3 /sandbox/relay.py` bridges stdin/stdout to the
daemon's Unix socket (see [Daemon Protocol](daemon-protocol.md)).

## Execution flow (`run_async`)

1. `_start_container()` (idempotent).
2. Detect dependencies from the code AST and install missing ones (see
   [Dependency Detection](../architecture/dependency-detection.md) and
   [Package Management](package-management.md)).
3. Snapshot workspace state for file-change tracking.
4. Build the daemon payload: `code`, `max_output_bytes`, optional `env_vars`,
   serialized `external_functions`, and `inputs`.
5. Send via `_send_request_with_restart()` with the per-call duration as the timeout —
   this path restarts the relay on timeout and detects OOM kills (see
   [Failure Handling](daemon-protocol.md#failure-handling)).
6. Assemble the `SandboxExecution` from the daemon response.

### External functions in the container

Functions passed as `external_functions` are serialized with `inspect.getsource()` and
`exec`'d into the daemon's global namespace before execution. Functions that cannot be
serialized (lambdas, builtins, C extensions) are skipped with a warning.

### Per-call overrides

- `max_duration_sec` is honored as the request timeout.
- `max_memory_mb` per-call is **ignored** with a warning — the container-level limit
  applies; callers should set it on the config instead.

## Runtime limit updates

`update_resource_limits(memory_mb, cpus)` issues the engine's `update` command against
the live container; the config is updated in place. Changing `max_memory_mb` /
`max_cpus` properties on a running sandbox applies the update automatically.

## Read-only toggling and restarts

Toggling read-only mode restarts the container with different mount flags, re-installs
packages, and replays history — see [Read-Only Mode](../architecture/read-only-mode.md).

## Session reset

`reset_session()` sends a daemon `reset` request (clears namespaces) without restarting
the container — used by the unified `Sandbox.reset_session()`.

## See also

- [Daemon Protocol](daemon-protocol.md) — the wire protocol and failure handling
- [Container Image](image.md) — what the image contains
- [Package Management](package-management.md) — dependency installation
- [Security Model](../architecture/security-model.md) — hardening rationale for the flags
- [Dual-Backend Architecture](../architecture/dual-backend.md) — where this backend fits
