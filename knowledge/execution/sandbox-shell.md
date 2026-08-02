---
type: Subsystem Design
title: SandboxShell
description: The zero-dependency stdlib REPL inside the daemon: stateful, notebook-like execution.
tags:
  - backyard
  - shell
  - daemon
---

# SandboxShell

`SandboxShell` (`container/daemon.py`) is a stateful Python execution shell built on the
standard library — `ast`, `compile`, `exec`, and `eval`. Its design is inspired by
IPython's notebook-like cell model, but a standard-library implementation was favored
for a leaner footprint: a headless socket server needs no autocompletion, syntax
highlighting, or terminal UI, all of which were bundled into IPython and add ~55MB of
dependencies.


## What it provides

Five capabilities cover the notebook workflow, all from the standard library:

1. Stateful execution via `exec()` into persistent namespace dicts
2. Result capture via `ast.parse` expression detection + `eval()`
3. Incomplete-input detection via `SyntaxError` classification
4. Namespace injection via `user_ns` / `user_global_ns` dicts
5. Stdout/stderr separation via `contextlib.redirect_stdout` / `redirect_stderr`


## How it executes

`run_code(code)` returns a `ShellResult(success, result, stdout, stderr, ...)`:

1. Parse with `ast.parse(code, mode="exec")`.
2. If the last statement is an expression, `exec` the preceding statements and `eval`
   the last expression to capture its value (notebook semantics).
3. All output is captured through redirect contexts, keeping stdout and stderr
   separate.

```python
>>> shell = SandboxShell()
>>> shell.run_code("x = 1\nx + 2").result
3
```

State persists in `user_ns` / `user_global_ns` across calls until `reset()`.

## Incomplete-input detection

A `SyntaxError` whose message contains `"unexpected eof"` or `"expected an indented
block"` is re-raised as `_IncompleteInputError`. This mirrors the approach used by
`code.InteractiveInterpreter`: these messages are stable CPython behaviors
and indicate the user likely intends to submit more code. (A TODO notes the message
strings may change in future Python versions.)

## Trade-offs

- No syntax highlighting, tab-completion, or rich tracebacks — all unnecessary for
  headless agent use.
- Errors are formatted as plain `TypeName: message` with ANSI codes stripped, since
  output is consumed as text.

## See also

- [Daemon Protocol](daemon-protocol.md) — the socket layer that uses this shell
- [Container Image](image.md) — why the smaller image matters
- [Error Hierarchy](../architecture/errors.md) — how `ShellResult` failures surface
