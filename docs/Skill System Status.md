# Skill System Status

The [game-facing API](../game/skills/__init__.py) includes compatibility wrappers. The [registry](../game/entities/registry.py) owns live skill state, and the [surface adapter](../game/world/registry_actor_store.py) snapshots and restores the separate skill rows with an actor.

This is the source-of-truth status page for skill-system documentation.

## Current status

The skill system is integrated in dual-mode form: vectorized skill storage and
legacy compatibility shims coexist so older call sites can continue to operate
while newer code migrates to the integrated model.

## How to read the older documents

- `docs/Skill System Integration.md` describes the integration work and the
  dual-mode compatibility plan.
- `docs/Skill Advanced Features.md` describes advanced feature behavior that was
  written for the integrated skill system.
- `docs/Skill System Evaluation.md` is a historical pre-integration evaluation.
  Its design review remains useful, but its statements that the skill system is
  not integrated are no longer the current status.

## Maintenance rule

When skill-system integration changes, update this status page first and then
refresh or archive the older narrative documents so they do not contradict the
current state.
