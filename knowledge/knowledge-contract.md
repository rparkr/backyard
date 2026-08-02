---
type: Playbook
title: Knowledge Maintenance Contract
description: Rules for maintaining the Backyard knowledge bundle and its OKF conformance.
tags:
  - backyard
  - knowledge
  - okf
  - process
---

# Knowledge Maintenance Contract

`knowledge/` is Backyard's canonical [Open Knowledge Format (OKF) v0.2](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md) bundle and persistent project memory.

## Maintenance rules

- Treat this knowledge as part of the implementation, not as historical documentation.
- Before changing behavior, read the relevant knowledge documents and follow their decisions, or update them in the same change.
- When code changes a documented behavior, design decision, invariant, limitation, or operational process, update the affected knowledge in the same pull request.
- Record important decisions that are not recoverable from code. Prefer links to source and tests over duplicating volatile implementation details.
- Add new durable project knowledge here. User-facing guides remain in `docs/`; this bundle records *why* and *how*, `docs/` records *how to use*.
- When adding a new concept, put it in the matching domain directory, add it to that directory's `index.md`, and give it a `## See also` section linking to related concepts.

## OKF conformance rules

The bundle targets OKF v0.2, declared as `okf_version: "0.2"` in the bundle-root [`index.md`](index.md).

- Every `.md` file except the reserved `index.md` and `log.md` is a **concept document** and starts with a YAML frontmatter block containing a non-empty `type`.
- `title`, `description`, and `tags` are recommended and used throughout this bundle; `description` is a single sentence that index entries reuse verbatim.
- `index.md` files carry **no** frontmatter, except the bundle-root `index.md`, which carries only `okf_version`.
- `index.md` bodies are link lists grouped under headings: `- [Title](path) - description`.
- Every `index.md` enumerates **its own directory**: the concepts beside it and the subdirectories under it, nothing deeper.
- `log.md` bodies are date-grouped entries (`## YYYY-MM-DD`), newest first.
- Prose that is not a directory listing belongs in a concept document, not in an `index.md`.
- Links between concepts are relative and must resolve; links inside code spans and fenced blocks are text, not links.
- Every concept links to at least one other concept — a `## See also` section at the end is the conventional place. The bundle is a graph an agent traverses, not a pile of files.

## Trust and lifecycle metadata

OKF's provenance, trust, and lifecycle families are optional, and this bundle uses them sparingly.

- Hand-written concepts carry no `generated`, `verified`, `status`, `stale_after`, or `sources` fields. Staleness is defended by the same-PR update rule above, not by a calendar date.
- If machine-generated inventories are added later, they carry `type: Generated Inventory`, `resource` (the artifact they describe, bundle-relative), and `generated.by` (the producing actor, OKF actor syntax: `<producer>/<version>`, `human:<id>`, or `process:<id>`).

## Layout

Concepts are grouped into domain subdirectories, each with its own `index.md`:

| Directory | Holds |
|---|---|
| [`architecture/`](architecture/) | Dual-backend design, unified Sandbox API, routing, history replay, security, filesystem isolation |
| [`execution/`](execution/) | Monty and Container backends, daemon protocol, shell, image, package management |
| [`user-interface/`](user-interface/) | Textual TUI: notebook, sidebar, settings, output rendering, export |
| [`operations/`](operations/) | Testing, maintenance tasks, known limitations |

Only this contract and `log.md` sit at the bundle root. A doc's directory conveys
its domain; its `type` conveys its kind — the two are independent.

Type values are producer-defined. This bundle uses: `Architecture`,
`Subsystem Design`, `Interface Contract`, `Reference`, `Playbook`,
`Test Strategy`, `Limitations`.

## See also

- [Dual-Backend Architecture](architecture/dual-backend.md) — what this bundle describes at the highest level
- [Maintenance](operations/maintenance.md) — common codebase maintenance tasks
- [Testing](operations/testing.md) — how to verify changes that touch knowledge documents
