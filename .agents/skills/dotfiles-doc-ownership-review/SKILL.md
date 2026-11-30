---
name: dotfiles-doc-ownership-review
description: >-
  Use when reviewing AGENTS.md, README.md, a package README, or a maintenance
  document. Do not use for package composition or deploy mechanics.
---

# Documentation ownership review

## Scope

`AGENTS.md`, `README.md`, package READMEs, and `docs/maintenance/`.

## Checks

- One fact has one owner; a rule is linked, not duplicated into a second
  document.
- `README.md` carries purpose, user-facing patterns, and links; implementation
  contracts live in `AGENTS.md` or `docs/maintenance/`.
- A package README exists only when its layout is not self-evident and the
  README itself does not land in a shared target. Subdirectory-only mappings
  leave the package root unmapped, so the README never deploys; a package-root
  mapping into a directory the package alone owns is also fine.
- A package-root mapping into a target other packages or tools share
  (`sway = '~/.config'` → `~/.config/README.md`) is documented in
  `AGENTS.md` instead.
- No stale link points to a deleted skill, section, or owner document.

## Required evidence

The owner table, the package's `[pkg.files]` mapping, and the link target.

## Owner documents

- `AGENTS.md#documentation-ownership`

## Does not own

- Package selection and mappings: `dotfiles-config-composition-review`
