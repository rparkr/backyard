# Backyard Knowledge Update Log

## 2026-12-08

- **Decision**: Module mapping is now optional and off the execution hot path. Cached
  data is served immediately and stale refreshes run in a background thread, opt-in via
  `BACKYARD_REFRESH_MODULE_MAPPING=1`.
- **Security**: `utils/fetch_mapping.py` parses the downloaded Marimo mapping with `ast`
  instead of executing it inside a sandbox, removing both the unsafe `exec` and the
  nested-sandbox call that deadlocked the shared background event loop.
- **Invariant**: `utils/async_utils.py:run_sync()` rejects re-entrant calls from the
  background loop thread instead of deadlocking.

## 2026-08-02

- **Cleanup**: Removed remaining historical references from concepts carried over from
  `docs/design.md` — the batch-execution/RLVR origin, the `DockerSandbox` rename,
  the IPython-to-stdlib replacement narrative (now framed as "inspired by IPython,
  stdlib for a leaner footprint"), and the `require_container` / `upgrade_to_container`
  API history.

## 2026-08-01

- **Migration**: Replaced the `openspec/` specification directory with this [Open Knowledge Format (OKF) v0.2](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md) bundle as the canonical design-knowledge source. Concepts cover only the current state of the codebase; superseded designs are not retained as separate historical specs.
- **Creation**: Established the bundle layout — [Knowledge Maintenance Contract](knowledge-contract.md) and this log at the root, with domain directories `architecture/`, `execution/`, `user-interface/`, and `operations/`, each with its own `index.md`.
- **Decision**: The trust and lifecycle frontmatter families (`generated`, `verified`, `status`, `stale_after`, `sources`) are intentionally unused for hand-written concepts. Staleness is defended by the same-PR update rule in the [Knowledge Maintenance Contract](knowledge-contract.md); `generated.by` plus `resource` will be used if machine-generated inventories are ever added.
