# Architecture Overview

Use this map to find the owner of a runtime behavior. [Current status](Current%20Status.md) records integration boundaries and [the documentation index](README.md) covers design and component references.

## Module map

| Directory | Purpose | README |
|-----------|---------|--------|
| `Dungeon/` | Procedural cave generation (Core → Processor → Shaper) | [`Dungeon/README.md`](../Dungeon/README.md) |
| `ai/` | Community NPC AI with traits, habits, needs | [`ai/README.md`](../ai/README.md) |
| `auto/` | GOAP AI test environment & simulation GUI | [`auto/README.md`](../auto/README.md) |
| `common/` | Shared constants, types, and tuning values | — |
| `config/` | YAML/TOML game configuration files | — |
| `data/` | Runtime data (lexica, templates, items, monsters) | — |
| `engine/` | Rendering, lighting, FOV, window management | — |
| `game/` | Main game engine: combat, movement, AI, effects, entities, world | — |
| `game/skills/` | Skill system integration with game engine | [`game/skills/README.md`](../game/skills/README.md) |
| `magic/` | Spell system with Brainfuck interpreter backends | — |
| `pathfinding/` | Perception systems: noise & scent propagation | [`pathfinding/README.md`](../pathfinding/README.md) |
| `settlegen/` | Settlement generation and starting-port merge inputs | [Settlement guide](../settlegen/README.md) |
| `scripts/` | CLI tools, validators, linters, sync scripts | — |
| `simulation/` | Zone-based simulation scheduler | — |
| `skills/` | Standalone 29-skill DCSS-style progression system | [`skills/README.md`](../skills/README.md) |
| `tools/` | Development tooling (style scripts, utilities) | — |
| `utils/` | Shared utilities: GameRNG, helpers, savegame, logging | [`utils/README.md`](../utils/README.md) |
| `worldgen/` | Regional overland generation and planet-scale kernels | — |

## Runtime paths

| Entry point | Input and handoff | Consumer |
| --- | --- | --- |
| `tools/play_game.py --first-playable` | Seeded overland starting region, settlement and regional metadata become a GameMap and expedition state. | CLI or Qt input feeds the main loop. Survey, repair and transition actions advance the objective. |
| `orchestrator.py` (also `main.py`) | Cave graph → processing → shaping → Arrow IPC. | Play the saved map with `tools/play_game.py --arrow generated_dungeon.arrow`; debug viewers also reuse the generation pipeline. |
| Surface chunk APIs | Materialize regional features, overlay journal edits, reserve actor identities and restore eligible actors to the registry. | Real-registry integration tests exercise this path. Runtime chunk loading still needs recovery handling and game-loop wiring. |

The entity registry owns live components and occupancy. The surface identity ledger reserves generated IDs across a world; a chunk journal holds local mutations and inactive actor snapshots. An actor's stable ID survives reuse of its active array slot. See the [lifecycle contract](Surface%20Lifecycle%20Contract.md) for recovery and ownership.

## Design decisions

The [decision records](ADR/README.md) cover randomness, AI, skills, perception, cave connectivity, debug viewers and the magic runtime. The [integration guide](../Simple%20RL%20Architecture%20Integration%20Guide%20V3.md) records the broader design.
