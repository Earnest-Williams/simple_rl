# Reusable skill rules

This package contains the progression and training rules shared with the game-facing skill layer. For a change to a live actor, start with [game/skills](../game/skills/README.md) and [the integration status](../docs/Skill%20System%20Status.md).

| Working on | Source |
| --- | --- |
| Skill identifiers, training modes and progress records | [models.py](models.py) |
| XP thresholds and level calculations | [progression.py](progression.py) |
| Awarding XP, recording usage and assigning training | [system.py](system.py) |
| Skill rows attached to the entity registry | [registry_integration.py](registry_integration.py) |
| Bonuses and interactions between skills | [effects.py](effects.py), [cross_training.py](cross_training.py), [synergies.py](synergies.py) |
| Manuals, prerequisites, species and milestones | [manuals.py](manuals.py), [prerequisites.py](prerequisites.py), [species_aptitudes.py](species_aptitudes.py), [milestones.py](milestones.py) |

Public exports are listed in [the package initializer](__init__.py). Registry-backed snapshots include skill rows; [surface lifecycle integration tests](../tests/test_surface_lifecycle_integration.py) exercise the registry boundary.

The [skill design](Skill%20System%20Design.md) and [original integration proposal](Integration%20Guide.md) give design context. [Concurrency guidance](Concurrency.md) covers access to shared skill tables.
