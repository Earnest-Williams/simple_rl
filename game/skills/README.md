# Game-facing skill API

Gameplay code imports [game.skills](__init__.py) to initialize entity skills, award or distribute XP, record usage, set training, and read combat or magic bonuses. The package exposes compatibility wrappers alongside operations from the [reusable skill rules](../../skills/README.md).

## Skills on a live actor

The entity registry owns the actor's skills. The legacy initializer takes a mapping from a skill to a `(level, aptitude)` pair. The wrapper separates this into initial levels and aptitudes for registry initialization. Existing callers can continue to use that interface:

```python
from game.skills import Skill, get_entity_skill_level, initialize_entity_skills

initialize_entity_skills(registry, entity_id, {Skill.FIGHTING: (2, 0)})
level = get_entity_skill_level(registry, entity_id, Skill.FIGHTING)
```

The public helpers `get_xp_for_level` and `get_level_from_xp` assume aptitude zero. For species- or actor-specific calculations, pass the aptitude to [the progression functions](../../skills/progression.py). Training settings and usage history determine how an XP award is distributed. The graphical controls are M for the skill screen and Shift+M for training, as defined in [keybindings](../../config/keybindings.toml).

## Saving an actor's skill rows

The surface adapter serializes registry skill rows separately from ordinary actor components. The lifecycle regression creates a real row, unloads the actor, checks removal from live storage, and compares the restored row after hydration:

```bash
python -m pytest -q tests/test_surface_lifecycle_integration.py::test_complete_actor_components_and_skill_rows_survive
```

Run this command from the repository root. For a failure during restoration, see the [recovery contract](../../docs/Surface%20Lifecycle%20Contract.md). [Skill status](../../docs/Skill%20System%20Status.md) and [ADR 0003](../../docs/ADR/0003-skill-system-boundaries.md) describe ownership.
