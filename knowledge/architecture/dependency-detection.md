---
type: Subsystem Design
title: Dependency Detection
description: Automatic detection of PyPI dependencies from code imports.
tags:
  - backyard
  - dependencies
  - packages
---

# Dependency Detection

The container backend automatically installs the PyPI packages a code block needs —
the caller never has to list them. Detection is AST-based: parse imports, filter out the
standard library, and map module names to PyPI package names.

## Pipeline

`detect_dependencies(code, module_mapping, ast_tree=None)` (`utils/dependencies.py`):

1. Walk the parsed AST (reusing the tree from routing when available, avoiding a
   re-parse).
2. Collect root module names from `import X` / `from X import ...` statements
   (e.g. `import numpy.linalg` contributes `numpy`).
3. Drop anything in the standard library set (`STD_LIB`, sourced from
   `sys.stdlib_module_names`).
4. Map each remaining module to its PyPI package name via the module mapping
   (falling back to the module name itself when unmapped).
5. Return a sorted list of package names.

```python
detect_dependencies("import numpy as np; np.arange(3)", module_mapping)
# ['numpy']
```

## Module → PyPI mapping

`utils/module_mapping.json` maps import names to package names (e.g. `sklearn` →
`scikit-learn`, `PIL` → `pillow`). The data is sourced from the
[Marimo project](https://github.com/marimo-team/marimo) via `utils/fetch_mapping.py`.

Loading (`load_module_mapping()`) is cached in memory with a 1-hour TTL. If the cached
file on disk is more than a week old, a fresh mapping is fetched from Marimo's GitHub
repository before use.

## Integration in `ContainerSandbox.run_async()`

1. Detect dependencies from the code AST.
2. Union with any explicitly-passed `dependencies=[...]` kwarg.
3. Filter out already-installed packages (tracked in `installed_packages`).
4. Install the remainder via the daemon (`uv pip install`). If network and package
   cache are both disabled, installation fails gracefully and the `SandboxExecution`
   carries the explanatory error.
5. On success, add to `installed_packages` so repeat runs skip installation.

```mermaid
flowchart LR
    A["code"] --> B["AST import analysis"]
    B --> C["filter stdlib"]
    C --> D["module → PyPI mapping"]
    D --> E["already installed?"]
    E -->|no| F["uv pip install (daemon)"]
    E -->|yes| G["skip"]
```

## Design notes

- The mapping is deliberately best-effort: unmapped third-party modules install under
  their import name, and the refresh mechanism keeps the dataset current.
- Monty has no dependency installation (`install_dependencies` upstream is rejected by
  the Monty worker); package handling is container-only. See
  [Package Management](../execution/package-management.md).
- Explicit `dependencies` arguments always win over detection in the sense that they are
  unioned in.

## See also

- [Package Management](../execution/package-management.md) — installation mechanics
- [ContainerSandbox](../execution/container-sandbox.md) — where detection plugs in
- [Monty Routing](routing.md) — the AST reuse that makes detection cheap
- [Daemon Protocol](../execution/daemon-protocol.md) — the `packages` request
